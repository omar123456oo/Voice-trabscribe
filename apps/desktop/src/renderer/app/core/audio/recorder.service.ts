import { Injectable, inject, signal } from '@angular/core';
import type { RecordingDto } from '@ovi/shared-contracts';
import { IpcError, IpcService } from '../ipc.service';
import { AUDIO_BACKEND, type AudioInput, type CaptureSession } from './audio-backend';

export type RecorderState = 'idle' | 'starting' | 'recording' | 'paused' | 'stopping' | 'error';

/** Map RMS amplitude to a 0..1 meter value on a -60..0 dBFS scale. */
export function rmsToLevel(rms: number): number {
  if (!(rms > 0)) return 0;
  const db = 20 * Math.log10(rms);
  return Math.min(1, Math.max(0, (db + 60) / 60));
}

function message(e: unknown): string {
  if (e instanceof IpcError) return e.message;
  if (e instanceof DOMException && (e.name === 'NotAllowedError' || e.name === 'SecurityError')) {
    return 'Microphone access was denied.';
  }
  if (e instanceof DOMException && (e.name === 'NotFoundError' || e.name === 'OverconstrainedError')) {
    return 'The selected microphone is not available.';
  }
  if (e instanceof DOMException && e.name === 'NotReadableError') {
    return 'The microphone is in use by another application or could not be opened.';
  }
  return e instanceof Error ? e.message : String(e);
}

/**
 * Live recording. Audio is captured as 16-bit mono PCM and sent to the engine in order, chunk by
 * chunk, so everything sent is already on disk if the application stops unexpectedly.
 * Pausing stops sending: paused audio is not recorded and the timer stops.
 */
@Injectable({ providedIn: 'root' })
export class RecorderService {
  private readonly ipc = inject(IpcService);
  private readonly backend = inject(AUDIO_BACKEND);

  readonly devices = signal<AudioInput[]>([]);
  readonly state = signal<RecorderState>('idle');
  readonly elapsedMs = signal(0);
  readonly level = signal(0);
  readonly error = signal<string | null>(null);
  readonly recordingId = signal<string | null>(null);

  private session: CaptureSession | null = null;
  private sampleRate = 0;
  private samples = 0;
  private seq = 0;
  private sending = false;
  private chain: Promise<void> = Promise.resolve();
  private sendError: unknown = null;

  constructor() {
    this.backend.onDeviceChange(() => void this.refreshDevices());
  }

  async refreshDevices(): Promise<void> {
    try {
      this.devices.set(await this.backend.listInputs());
    } catch {
      this.devices.set([]);
    }
  }

  async start(projectId: string, deviceId: string | null): Promise<void> {
    if (this.state() !== 'idle' && this.state() !== 'error') return;
    this.state.set('starting');
    this.error.set(null);
    this.elapsedMs.set(0);
    this.samples = this.seq = 0;
    this.sendError = null;
    this.chain = Promise.resolve();
    try {
      this.session = await this.backend.open(deviceId, (pcm, rms) => this.onChunk(pcm, rms));
      this.sampleRate = this.session.sampleRate;
      const rec = await this.ipc.invoke('recording:start', { projectId, sampleRate: this.sampleRate, channels: 1 });
      this.recordingId.set(rec.id);
      this.sending = true;
      this.state.set('recording');
      void this.refreshDevices(); // labels become available once permission is granted
    } catch (e) {
      await this.closeDevice();
      this.error.set(message(e));
      this.state.set('error');
    }
  }

  pause(): void {
    if (this.state() !== 'recording') return;
    this.sending = false;
    this.state.set('paused');
  }

  resume(): void {
    if (this.state() !== 'paused') return;
    this.sending = true;
    this.state.set('recording');
  }

  /** Stop and save. Returns the saved recording, or null if nothing was saved. */
  async stop(): Promise<RecordingDto | null> {
    const id = this.recordingId();
    if (!id || (this.state() !== 'recording' && this.state() !== 'paused')) return null;
    this.state.set('stopping');
    await this.closeDevice(); // delivers the last chunk while `sending` is still set
    this.sending = false;
    await this.chain;
    try {
      const rec = await this.ipc.invoke('recording:finish', { recordingId: id });
      this.state.set('idle');
      if (this.sendError) this.error.set(message(this.sendError));
      return rec;
    } catch (e) {
      this.error.set(message(e));
      this.state.set(e instanceof IpcError && e.code === 'EMPTY_RECORDING' ? 'idle' : 'error');
      return null;
    } finally {
      this.recordingId.set(null);
      this.level.set(0);
    }
  }

  /** Stop and delete what was recorded. */
  async discard(): Promise<void> {
    const id = this.recordingId();
    if (!id) return;
    this.state.set('stopping');
    this.sending = false;
    await this.closeDevice();
    await this.chain;
    try {
      await this.ipc.invoke('recording:discard', { recordingId: id });
      this.state.set('idle');
    } catch (e) {
      this.error.set(message(e));
      this.state.set('error');
    } finally {
      this.recordingId.set(null);
      this.level.set(0);
    }
  }

  private onChunk(pcm: Uint8Array, rms: number): void {
    this.level.set(rmsToLevel(rms));
    const id = this.recordingId();
    if (!this.sending || !id || this.sendError) return;
    const seq = this.seq++;
    this.samples += pcm.byteLength / 2;
    this.elapsedMs.set(Math.round((this.samples * 1000) / this.sampleRate));
    this.chain = this.chain.then(async () => {
      if (this.sendError) return;
      try {
        await this.ipc.invoke('recording:append', { recordingId: id, seq, pcm });
      } catch (e) {
        this.sendError = e;
        this.sending = false;
        // Keep what is already saved: finish the recording.
        if (this.state() === 'recording' || this.state() === 'paused') queueMicrotask(() => void this.stop());
      }
    });
  }

  private async closeDevice(): Promise<void> {
    const s = this.session;
    this.session = null;
    if (s) {
      try {
        await s.close();
      } catch {
        /* the device may already be gone */
      }
    }
  }
}
