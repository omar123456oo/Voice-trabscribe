import { ChangeDetectionStrategy, Component, ElementRef, computed, effect, inject, input, signal, untracked, viewChild } from '@angular/core';
import type { RecordingDto } from '@ovi/shared-contracts';
import { formatTime } from '../../../core/format';
import { TranslationService } from '../../../core/i18n/translation.service';
import { IpcService } from '../../../core/ipc.service';
import { WaveformComponent } from '../../../shared/waveform.component';

export const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 2] as const;
export const SEEK_STEP_S = 5;

/** Plays a recording's original (or enhanced) file through the ovi-media protocol, with its waveform. */
@Component({
  selector: 'ovi-audio-player',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [WaveformComponent],
  host: { tabindex: '0', '(keydown)': 'onKey($event)', '[attr.aria-label]': 'i18n.t("player.label")' },
  templateUrl: './audio-player.component.html',
  styleUrl: './audio-player.component.scss',
})
export class AudioPlayerComponent {
  protected readonly i18n = inject(TranslationService);
  private readonly ipc = inject(IpcService);

  readonly recording = input.required<RecordingDto>();
  /** Which file to play. Switching keeps the playback position (A/B comparison). */
  readonly variant = input<'original' | 'enhanced'>('original');
  /** Position (and play state) to restore once the newly selected variant has loaded. */
  private pending: { s: number; play: boolean } | null = null;
  private lastSrcRecording = '';

  protected readonly audio = viewChild.required<ElementRef<HTMLAudioElement>>('audio');
  protected readonly peaks = signal<number[]>([]);
  protected readonly playing = signal(false);
  protected readonly currentS = signal(0);
  protected readonly durationS = signal(0);
  protected readonly speed = signal(1);
  protected readonly loadError = signal(false);
  protected readonly speeds = SPEEDS;

  protected readonly src = computed(() => `ovi-media://recording/${this.recording().id}/${this.variant()}`);
  protected readonly totalS = computed(() => this.durationS() || (this.recording().durationMs ?? 0) / 1000);
  protected readonly progress = computed(() => (this.totalS() > 0 ? Math.min(1, this.currentS() / this.totalS()) : 0));
  protected readonly current = computed(() => formatTime(this.currentS() * 1000));
  protected readonly total = computed(() => formatTime(this.totalS() * 1000));
  /** Current playback position in milliseconds, for syncing with the transcript. */
  readonly currentTimeMs = computed(() => this.currentS() * 1000);

  constructor() {
    effect(() => {
      const id = this.recording().id;
      this.variant();
      untracked(() => {
        if (id === this.lastSrcRecording) {
          const a = this.audio().nativeElement;
          this.pending = { s: this.currentS(), play: !a.paused };
        } else {
          this.pending = null;
        }
        this.lastSrcRecording = id;
      });
    });
    effect(() => {
      const id = this.recording().id;
      this.peaks.set([]);
      this.currentS.set(0);
      this.playing.set(false);
      this.loadError.set(false);
      this.ipc
        .invoke('recordings:peaks', { id })
        .then((p) => this.recording().id === id && this.peaks.set(p.peaks))
        .catch(() => undefined); // no waveform; playback still works
    });
  }

  togglePlay(): void {
    const a = this.audio().nativeElement;
    if (a.paused) void a.play().catch(() => this.loadError.set(true));
    else a.pause();
  }

  seekTo(seconds: number): void {
    const a = this.audio().nativeElement;
    const t = Math.min(Math.max(0, seconds), this.totalS() || 0);
    a.currentTime = t;
    this.currentS.set(t);
  }

  seekFraction(f: number): void {
    this.seekTo(f * this.totalS());
  }

  setSpeed(v: number): void {
    this.speed.set(v);
    this.audio().nativeElement.playbackRate = v;
  }

  onKey(e: KeyboardEvent): void {
    const target = e.target as HTMLElement | null;
    if (target && ['SELECT', 'INPUT'].includes(target.tagName) && e.key !== ' ') return;
    if (e.key === ' ' || e.code === 'Space') {
      if (target?.tagName === 'BUTTON') return; // the button handles its own activation
      e.preventDefault();
      this.togglePlay();
    } else if (e.key === 'ArrowLeft') {
      e.preventDefault();
      this.seekTo(this.currentS() - SEEK_STEP_S);
    } else if (e.key === 'ArrowRight') {
      e.preventDefault();
      this.seekTo(this.currentS() + SEEK_STEP_S);
    }
  }

  protected onMeta(): void {
    const d = this.audio().nativeElement.duration;
    if (Number.isFinite(d)) this.durationS.set(d);
    this.audio().nativeElement.playbackRate = this.speed();
    const p = this.pending;
    this.pending = null;
    if (p) {
      this.seekTo(p.s);
      if (p.play) void this.audio().nativeElement.play().catch(() => this.loadError.set(true));
    }
  }

  protected onTime(): void {
    this.currentS.set(this.audio().nativeElement.currentTime);
  }
}
