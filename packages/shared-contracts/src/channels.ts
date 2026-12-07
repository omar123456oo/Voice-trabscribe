import { z } from 'zod';
import {
  audioCandidateSchema,
  jobSchema,
  jobStatusSchema,
  modelSchema,
  peaksSchema,
  recordingSchema,
  dashboardStatsSchema,
  engineStatusSchema,
  projectSchema,
  settingsMapSchema,
  systemInfoSchema,
  transcriptSegmentSchema,
  speakerSchema,
  speakerRoleSchema,
  speakerRoleAssignmentSchema,
  topicSchema,
  topicSummarySchema,
  summaryStatementSchema,
  uiLanguageSchema,
  uiThemeSchema,
} from './models';

export { IPC_CHANNELS, IPC_EVENTS, isIpcChannel, isIpcEvent } from './allowlist';
export type { IpcChannel, IpcEvent } from './allowlist';
import type { IpcChannel } from './allowlist';

const empty = z.object({}).strict();
const id = z.string().uuid();
const byId = z.object({ id }).strict();
const projectName = z.string().trim().min(1).max(200);
const MAX_PCM_BYTES = 2 * 1024 * 1024;
const pcmBytes = z
  .custom<Uint8Array>((v) => v instanceof Uint8Array, { message: 'pcm must be bytes' })
  .refine((v) => v.byteLength > 0 && v.byteLength % 2 === 0, 'pcm must be 16-bit samples')
  .refine((v) => v.byteLength <= MAX_PCM_BYTES, 'pcm chunk too large');

