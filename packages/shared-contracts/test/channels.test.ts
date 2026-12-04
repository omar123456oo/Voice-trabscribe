import { describe, expect, it } from 'vitest';
import { IPC_CHANNELS, IPC_EVENTS, ipcContract, isIpcChannel, isIpcEvent } from '../src/index';

const ARABIC_NAME = 'مشروع تجريبي – Test 1';

const validStats = {
  totalProjects: 0,
  totalRecordings: 0,
  processedRecordings: 0,
  jobs: { queued: 0, running: 0, failed: 0, completed: 0 },
  storage: { dataDirBytes: 0, diskFreeBytes: 10, diskTotalBytes: 20 },
  models: { installed: 0, verified: 0 },
  recentProjects: [],
};

describe('channel allowlist', () => {
  it('rejects unknown channel', () => {
    expect(isIpcChannel('fs:read')).toBe(false);
    expect(isIpcChannel(42)).toBe(false);
    expect(isIpcChannel(undefined)).toBe(false);
  });

  it('accepts every declared channel and has a contract for each', () => {
    for (const c of IPC_CHANNELS) {
      expect(isIpcChannel(c)).toBe(true);
      expect(ipcContract[c].request).toBeDefined();
      expect(ipcContract[c].response).toBeDefined();
    }
  });

  it('declares engine status event', () => {
    expect(IPC_EVENTS).toContain('engine:status-changed');
    expect(isIpcEvent('engine:status-changed')).toBe(true);
    expect(isIpcEvent('other')).toBe(false);
  });
});

describe('projects:create', () => {
  const schema = ipcContract['projects:create'].request;

  it('rejects empty and 201-char name', () => {
    expect(schema.safeParse({ name: '' }).success).toBe(false);
    expect(schema.safeParse({ name: '    ' }).success).toBe(false);
    expect(schema.safeParse({ name: 'x'.repeat(201) }).success).toBe(false);
    expect(schema.safeParse({ name: 'x'.repeat(200) }).success).toBe(true);
  });

  it("accepts Arabic name 'مشروع تجريبي – Test 1' unchanged", () => {
    const r = schema.safeParse({ name: ARABIC_NAME });
    expect(r.success).toBe(true);
    expect(r.data?.name).toBe(ARABIC_NAME);
  });

  it('trims surrounding whitespace', () => {
    expect(schema.parse({ name: `  ${ARABIC_NAME} ` }).name).toBe(ARABIC_NAME);
  });

  it('rejects description over 2000 chars and unknown keys', () => {
    expect(schema.safeParse({ name: 'a', description: 'd'.repeat(2001) }).success).toBe(false);
    expect(schema.safeParse({ name: 'a', extra: 1 }).success).toBe(false);
  });
});

describe('settings', () => {
  it('settings:set rejects unknown key', () => {
    const s = ipcContract['settings:set'].request;
    expect(s.safeParse({ key: 'evil.key', value: 'x' }).success).toBe(false);
  });

  it('settings:set validates value per key', () => {
    const s = ipcContract['settings:set'].request;
    expect(s.safeParse({ key: 'ui.language', value: 'ar' }).success).toBe(true);
    expect(s.safeParse({ key: 'ui.language', value: 'fr' }).success).toBe(false);
    expect(s.safeParse({ key: 'ui.theme', value: 'dark' }).success).toBe(true);
    expect(s.safeParse({ key: 'ui.theme', value: 'ar' }).success).toBe(false);
  });
});

describe('dashboard:stats', () => {
  const res = ipcContract['dashboard:stats'].response;

  it('accepts valid stats', () => {
    expect(res.safeParse(validStats).success).toBe(true);
  });

  it('response rejects negative counts', () => {
    expect(res.safeParse({ ...validStats, totalProjects: -1 }).success).toBe(false);
    expect(res.safeParse({ ...validStats, jobs: { ...validStats.jobs, failed: -3 } }).success).toBe(false);
  });
});

describe('system:status', () => {
  it('accepts optional restart flag and rejects others', () => {
    const s = ipcContract['system:status'].request;
    expect(s.safeParse({}).success).toBe(true);
    expect(s.safeParse({ restart: true }).success).toBe(true);
    expect(s.safeParse({ restart: 'yes' }).success).toBe(false);
  });
});
