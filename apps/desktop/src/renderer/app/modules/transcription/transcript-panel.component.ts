import { ChangeDetectionStrategy, Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import type { SpeakerDto, TranscriptSegmentDto } from '@ovi/shared-contracts';
import { formatTime } from '../../core/format';
import { TranslationService } from '../../core/i18n/translation.service';
import { describeError } from '../../core/errors';
import { IpcService } from '../../core/ipc.service';
import { NotificationService } from '../../core/notification.service';
import { speakerName } from '../speakers/speakers-panel.component';

/** Editable transcript, synced to the audio player's current position, with per-segment speaker correction. */
@Component({
  selector: 'ovi-transcript-panel',
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './transcript-panel.component.html',
  styleUrl: './transcript-panel.component.scss',
})
export class TranscriptPanelComponent {
  protected readonly i18n = inject(TranslationService);
  private readonly ipc = inject(IpcService);
  private readonly notify = inject(NotificationService, { optional: true });

  readonly recordingId = input.required<string>();
  /** Player's current playback position in milliseconds, for highlighting the active segment. */
  readonly currentTimeMs = input<number>(0);
  /**
   * Changes whenever a transcribe job for this recording finishes (e.g. `ProjectDetailComponent`'s
   * `finishedKey`), so the panel reloads after a re-transcription instead of showing a stale or
   * about-to-be-replaced list (I6). The recording id alone does not change on a replace.
   */
  readonly refreshKey = input<string>('');
  /** True while a transcribe job for this recording is queued or running: segments are read-only,
   * so an in-flight edit can never be lost to (or collide with) the job that is about to replace them. */
  readonly readOnly = input<boolean>(false);
  readonly seekTo = output<number>();
  /** Emitted after a segment's speaker changed or segments were split off into a new speaker. */
  readonly speakersChanged = output<void>();

  protected readonly segments = signal<TranscriptSegmentDto[] | null>(null);
  protected readonly error = signal('');
  protected readonly speakers = signal<SpeakerDto[]>([]);
  protected readonly activeSpeakers = computed(() => this.speakers().filter((sp) => !sp.isMergedInto));
  protected readonly selection = signal<ReadonlySet<string>>(new Set());
  /** The one speaker every selected segment shares, or null (split is only allowed then). */
  protected readonly splitSpeaker = computed(() => {
    const ids = this.selection();
    if (!ids.size) return null;
    const owners = new Set(this.sorted().filter((s) => ids.has(s.id)).map((s) => s.speakerId));
    const [only] = [...owners];
    return owners.size === 1 && only ? only : null;
  });

  protected readonly sorted = computed(() => [...(this.segments() ?? [])].sort((a, b) => a.seq - b.seq));
  protected readonly activeId = computed(() => {
    const t = this.currentTimeMs();
    return this.sorted().find((s) => t >= s.startMs && t < s.endMs)?.id ?? null;
  });

  constructor() {
    effect(() => {
      const id = this.recordingId();
      this.refreshKey();
      untracked(() => void this.load(id));
    });
  }

  private async load(recordingId: string): Promise<void> {
    this.error.set('');
    try {
      const [list, speakers] = await Promise.all([
        this.ipc.invoke('transcripts:list', { recordingId }),
        this.ipc.invoke('speakers:list', { recordingId }).catch(() => [] as SpeakerDto[]),
      ]);
      if (this.recordingId() !== recordingId) return;
      this.segments.set(list);
      this.speakers.set(speakers);
      this.selection.set(new Set());
    } catch (e) {
      this.error.set(describeError(this.i18n, e));
    }
  }

  protected text(s: TranscriptSegmentDto): string {
    return s.editedText ?? s.originalText;
  }

  protected time(ms: number): string {
    return formatTime(ms);
  }

  protected select(s: TranscriptSegmentDto): void {
    this.seekTo.emit(s.startMs);
  }

  protected async commit(s: TranscriptSegmentDto, value: string): Promise<void> {
    if (this.readOnly() || value === this.text(s)) return;
    try {
      const updated = await this.ipc.invoke('transcripts:update-segment', { id: s.id, editedText: value });
      this.replace(updated);
    } catch (e) {
      this.notify?.error(describeError(this.i18n, e));
    }
  }

  protected async revert(s: TranscriptSegmentDto): Promise<void> {
    if (this.readOnly()) return;
    try {
      const updated = await this.ipc.invoke('transcripts:reset-segment', { id: s.id });
      this.replace(updated);
    } catch (e) {
      this.notify?.error(describeError(this.i18n, e));
    }
  }

  private replace(updated: TranscriptSegmentDto): void {
    this.segments.set((this.segments() ?? []).map((s) => (s.id === updated.id ? updated : s)));
  }

  protected speakerLabel(sp: SpeakerDto): string {
    return speakerName(sp, (n) => this.i18n.t('speakers.defaultName', { n }));
  }

  /** The visible owner of a segment: a merged-away speaker resolves to the speaker it was merged into. */
  protected ownerId(s: TranscriptSegmentDto): string {
    let id = s.speakerId;
    const byId = new Map(this.speakers().map((sp) => [sp.id, sp]));
    for (let i = 0; id && i < 10 && byId.get(id)?.isMergedInto; i++) id = byId.get(id)!.isMergedInto;
    return id ?? '';
  }

  protected async reassign(s: TranscriptSegmentDto, speakerId: string): Promise<void> {
    if (this.readOnly() || !speakerId || speakerId === s.speakerId) return;
    try {
      await this.ipc.invoke('speakers:reassign-segment', { segmentId: s.id, speakerId });
      this.replace({ ...s, speakerId });
      this.speakersChanged.emit();
    } catch (e) {
      this.notify?.error(describeError(this.i18n, e));
    }
  }

  protected toggleSelected(id: string, on: boolean): void {
    const next = new Set(this.selection());
    if (on) next.add(id);
    else next.delete(id);
    this.selection.set(next);
  }

  protected async split(): Promise<void> {
    const speakerId = this.splitSpeaker();
    if (this.readOnly() || !speakerId) return;
    try {
      await this.ipc.invoke('speakers:split', { speakerId, segmentIds: [...this.selection()] });
      await this.load(this.recordingId());
      this.speakersChanged.emit();
    } catch (e) {
      this.notify?.error(describeError(this.i18n, e));
    }
  }
}
