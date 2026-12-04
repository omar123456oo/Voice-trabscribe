import { InjectionToken } from '@angular/core';

export interface AudioInput {
  deviceId: string;
  label: string;
}

export interface CaptureSession {
  sampleRate: number;
  /** Stop capturing. Remaining samples are delivered before this resolves. */
  close(): Promise<void>;
}

/** Microphone access, kept behind an interface so the recorder can be tested without hardware. */
export interface AudioBackend {
  listInputs(): Promise<AudioInput[]>;
  onDeviceChange(cb: () => void): () => void;
  open(deviceId: string | null, onChunk: (pcm: Uint8Array, rms: number) => void): Promise<CaptureSession>;
}

const CHUNKS_PER_SECOND = 4;

/** Web Audio implementation: getUserMedia → AudioWorklet (pcm-capture.js) → 16-bit PCM chunks. */
export class WebAudioBackend implements AudioBackend {
  async listInputs(): Promise<AudioInput[]> {
    const md = navigator.mediaDevices;
    if (!md?.enumerateDevices) return [];
    const all = await md.enumerateDevices();
    return all
      .filter((d) => d.kind === 'audioinput' && d.deviceId !== 'default' && d.deviceId !== 'communications')
      .map((d) => ({ deviceId: d.deviceId, label: d.label }));
  }

  onDeviceChange(cb: () => void): () => void {
    const md = navigator.mediaDevices;
    if (!md?.addEventListener) return () => undefined;
    md.addEventListener('devicechange', cb);
    return () => md.removeEventListener('devicechange', cb);
  }

  async open(deviceId: string | null, onChunk: (pcm: Uint8Array, rms: number) => void): Promise<CaptureSession> {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        ...(deviceId ? { deviceId: { exact: deviceId } } : {}),
        channelCount: 1,
        echoCancellation: false,
        noiseSuppression: false,
        autoGainControl: false,
      },
    });
    const ctx = new AudioContext();
    try {
      await ctx.audioWorklet.addModule('assets/worklets/pcm-capture.js');
    } catch (e) {
      stream.getTracks().forEach((t) => t.stop());
      await ctx.close();
      throw e;
    }
    const source = ctx.createMediaStreamSource(stream);
    const node = new AudioWorkletNode(ctx, 'pcm-capture', {
      numberOfInputs: 1,
      numberOfOutputs: 1,
      channelCount: 1,
      channelCountMode: 'explicit',
      channelInterpretation: 'speakers',
      processorOptions: { chunkSamples: Math.round(ctx.sampleRate / CHUNKS_PER_SECOND) },
    });
    // The node must reach the destination to be processed; a muted gain keeps the speakers silent.
    const mute = ctx.createGain();
    mute.gain.value = 0;
    source.connect(node).connect(mute).connect(ctx.destination);

    let onFinal: (() => void) | null = null;
    node.port.onmessage = (e: MessageEvent<{ pcm: ArrayBuffer; rms: number; final: boolean }>) => {
      if (e.data.pcm.byteLength) onChunk(new Uint8Array(e.data.pcm), e.data.rms);
      if (e.data.final) onFinal?.();
    };
    return {
      sampleRate: ctx.sampleRate,
      close: async () => {
        const flushed = new Promise<void>((resolve) => {
          onFinal = resolve;
          setTimeout(resolve, 1000);
        });
        node.port.postMessage('flush');
        await flushed;
        node.port.onmessage = null;
        source.disconnect();
        stream.getTracks().forEach((t) => t.stop());
        await ctx.close();
      },
    };
  }
}

export const AUDIO_BACKEND = new InjectionToken<AudioBackend>('AUDIO_BACKEND', {
  providedIn: 'root',
  factory: () => new WebAudioBackend(),
});
