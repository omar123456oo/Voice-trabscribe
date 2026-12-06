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

const isoString = z.string();
const uuid = z.string().uuid();

export const recordingStatusSchema = z.enum(['imported', 'recording', 'recovered', 'processing', 'processed', 'failed']);
export const recordingSchema = z.object({
  id: uuid,
  projectId: uuid,
  source: z.enum(['import', 'live']),
  fileName: z.string(),
  format: z.string().nullable(),
  codec: z.string().nullable(),
  durationMs: count.nullable(),
  sampleRate: count.nullable(),
  channels: count.nullable(),
  sizeBytes: count.nullable(),
  status: recordingStatusSchema,
  note: z.string().nullable(),
  createdAt: isoString,
  hasEnhancedAudio: z.boolean().optional(),
});
export type RecordingDto = z.infer<typeof recordingSchema>;

export const audioInfoSchema = z.object({
  format: z.string(),
  codec: z.string(),
  durationMs: count,
  sampleRate: count,
  channels: count,
});
export type AudioInfoDto = z.infer<typeof audioInfoSchema>;

export const errorBodySchema = z.object({ code: z.string(), message: z.string() });

export const audioCandidateSchema = z.object({
  token: z.string().min(16),
  fileName: z.string(),
  sizeBytes: count,
  ok: z.boolean(),
  error: errorBodySchema.optional(),
  info: audioInfoSchema.optional(),
});
export type AudioCandidateDto = z.infer<typeof audioCandidateSchema>;

export const jobTypeSchema = z.enum(['import_audio', 'export_project', 'restore_project', 'transcribe', 'enhance', 'diarize', 'analyze_topics', 'summarize_topic']);
export const jobStatusSchema = z.enum(['queued', 'running', 'completed', 'failed', 'cancelled']);
export const jobSchema = z.object({
  id: uuid,
  projectId: uuid.nullable(),
  recordingId: uuid.nullable(),
  jobType: jobTypeSchema,
  /** Short human label, e.g. the imported file name. */
  label: z.string().nullable(),
  status: jobStatusSchema,
  progress: z.number().min(0).max(1),
  stage: z.string().nullable(),
  errorMessage: z.string().nullable(),
  createdAt: isoString,
  startedAt: isoString.nullable(),
  finishedAt: isoString.nullable(),
});
export type JobDto = z.infer<typeof jobSchema>;

export const modelKindSchema = z.enum(['asr', 'vad', 'denoise', 'diarization', 'llm', 'embedding']);
export type ModelKind = z.infer<typeof modelKindSchema>;
export const modelStatusSchema = z.enum(['installed', 'verified', 'invalid']);
export type ModelStatus = z.infer<typeof modelStatusSchema>;
export const modelSchema = z.object({
  id: uuid,
  kind: modelKindSchema,
  name: z.string(),
  version: z.string(),
  sizeBytes: count,
  licence: z.string(),
  status: modelStatusSchema,
  installedAt: isoString,
});
export type ModelDto = z.infer<typeof modelSchema>;

export const transcriptSegmentSchema = z.object({
  id: uuid,
  recordingId: uuid,
  speakerId: uuid.nullable(),
  seq: count,
  startMs: count,
  endMs: count,
  originalText: z.string(),
  editedText: z.string().nullable(),
  language: z.string().nullable(),
  confidence: z.number().nullable(),
  speakerConfidence: z.number().nullable().optional(),
  isOverlap: z.boolean(),
  isUserModified: z.boolean(),
  updatedAt: isoString,
});
export type TranscriptSegmentDto = z.infer<typeof transcriptSegmentSchema>;

export const peaksSchema = z.object({
  recordingId: uuid,
  samplesPerSecond: z.number().int().positive(),
  peaks: z.array(z.number().min(0).max(1)),
});
export type PeaksDto = z.infer<typeof peaksSchema>;

export const speakerSchema = z.object({
  id: uuid,
  recordingId: uuid,
  label: z.string(),
  displayName: z.string().nullable(),
  color: z.string().nullable(),
  isMergedInto: uuid.nullable(),
});
export type SpeakerDto = z.infer<typeof speakerSchema>;

export const speakerRoleSchema = z.enum(['pilot', 'gci', 'unknown', 'other']);
export type SpeakerRole = z.infer<typeof speakerRoleSchema>;

export const speakerRoleAssignmentSchema = z.object({
  id: uuid,
  speakerId: uuid,
  role: speakerRoleSchema,
  customRole: z.string().nullable(),
  source: z.enum(['ai', 'user', 'mapping']),
  confidence: z.number().nullable(),
  isConfirmed: z.boolean(),
  createdAt: isoString,
});
export type SpeakerRoleAssignmentDto = z.infer<typeof speakerRoleAssignmentSchema>;

export const summaryStatementSchema = z.object({ text: z.string(), segmentIds: z.array(uuid) });
export type SummaryStatementDto = z.infer<typeof summaryStatementSchema>;

export const topicSummarySchema = z.object({
  id: uuid,
  topicId: uuid,
  language: z.string(),
  version: z.number().int(),
  statements: z.array(summaryStatementSchema),
  isAiGenerated: z.boolean(),
  modelId: uuid.nullable(),
  createdAt: isoString,
});
export type TopicSummaryDto = z.infer<typeof topicSummarySchema>;

export const topicSchema = z.object({
  id: uuid,
  recordingId: uuid,
  title: z.string(),
  titleOriginal: z.string(),
  titleEdited: z.string().nullable(),
  displayOrder: z.number().int(),
  startMs: z.number().int(),
  endMs: z.number().int(),
  segmentIds: z.array(uuid),
  summary: topicSummarySchema.nullable(),
  summaryVersions: z.number().int(),
});
export type TopicDto = z.infer<typeof topicSchema>;
