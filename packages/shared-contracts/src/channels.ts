import { z } from 'zod';
import {
  dashboardStatsSchema,
  engineStatusSchema,
  projectSchema,
  settingsMapSchema,
  systemInfoSchema,
  uiLanguageSchema,
  uiThemeSchema,
} from './models';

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

const empty = z.object({}).strict();

export const ipcContract = {
  'system:status': {
    request: z.object({ restart: z.boolean().optional() }).strict(),
    response: engineStatusSchema,
  },
  'system:info': { request: empty, response: systemInfoSchema },
  'projects:create': {
    request: z
      .object({
        name: z.string().trim().min(1).max(200),
        description: z.string().trim().max(2000).optional(),
      })
      .strict(),
    response: projectSchema,
  },
  'projects:list': {
    request: z
      .object({
        limit: z.number().int().min(1).max(500).optional(),
        includeArchived: z.boolean().optional(),
      })
      .strict(),
    response: z.array(projectSchema),
  },
  'dashboard:stats': { request: empty, response: dashboardStatsSchema },
  'settings:get': { request: empty, response: settingsMapSchema },
  'settings:set': {
    request: z.discriminatedUnion('key', [
      z.object({ key: z.literal('ui.language'), value: uiLanguageSchema }).strict(),
      z.object({ key: z.literal('ui.theme'), value: uiThemeSchema }).strict(),
    ]),
    response: settingsMapSchema,
  },
} as const satisfies Record<IpcChannel, { request: z.ZodType; response: z.ZodType }>;

export type IpcRequest<C extends IpcChannel> = z.input<(typeof ipcContract)[C]['request']>;
export type IpcResponse<C extends IpcChannel> = z.output<(typeof ipcContract)[C]['response']>;

export interface IpcErrorBody {
  code: string;
  message: string;
}
export type IpcResult<T> = { ok: true; data: T } | { ok: false; error: IpcErrorBody };

/** Engine JSON-RPC method that serves each channel (system:status is answered by main). */
export const ENGINE_METHOD: Record<Exclude<IpcChannel, 'system:status'>, string> = {
  'system:info': 'system.info',
  'projects:create': 'projects.create',
  'projects:list': 'projects.list',
  'dashboard:stats': 'dashboard.stats',
  'settings:get': 'settings.get',
  'settings:set': 'settings.set',
};

export function isIpcChannel(x: unknown): x is IpcChannel {
  return typeof x === 'string' && (IPC_CHANNELS as readonly string[]).includes(x);
}

export function isIpcEvent(x: unknown): x is IpcEvent {
  return typeof x === 'string' && (IPC_EVENTS as readonly string[]).includes(x);
}