/** Logos on PDF reports: `reportLogo` is a small PNG preview (data URL) of the user's logo, or null. */
export const brandingSchema = z.object({ reportLogo: z.string().nullable() }).strict();
export type Branding = z.infer<typeof brandingSchema>;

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
        query: z.string().trim().max(200).optional(),
        status: z.enum(['active', 'archived', 'all']).optional(),
      })
      .strict(),
    response: z.array(projectSchema),
  },
  'projects:get': { request: byId, response: projectSchema },
  'projects:rename': { request: z.object({ id, name: projectName }).strict(), response: projectSchema },
  'projects:set-archived': { request: z.object({ id, archived: z.boolean() }).strict(), response: projectSchema },
  'projects:delete': { request: byId, response: z.object({ ok: z.literal(true) }) },
  'projects:export': { request: byId, response: jobSchema.nullable() },
  'projects:restore': { request: empty, response: jobSchema.nullable() },
  /** Main shows a save dialog first; `null` when the user cancels it. */
  'reports:export': {
    request: z
      .object({
        recordingId: id,
        defaultName: z.string().max(400),
        reportType: z.enum(['A', 'B', 'C']).optional(),
        template: z.enum(['standard', 'compact', 'large']).optional(),
        language: z.enum(['en', 'ar']).optional(),
      })
      .strict(),
    response: z.object({ sizeBytes: z.number().int().nonnegative() }).nullable(),
  },
  'audio:pick-files': { request: empty, response: z.array(audioCandidateSchema) },
  'audio:import': {
    request: z.object({ projectId: id, tokens: z.array(z.string().min(16).max(128)).min(1).max(50) }).strict(),
    response: z.array(jobSchema),
  },
  'recordings:list': { request: z.object({ projectId: id }).strict(), response: z.array(recordingSchema) },
  'recordings:peaks': { request: byId, response: peaksSchema },
  'recording:start': {
    request: z
      .object({ projectId: id, sampleRate: z.number().int().min(8000).max(192000), channels: z.literal(1) })
      .strict(),
    response: recordingSchema,
  },
  'recording:append': {
    request: z.object({ recordingId: id, seq: z.number().int().min(0), pcm: pcmBytes }).strict(),
    response: z.object({ bytes: z.number().int().nonnegative() }),
  },
  'recording:finish': { request: z.object({ recordingId: id }).strict(), response: recordingSchema },
  'recording:discard': { request: z.object({ recordingId: id }).strict(), response: z.object({ ok: z.literal(true) }) },
  'jobs:list': {
    request: z
      .object({
        projectId: id.optional(),
        status: jobStatusSchema.optional(),
        limit: z.number().int().min(1).max(500).optional(),
      })
      .strict(),
    response: z.array(jobSchema),
  },
  'jobs:cancel': { request: byId, response: jobSchema },
  'dashboard:stats': { request: empty, response: dashboardStatsSchema },
  'branding:get': { request: empty, response: brandingSchema },
  'branding:pick-report-logo': { request: empty, response: brandingSchema.nullable() },
  'branding:remove-report-logo': { request: empty, response: brandingSchema },
  'settings:get': { request: empty, response: settingsMapSchema },
  'settings:set': {
    request: z.discriminatedUnion('key', [
      z.object({ key: z.literal('ui.language'), value: uiLanguageSchema }).strict(),
      z.object({ key: z.literal('ui.theme'), value: uiThemeSchema }).strict(),
    ]),
    response: settingsMapSchema,
  },
  'models:list': { request: empty, response: z.array(modelSchema) },
  'models:pick-package': { request: empty, response: z.object({ token: z.string().min(16) }).nullable() },
  'models:install': {
    request: z.object({ token: z.string().min(16).max(128) }).strict(),
    response: modelSchema,
  },
  'models:remove': { request: byId, response: z.object({ ok: z.literal(true) }) },
  'models:recommended': {
    request: empty,
    response: z.object({ modelKey: z.string(), reason: z.string() }),
  },
  'transcription:start': {
    request: z
      .object({
        recordingId: id,
        modelId: id,
        language: z.enum(['ar', 'en', 'auto']),
        vocabularyPrompt: z.string().optional(),
        replace: z.boolean().optional(),
      })
      .strict(),
    response: jobSchema,
  },
  'audio:enhance': {
    request: z.object({ recordingId: id, intensity: z.enum(['low', 'medium', 'high']) }).strict(),
    response: jobSchema,
  },
  'diarization:start': {
    request: z.object({ recordingId: id, replace: z.boolean().optional() }).strict(),
    response: jobSchema,
  },
  'speakers:list': { request: z.object({ recordingId: id }).strict(), response: z.array(speakerSchema) },
  'speakers:rename': {
    request: z.object({ id, displayName: z.string().trim().max(200).nullable() }).strict(),
    response: speakerSchema,
  },
  'speakers:merge': { request: z.object({ sourceId: id, targetId: id }).strict(), response: z.object({ ok: z.literal(true) }) },
  'speakers:reassign-segment': {
    request: z.object({ segmentId: id, speakerId: id }).strict(),
    response: z.object({ ok: z.literal(true) }),
  },
  'speakers:split': {
    request: z.object({ speakerId: id, segmentIds: z.array(id).min(1).max(100_000) }).strict(),
    response: speakerSchema,
  },
  'speaker-roles:list': { request: z.object({ recordingId: id }).strict(), response: z.array(speakerRoleAssignmentSchema) },
  'speaker-roles:suggest': { request: z.object({ recordingId: id }).strict(), response: z.array(speakerRoleAssignmentSchema) },
  'speaker-roles:confirm': { request: z.object({ assignmentId: id }).strict(), response: speakerRoleAssignmentSchema },
  'speaker-roles:set': {
    request: z.object({ speakerId: id, role: speakerRoleSchema, customRole: z.string().trim().max(64).nullable().optional() }).strict(),
    response: speakerRoleAssignmentSchema,
  },
  'topics:analyze': {
    request: z
      .object({ recordingId: id, replace: z.boolean().optional(), modelId: id.optional(), language: z.enum(['ar', 'en', 'auto']).optional() })
      .strict(),
    response: jobSchema,
  },
  'topics:list': { request: z.object({ recordingId: id }).strict(), response: z.array(topicSchema) },
  'topics:rename': { request: z.object({ id, title: z.string().trim().max(200).nullable() }).strict(), response: topicSchema },
  'topics:merge': { request: z.object({ targetId: id, sourceId: id }).strict(), response: topicSchema },
  'topics:split': {
    request: z.object({ id, atSegmentId: id, title: z.string().trim().min(1).max(200).optional() }).strict(),
    response: topicSchema,
  },
  'topics:reorder': {
    request: z.object({ recordingId: id, orderedIds: z.array(id).max(10_000) }).strict(),
    response: z.object({ ok: z.literal(true) }),
  },
  'topics:summaries': { request: z.object({ topicId: id }).strict(), response: z.array(topicSummarySchema) },
  'topics:edit-summary': {
    request: z.object({ topicId: id, statements: z.array(summaryStatementSchema).max(500) }).strict(),
    response: topicSummarySchema,
  },
  'topics:regenerate': { request: z.object({ topicId: id }).strict(), response: jobSchema },
  'transcripts:list': { request: z.object({ recordingId: id }).strict(), response: z.array(transcriptSegmentSchema) },
  'transcripts:update-segment': {
    request: z.object({ id, editedText: z.string() }).strict(),
    response: transcriptSegmentSchema,
  },
  'transcripts:reset-segment': { request: byId, response: transcriptSegmentSchema },
} as const satisfies Record<IpcChannel, { request: z.ZodType; response: z.ZodType }>;

