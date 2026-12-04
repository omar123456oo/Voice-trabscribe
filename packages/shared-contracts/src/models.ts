import { z } from 'zod';

const count = z.number().int().nonnegative();

export const engineStateSchema = z.enum(['starting', 'ready', 'error', 'stopped']);
export type EngineState = z.infer<typeof engineStateSchema>;

export const engineStatusSchema = z.object({
  state: engineStateSchema,
  message: z.string().optional(),
  engineVersion: z.string().optional(),
  schemaRevision: z.string().optional(),
});
export type EngineStatusDto = z.infer<typeof engineStatusSchema>;

export const projectSchema = z.object({
  id: z.string().uuid(),
  name: z.string(),
  description: z.string().nullable(),
  status: z.enum(['active', 'archived']),
  createdAt: z.string(),
  updatedAt: z.string(),
});
export type ProjectDto = z.infer<typeof projectSchema>;

export const dashboardStatsSchema = z.object({
  totalProjects: count,
  totalRecordings: count,
  processedRecordings: count,
  jobs: z.object({ queued: count, running: count, failed: count, completed: count }),
  storage: z.object({ dataDirBytes: count, diskFreeBytes: count, diskTotalBytes: count }),
  models: z.object({ installed: count, verified: count }),
  recentProjects: z.array(projectSchema),
});
export type DashboardStatsDto = z.infer<typeof dashboardStatsSchema>;

export const gpuSchema = z.object({
  name: z.string(),
  vendor: z.string(),
  usable: z.boolean(),
  reason: z.string().optional(),
});

export const systemInfoSchema = z.object({
  os: z.string(),
  cpuModel: z.string(),
  cpuThreads: count,
  ramTotalBytes: count,
  ramAvailableBytes: count,
  gpus: z.array(gpuSchema),
  pythonVersion: z.string(),
  ffmpeg: z.object({ available: z.boolean(), version: z.string().optional() }),
});
export type SystemInfoDto = z.infer<typeof systemInfoSchema>;

export const uiLanguageSchema = z.enum(['en', 'ar']);
export type UiLanguage = z.infer<typeof uiLanguageSchema>;
export const uiThemeSchema = z.enum(['light', 'dark', 'system']);
export type UiTheme = z.infer<typeof uiThemeSchema>;

/** Every setting key the renderer may read or write, with its value schema. */
export const settingSchemas = {
  'ui.language': uiLanguageSchema,
  'ui.theme': uiThemeSchema,
} as const;
export type SettingKey = keyof typeof settingSchemas;
export type SettingValue<K extends SettingKey> = z.infer<(typeof settingSchemas)[K]>;
export const SETTING_KEYS = Object.keys(settingSchemas) as SettingKey[];

export const settingsMapSchema = z
  .object({
    'ui.language': uiLanguageSchema.optional(),
    'ui.theme': uiThemeSchema.optional(),
  })
  .strict();
export type SettingsMap = z.infer<typeof settingsMapSchema>;
