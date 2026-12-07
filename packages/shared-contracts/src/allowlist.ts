// Dependency-free allowlist, safe to bundle into the sandboxed preload.

export const IPC_CHANNELS = [
  'system:status',
  'system:info',
  'projects:create',
  'projects:list',
  'dashboard:stats',
  'branding:get',
  'branding:pick-report-logo',
  'branding:remove-report-logo',
  'settings:get',
  'settings:set',
  'projects:get',
  'projects:rename',
  'projects:set-archived',
  'projects:delete',
  'projects:export',
  'projects:restore',
  'reports:export',
  'audio:pick-files',
  'audio:import',
  'recordings:list',
  'recordings:peaks',
  'recording:start',
  'recording:append',
  'recording:finish',
  'recording:discard',
  'jobs:list',
  'jobs:cancel',
  'models:list',
  'models:pick-package',
  'models:install',
  'models:remove',
  'models:recommended',
  'transcription:start',
  'audio:enhance',
  'diarization:start',
  'speakers:list',
  'speakers:rename',
  'speakers:merge',
  'speakers:reassign-segment',
  'speakers:split',
  'speaker-roles:list',
  'speaker-roles:suggest',
  'speaker-roles:confirm',
  'speaker-roles:set',
  'topics:analyze',
  'topics:list',
  'topics:rename',
  'topics:merge',
  'topics:split',
  'topics:reorder',
  'topics:summaries',
  'topics:edit-summary',
  'topics:regenerate',
  'transcripts:list',
  'transcripts:update-segment',
  'transcripts:reset-segment',
] as const;
export type IpcChannel = (typeof IPC_CHANNELS)[number];

export const IPC_EVENTS = ['engine:status-changed', 'jobs:updated'] as const;
export type IpcEvent = (typeof IPC_EVENTS)[number];

export function isIpcChannel(x: unknown): x is IpcChannel {
  return typeof x === 'string' && (IPC_CHANNELS as readonly string[]).includes(x);
}

export function isIpcEvent(x: unknown): x is IpcEvent {
  return typeof x === 'string' && (IPC_EVENTS as readonly string[]).includes(x);
}
