import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  afterNextRender,
  effect,
  inject,
  input,
  output,
  viewChild,
} from '@angular/core';

/** Fraction (0..1) of the width at a client x coordinate. Time always flows left to right. */
export function fractionAt(clientX: number, rect: { left: number; width: number }): number {
  if (rect.width <= 0) return 0;
  return Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
}

/** Reduce peaks to one value per bar (max of each bucket). */
export function bucketPeaks(peaks: readonly number[], bars: number): number[] {
  if (bars <= 0 || peaks.length === 0) return [];
  const out = new Array<number>(bars).fill(0);
  for (let i = 0; i < peaks.length; i++) {
    const b = Math.min(bars - 1, Math.floor((i * bars) / peaks.length));
    if (peaks[i] > out[b]) out[b] = peaks[i];
  }
  return out;
}

/** Canvas waveform with a played/unplayed split. Click to seek. Left-to-right in both languages. */
@Component({
  selector: 'ovi-waveform',
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { dir: 'ltr' },
  template: `<canvas #canvas (click)="onClick($event)" data-testid="waveform" aria-hidden="true"></canvas>`,
  styles: `
    :host { display: block; height: 72px; }
    canvas { display: block; width: 100%; height: 100%; cursor: pointer; }
  `,
})
export class WaveformComponent {
  readonly peaks = input<readonly number[]>([]);
  /** Played fraction, 0..1. */
  readonly progress = input(0);
  readonly seek = output<number>();

  private readonly canvas = viewChild.required<ElementRef<HTMLCanvasElement>>('canvas');
  private readonly destroy = inject(DestroyRef);

  constructor() {
    effect(() => this.draw(this.peaks(), this.progress()));
    afterNextRender(() => {
      if (typeof ResizeObserver === 'undefined') return;
      const ro = new ResizeObserver(() => this.draw(this.peaks(), this.progress()));
      ro.observe(this.canvas().nativeElement);
      this.destroy.onDestroy(() => ro.disconnect());
    });
  }

  onClick(e: MouseEvent): void {
    this.seek.emit(fractionAt(e.clientX, this.canvas().nativeElement.getBoundingClientRect()));
  }

  private draw(peaks: readonly number[], progress: number): void {
    const el = this.canvas()?.nativeElement;
    const ctx = el?.getContext?.('2d');
    if (!el || !ctx) return;
    const dpr = window.devicePixelRatio || 1;
    const w = Math.max(1, Math.round(el.clientWidth * dpr));
    const h = Math.max(1, Math.round(el.clientHeight * dpr));
    if (el.width !== w || el.height !== h) {
      el.width = w;
      el.height = h;
    }
    const css = getComputedStyle(el);
    const played = css.getPropertyValue('--ovi-signal').trim() || '#e0a100';
    const rest = css.getPropertyValue('--ovi-line-strong').trim() || '#b9c2ca';
    ctx.clearRect(0, 0, w, h);
    const barW = 2 * dpr;
    const gap = 1 * dpr;
    const bars = Math.floor(w / (barW + gap));
    const values = bucketPeaks(peaks, bars);
    const split = progress * w;
    const mid = h / 2;
    for (let i = 0; i < values.length; i++) {
      const x = i * (barW + gap);
      const bh = Math.max(1 * dpr, values[i] * (h - 4 * dpr));
      ctx.fillStyle = x < split ? played : rest;
      ctx.fillRect(x, mid - bh / 2, barW, bh);
    }
    if (values.length === 0) {
      ctx.fillStyle = rest;
      ctx.fillRect(0, mid, w, 1 * dpr);
    }
  }
}
