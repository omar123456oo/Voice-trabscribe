import { describe, expect, it } from 'vitest';
import { IPC_CHANNELS } from '../src/allowlist';
import { modelSchema, modelKindSchema, modelStatusSchema, transcriptSegmentSchema, jobTypeSchema } from '../src/models';

const MODEL = {
  id: '3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11',
  kind: 'asr',
  name: 'whisper-small',
  version: '1.0.0',
  sizeBytes: 123456,
  licence: 'MIT',
  status: 'verified',
  installedAt: '2026-12-04T00:00:00Z',
};

const SEGMENT = {
  id: '4f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a12',
  recordingId: '3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11',
  speakerId: null,
  seq: 0,
  startMs: 0,
  endMs: 1200,
  originalText: 'مرحبا بكم',
  editedText: null,
  language: 'ar',
  confidence: 0.92,
  isOverlap: false,
  isUserModified: false,
  updatedAt: '2026-12-04T00:00:00Z',
};

const NEW_CHANNELS = [
  'models:list',
  'models:pick-package',
  'models:install',
  'models:remove',
  'models:recommended',
  'transcription:start',
  'transcripts:list',
  'transcripts:update-segment',
  'transcripts:reset-segment',
] as const;

describe('phase 3 model schemas', () => {
  it('round-trips a valid model dto', () => {
    expect(modelSchema.parse(MODEL)).toEqual(MODEL);
    expect(modelKindSchema.parse('asr')).toBe('asr');
    expect(modelStatusSchema.parse('verified')).toBe('verified');
  });

  it('rejects an invalid status', () => {
    expect(modelSchema.safeParse({ ...MODEL, status: 'bogus' }).success).toBe(false);
  });
});

describe('phase 3 transcript segment schema', () => {
  it('round-trips a valid segment dto', () => {
    expect(transcriptSegmentSchema.parse(SEGMENT)).toEqual(SEGMENT);
  });

  it('accepts a user-edited segment', () => {
    const edited = { ...SEGMENT, editedText: 'مرحبا بكم جميعا', isUserModified: true };
    expect(transcriptSegmentSchema.parse(edited)).toEqual(edited);
  });
});

describe('phase 3 job type schema', () => {
  it('accepts the transcribe job type', () => {
    expect(jobTypeSchema.parse('transcribe')).toBe('transcribe');
  });
});

describe('phase 3 channel allowlist', () => {
  it('declares every new channel', () => {
    for (const c of NEW_CHANNELS) {
      expect(IPC_CHANNELS).toContain(c);
    }
  });
});
