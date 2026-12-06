import { ChangeDetectionStrategy, Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import type { TopicDto, TopicSummaryDto, TranscriptSegmentDto } from '@ovi/shared-contracts';
import { describeError } from '../../core/errors';
import { formatTime } from '../../core/format';
import { TranslationService } from '../../core/i18n/translation.service';
import { IpcService } from '../../core/ipc.service';
import { JobsService } from '../../core/jobs.service';
import { NotificationService } from '../../core/notification.service';

/**
 * Topics of one recording: title (editable), time range, AI summary whose every statement links to the
 * transcript segments it is based on. Merge with next, split at a segment, reorder, edit, regenerate,
 * and compare summary versions.
 */
@Component({
  selector: 'ovi-topics-panel',
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './topics-panel.component.html',
  styleUrl: './topics-panel.component.scss',
})
export class TopicsPanelComponent {
  protected readonly i18n = inject(TranslationService);
  private readonly ipc = inject(IpcService);
  private readonly jobs = inject(JobsService);
  private readonly notify = inject(NotificationService, { optional: true });

  readonly recordingId = input.required<string>();
  readonly refreshKey = input<string>('');
  readonly readOnly = input<boolean>(false);
  readonly seekTo = output<number>();

  protected readonly topics = signal<TopicDto[] | null>(null);
  protected readonly segments = signal<Map<string, TranscriptSegmentDto>>(new Map());
  protected readonly error = signal('');
  protected readonly busy = signal(false);
  /** Topic id whose summary is in edit mode, with the draft statements. */
  protected readonly editing = signal<{ topicId: string; texts: string[] } | null>(null);
  /** Topic id → all summary versions, when the compare view is open. */
  protected readonly versions = signal<Map<string, TopicSummaryDto[]>>(new Map());

  protected readonly ordered = computed(() => [...(this.topics() ?? [])].sort((a, b) => a.displayOrder - b.displayOrder));

  constructor() {
    effect(() => {
      const id = this.recordingId();
      this.refreshKey();
      untracked(() => void this.load(id));
    });
  }

  async load(recordingId = this.recordingId()): Promise<void> {
    this.error.set('');
    try {
      const [topics, segs] = await Promise.all([
        this.ipc.invoke('topics:list', { recordingId }),
        this.ipc.invoke('transcripts:list', { recordingId }),
      ]);
      if (this.recordingId() !== recordingId) return;
      this.topics.set(topics);
      this.segments.set(new Map(segs.map((s) => [s.id, s])));
      this.editing.set(null);
      this.versions.set(new Map());
    } catch (e) {
      this.error.set(describeError(this.i18n, e));
    }
  }

  protected time(ms: number): string {
    return formatTime(ms);
  }

  protected citeLabel(segId: string): string {
    const s = this.segments().get(segId);
    return s ? formatTime(s.startMs) : '?';
  }

  protected cite(segId: string): void {
    const s = this.segments().get(segId);
    if (s) this.seekTo.emit(s.startMs);
  }

  protected segmentsOf(t: TopicDto): TranscriptSegmentDto[] {
    return t.segmentIds.map((id) => this.segments().get(id)).filter((s): s is TranscriptSegmentDto => !!s);
  }

  protected snippet(s: TranscriptSegmentDto): string {
    const text = s.editedText ?? s.originalText;
    return `${formatTime(s.startMs)} · ${text.length > 50 ? text.slice(0, 50) + '…' : text}`;
  }

  protected async rename(t: TopicDto, value: string): Promise<void> {
    const next = value.trim() || null;
    if ((next ?? t.titleOriginal) === t.title) return;
    await this.run(async () => this.replace(await this.ipc.invoke('topics:rename', { id: t.id, title: next })));
  }

  protected async move(t: TopicDto, delta: -1 | 1): Promise<void> {
    const list = this.ordered().map((x) => x.id);
    const i = list.indexOf(t.id);
    const j = i + delta;
    if (j < 0 || j >= list.length) return;
    [list[i], list[j]] = [list[j], list[i]];
    await this.run(async () => {
      await this.ipc.invoke('topics:reorder', { recordingId: this.recordingId(), orderedIds: list });
      await this.load();
    });
  }

  protected async mergeNext(t: TopicDto): Promise<void> {
    const list = this.ordered();
    const next = list[list.indexOf(t) + 1];
    if (!next) return;
    await this.run(async () => {
      await this.ipc.invoke('topics:merge', { targetId: t.id, sourceId: next.id });
      await this.load();
    });
  }

  protected async split(t: TopicDto, atSegmentId: string): Promise<void> {
    if (!atSegmentId) return;
    await this.run(async () => {
      await this.ipc.invoke('topics:split', { id: t.id, atSegmentId, title: this.i18n.t('topics.newTopic') });
      await this.load();
    });
  }

  protected async regenerate(t: TopicDto): Promise<void> {
    await this.run(async () => {
      this.jobs.upsert(await this.ipc.invoke('topics:regenerate', { topicId: t.id }));
      this.notify?.success(this.i18n.t('topics.regenerating'));
    });
  }

  protected startEdit(t: TopicDto): void {
    this.editing.set({ topicId: t.id, texts: (t.summary?.statements ?? []).map((s) => s.text) });
  }

  protected setDraft(i: number, value: string): void {
    const e = this.editing();
    if (!e) return;
    const texts = [...e.texts];
    texts[i] = value;
    this.editing.set({ ...e, texts });
  }

  protected async saveEdit(t: TopicDto): Promise<void> {
    const e = this.editing();
    if (!e || !t.summary) return;
    // Each edited statement keeps its own citations; an emptied statement is removed.
    const statements = t.summary.statements
      .map((s, i) => ({ text: (e.texts[i] ?? '').trim(), segmentIds: s.segmentIds }))
      .filter((s) => s.text);
    await this.run(async () => {
      await this.ipc.invoke('topics:edit-summary', { topicId: t.id, statements });
      await this.load();
    });
  }

  protected async toggleVersions(t: TopicDto): Promise<void> {
    const map = new Map(this.versions());
    if (map.has(t.id)) {
      map.delete(t.id);
      this.versions.set(map);
      return;
    }
    await this.run(async () => {
      map.set(t.id, (await this.ipc.invoke('topics:summaries', { topicId: t.id })).slice().reverse());
      this.versions.set(map);
    });
  }

  private replace(updated: TopicDto): void {
    this.topics.set((this.topics() ?? []).map((t) => (t.id === updated.id ? updated : t)));
  }

  private async run(fn: () => Promise<void>): Promise<void> {
    if (this.readOnly()) return;
    this.busy.set(true);
    try {
      await fn();
    } catch (e) {
      this.notify?.error(describeError(this.i18n, e));
    } finally {
      this.busy.set(false);
    }
  }
}
