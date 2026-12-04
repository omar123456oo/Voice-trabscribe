import { describe, expect, it } from 'vitest';
import { IPC_EVENTS, ipcContract, isIpcChannel, jobSchema, recordingSchema } from '../src/index';

const job = {
  id: '3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11',
  projectId: '3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a12',
  recordingId: null,
  jobType: 'import_audio',
    label: 'a.wav',
  status: 'running',
  progress: 0.5,
  stage: 'copying',
  errorMessage: null,
  createdAt: '2026-12-04T00:00:00Z',
  startedAt: '2026-12-04T00:00:01Z',
  finishedAt: null,
};

describe('phase 2 channels', () => {
  it('declares new channels', () => {
    for (const c of ['projects:get', 'projects:rename', 'projects:set-archived', 'projects:delete', 'audio:pick-files',
      'audio:import', 'recordings:list', 'recordings:peaks', 'recording:start', 'recording:append', 'recording:finish',
      'recording:discard', 'jobs:list', 'jobs:cancel', 'projects:export', 'projects:restore']) {
      expect(isIpcChannel(c), c).toBe(true);
    }
    expect(IPC_EVENTS).toContain('jobs:updated');
  });

  it('recording:append rejects odd-length pcm', () => {
    const s = ipcContract['recording:append'].request;
    const base = { recordingId: job.id, seq: 0 };
    expect(s.safeParse({ ...base, pcm: new Uint8Array(4) }).success).toBe(true);
    expect(s.safeParse({ ...base, pcm: new Uint8Array(3) }).success).toBe(false);
    expect(s.safeParse({ ...base, pcm: new Uint8Array(2 * 1024 * 1024 + 2) }).success).toBe(false);
    expect(s.safeParse({ ...base, pcm: 'AAAA' }).success).toBe(false);
    expect(s.safeParse({ ...base, seq: -1, pcm: new Uint8Array(2) }).success).toBe(false);
  });

  it('audio:import rejects empty tokens', () => {
    const s = ipcContract['audio:import'].request;
    expect(s.safeParse({ projectId: job.id, tokens: [] }).success).toBe(false);
    expect(s.safeParse({ projectId: job.id, tokens: ['a'.repeat(32)] }).success).toBe(true);
  });

  it('projects:list accepts query and status', () => {
    const s = ipcContract['projects:list'].request;
    expect(s.safeParse({ query: 'مشروع', status: 'archived' }).success).toBe(true);
    expect(s.safeParse({ status: 'deleted' }).success).toBe(false);
    expect(s.safeParse({ query: 'x'.repeat(201) }).success).toBe(false);
  });

  it('recording:start bounds sample rate and channels', () => {
    const s = ipcContract['recording:start'].request;
    expect(s.safeParse({ projectId: job.id, sampleRate: 48000, channels: 1 }).success).toBe(true);
    expect(s.safeParse({ projectId: job.id, sampleRate: 4000, channels: 1 }).success).toBe(false);
    expect(s.safeParse({ projectId: job.id, sampleRate: 48000, channels: 2 }).success).toBe(false);
  });

  it('jobs:updated payload validates', () => {
    expect(jobSchema.safeParse(job).success).toBe(true);
    expect(jobSchema.safeParse({ ...job, progress: 1.5 }).success).toBe(false);
    expect(jobSchema.safeParse({ ...job, status: 'paused' }).success).toBe(false);
  });

  it('recording dto accepts recovered status with note', () => {
    const r = {
      id: job.id, projectId: job.projectId, source: 'live', fileName: 'rec.wav', format: 'wav', codec: 'pcm_s16le',
      durationMs: 5000, sampleRate: 48000, channels: 1, sizeBytes: 480044, status: 'recovered',
      note: 'Recovered after the application closed unexpectedly', createdAt: job.createdAt,
    };
    expect(recordingSchema.safeParse(r).success).toBe(true);
  });
});