export type IpcRequest<C extends IpcChannel> = z.input<(typeof ipcContract)[C]['request']>;
export type IpcResponse<C extends IpcChannel> = z.output<(typeof ipcContract)[C]['response']>;

export interface IpcErrorBody {
  code: string;
  message: string;
  data?: Record<string, unknown>;
}
export type IpcResult<T> = { ok: true; data: T } | { ok: false; error: IpcErrorBody };

/** Channels that main answers itself (dialogs, tokens, binary conversion) before calling the engine. */
export const MAIN_HANDLED_CHANNELS = [
  'system:status',
  'audio:pick-files',
  'audio:import',
  'recording:append',
  'projects:export',
  'projects:restore',
  'reports:export',
  'models:pick-package',
  'models:install',
  'branding:pick-report-logo',
] as const satisfies readonly IpcChannel[];
export type MainHandledChannel = (typeof MAIN_HANDLED_CHANNELS)[number];

/** Engine JSON-RPC method for every pass-through channel. */
export const ENGINE_METHOD: Record<Exclude<IpcChannel, MainHandledChannel>, string> = {
  'system:info': 'system.info',
  'projects:create': 'projects.create',
  'projects:list': 'projects.list',
  'dashboard:stats': 'dashboard.stats',
  'branding:get': 'branding.get',
  'branding:remove-report-logo': 'branding.removeReportLogo',
  'settings:get': 'settings.get',
  'settings:set': 'settings.set',
  'projects:get': 'projects.get',
  'projects:rename': 'projects.rename',
  'projects:set-archived': 'projects.set_archived',
  'projects:delete': 'projects.delete',
  'recordings:list': 'recordings.list',
  'recordings:peaks': 'recordings.peaks',
  'recording:start': 'recordings.start_live',
  'recording:finish': 'recordings.finish_live',
  'recording:discard': 'recordings.discard_live',
  'jobs:list': 'jobs.list',
  'jobs:cancel': 'jobs.cancel',
  'models:list': 'models.list',
  'models:remove': 'models.remove',
  'models:recommended': 'models.recommended',
  'transcription:start': 'transcription.start',
  'audio:enhance': 'audio.enhance',
  'diarization:start': 'diarization.start',
  'speakers:list': 'speakers.list',
  'speakers:rename': 'speakers.rename',
  'speakers:merge': 'speakers.merge',
  'speakers:reassign-segment': 'speakers.reassignSegment',
  'speakers:split': 'speakers.split',
  'speaker-roles:list': 'speakerRoles.list',
  'speaker-roles:suggest': 'speakerRoles.suggest',
  'speaker-roles:confirm': 'speakerRoles.confirm',
  'speaker-roles:set': 'speakerRoles.set',
  'topics:analyze': 'topics.analyze',
  'topics:list': 'topics.list',
  'topics:rename': 'topics.rename',
  'topics:merge': 'topics.merge',
  'topics:split': 'topics.split',
  'topics:reorder': 'topics.reorder',
  'topics:summaries': 'topics.summaries',
  'topics:edit-summary': 'topics.editSummary',
  'topics:regenerate': 'topics.regenerate',
  'transcripts:list': 'transcripts.list',
  'transcripts:update-segment': 'transcripts.updateSegment',
  'transcripts:reset-segment': 'transcripts.resetSegment',
};
