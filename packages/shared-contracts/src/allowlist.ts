// Dependency-free allowlist, safe to bundle into the sandboxed preload.

export const IPC_CHANNELS = [
  'system:status',
  'system:info',
  'projects:create',
  'projects:list',
  'dashboard:stats',
  'settings:get',
  'settings:set',
] as const;
export type IpcChannel = (typeof IPC_CHANNELS)[number];

export const IPC_EVENTS = ['engine:status-changed'] as const;
export type IpcEvent = (typeof IPC_EVENTS)[number];

export function isIpcChannel(x: unknown): x is IpcChannel {
  return typeof x === 'string' && (IPC_CHANNELS as readonly string[]).includes(x);
}

export function isIpcEvent(x: unknown): x is IpcEvent {
  return typeof x === 'string' && (IPC_EVENTS as readonly string[]).includes(x);
}
