import { ChangeDetectionStrategy, Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import type { TranscriptSegmentDto } from '@ovi/shared-contracts';
import { formatTime } from '../../core/format';
import { TranslationService } from '../../core/i18n/translation.service';
import { describeError } from '../../core/errors';
import { IpcService } from '../../core/ipc.service';
import { NotificationService } from '../../core/notification.service';

/** Editable transcript, synced to the audio player's current position. */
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
  readonly seekTo = output<number>();

  protected readonly segments = signal<TranscriptSegmentDto[] | null>(null);
  protected readonly error = signal('');

  protected readonly sorted = computed(() => [...(this.segments() ?? [])].sort((a, b) => a.seq - b.seq));
  protected readonly activeId = computed(() => {
    const t = this.currentTimeMs();
    return this.sorted().find((s) => t >= s.startMs && t < s.endMs)?.id ?? null;
  });

  constructor() {
    effect(() => {
      const id = this.recordingId();
      untracked(() => void this.load(id));
    });
  }

  private async load(recordingId: string): Promise<void> {
    this.error.set('');
    try {
      const list = await this.ipc.invoke('transcripts:list', { recordingId });
      if (this.recordingId() === recordingId) this.segments.set(list);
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
    if (value === this.text(s)) return;
    try {
      const updated = await this.ipc.invoke('transcripts:update-segment', { id: s.id, editedText: value });
      this.replace(updated);
    } catch (e) {
      this.notify?.error(describeError(this.i18n, e));
    }
  }

  protected async revert(s: TranscriptSegmentDto): Promise<void> {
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
}
