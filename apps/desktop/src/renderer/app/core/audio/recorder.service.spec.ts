import { TestBed } from '@angular/core/testing';
import { provideZonelessChangeDetection } from '@angular/core';
import { IpcError, IpcService } from '../ipc.service';
import { AUDIO_BACKEND, type AudioBackend, type AudioInput } from './audio-backend';
import { RecorderService, rmsToLevel } from './recorder.service';

const PID = '3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11';
const RID = '4f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a12';

function fakeBackend(inputs: AudioInput[] = [{ deviceId: 'mic1', label: 'USB mic' }]) {
  let emit: (pcm: Uint8Array, rms: number) => void = () => undefined;
  let changed: () => void = () => undefined;
  const backend: AudioBackend = {
    listInputs: vi.fn(async () => inputs),
    onDeviceChange: (cb) => ((changed = cb), () => undefined),
    open: vi.fn(async (_id, onChunk) => {
      emit = onChunk;
      return { sampleRate: 16000, close: vi.fn(async () => undefined) };
    }),
  };
  return { backend, emit: (ms: number, rms = 0.1) => emit(new Uint8Array((16000 * ms) / 1000 * 2), rms), changed: () => changed() };
}

function setup(inputs?: AudioInput[], invokeImpl?: (ch: string, p: unknown) => Promise<unknown>) {
  const fb = fakeBackend(inputs);
  const invoke = vi.fn(
    invokeImpl ??
      (async (ch: string) => {
        if (ch === 'recording:start') return { id: RID, status: 'recording' };
        if (ch === 'recording:append') return { bytes: 1 };
        if (ch === 'recording:finish') return { id: RID, status: 'imported' };
        if (ch === 'recording:discard') return { ok: true };
        throw new Error(ch);
      }),
  );
  TestBed.configureTestingModule({
    providers: [
      provideZonelessChangeDetection(),
      { provide: IpcService, useValue: { invoke, on: () => () => undefined } },
      { provide: AUDIO_BACKEND, useValue: fb.backend },
    ],
  });
  return { svc: TestBed.inject(RecorderService), invoke, ...fb };
}

const appends = (invoke: ReturnType<typeof vi.fn>) => invoke.mock.calls.filter((c) => c[0] === 'recording:append');
const flush = () => new Promise((r) => setTimeout(r, 0));

describe('RecorderService', () => {
  it('records chunks in order and finishes', async () => {
    const { svc, invoke, emit } = setup();
    await svc.start(PID, 'mic1');
    expect(svc.state()).toBe('recording');
    expect(invoke).toHaveBeenCalledWith('recording:start', { projectId: PID, sampleRate: 16000, channels: 1 });
    emit(250);
    emit(250);
    await flush();
    expect(appends(invoke).map((c) => (c[1] as { seq: number }).seq)).toEqual([0, 1]);
    expect(svc.elapsedMs()).toBe(500);
    const rec = await svc.stop();
    expect(rec).toMatchObject({ id: RID, status: 'imported' });
    expect(svc.state()).toBe('idle');
  });

  it('recorder pause stops timer and chunk sending', async () => {
    const { svc, invoke, emit } = setup();
    await svc.start(PID, 'mic1');
    emit(250);
    svc.pause();
    expect(svc.state()).toBe('paused');
    emit(250);
    emit(250);
    await flush();
    expect(appends(invoke)).toHaveLength(1);
    expect(svc.elapsedMs()).toBe(250);
    svc.resume();
    emit(250);
    await flush();
    expect(appends(invoke).map((c) => (c[1] as { seq: number }).seq)).toEqual([0, 1]);
    expect(svc.elapsedMs()).toBe(500);
  });

  it('level meter maps RMS to 0..1', () => {
    expect(rmsToLevel(0)).toBe(0);
    expect(rmsToLevel(0.001)).toBe(0);
    expect(rmsToLevel(1)).toBe(1);
    expect(rmsToLevel(2)).toBe(1);
    expect(rmsToLevel(Math.pow(10, -30 / 20))).toBeCloseTo(0.5, 5);
    expect(rmsToLevel(Number.NaN)).toBe(0);
  });

  it('stops and keeps the audio when the engine refuses a chunk', async () => {
    const { svc, invoke, emit } = setup(undefined, async (ch) => {
      if (ch === 'recording:start') return { id: RID, status: 'recording' };
      if (ch === 'recording:append') throw new IpcError('DISK_FULL', 'The disk is full.');
      if (ch === 'recording:finish') return { id: RID, status: 'imported' };
      throw new Error(ch);
    });
    await svc.start(PID, 'mic1');
    emit(250);
    await flush();
    emit(250);
    await vi.waitFor(() => expect(invoke).toHaveBeenCalledWith('recording:finish', { recordingId: RID }));
    expect(appends(invoke)).toHaveLength(1);
    await vi.waitFor(() => expect(svc.error()).toBe('The disk is full.'));
  });

  it('discard closes the device and deletes the recording', async () => {
    const { svc, invoke } = setup();
    await svc.start(PID, 'mic1');
    await svc.discard();
    expect(invoke).toHaveBeenCalledWith('recording:discard', { recordingId: RID });
    expect(svc.state()).toBe('idle');
  });

  it('lists input devices and refreshes on device change', async () => {
    const { svc, backend, changed } = setup();
    await svc.refreshDevices();
    expect(svc.devices()).toEqual([{ deviceId: 'mic1', label: 'USB mic' }]);
    changed();
    await flush();
    expect(backend.listInputs).toHaveBeenCalledTimes(2);
  });
});
