import { TestBed } from '@angular/core/testing';
import { provideZonelessChangeDetection } from '@angular/core';
import type { RecordingDto } from '@ovi/shared-contracts';
import { formatTime } from '../../../core/format';
import { IpcService } from '../../../core/ipc.service';
import { bucketPeaks, fractionAt } from '../../../shared/waveform.component';
import { AudioPlayerComponent } from './audio-player.component';

const rec: RecordingDto = {
  id: '3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11',
  projectId: '4f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a12',
  source: 'import',
  fileName: 'a.wav',
  format: 'wav',
  codec: 'pcm_s16le',
  durationMs: 60_000,
  sampleRate: 16000,
  channels: 1,
  sizeBytes: 1000,
  status: 'imported',
  note: null,
  createdAt: '2026-12-04T00:00:00Z',
};

// jsdom has no canvas; the waveform skips drawing when there is no 2D context.
HTMLCanvasElement.prototype.getContext = (() => null) as never;

async function render() {
  TestBed.configureTestingModule({
    imports: [AudioPlayerComponent],
    providers: [
      provideZonelessChangeDetection(),
      { provide: IpcService, useValue: { invoke: vi.fn(async () => ({ recordingId: rec.id, samplesPerSecond: 50, peaks: [0.1, 0.5] })), on: () => () => undefined } },
    ],
  });
  const fixture = TestBed.createComponent(AudioPlayerComponent);
  fixture.componentRef.setInput('recording', rec);
  await fixture.whenStable();
  fixture.detectChanges();
  const el = fixture.nativeElement as HTMLElement;
  return { fixture, el, cmp: fixture.componentInstance, audio: el.querySelector('audio') as HTMLAudioElement };
}

describe('AudioPlayerComponent', () => {
  it('formats time as HH:MM:SS', () => {
    expect(formatTime(0)).toBe('00:00:00');
    expect(formatTime(65_400)).toBe('00:01:05');
    expect(formatTime(3_725_000)).toBe('01:02:05');
    expect(formatTime(Number.NaN)).toBe('00:00:00');
  });

  it('uses the ovi-media source for the recording', async () => {
    const { audio, el } = await render();
    expect(audio.getAttribute('src')).toBe(`ovi-media://recording/${rec.id}/original`);
    expect(el.querySelector('[data-testid="player-time"]')!.textContent).toContain('00:00:00 / 00:01:00');
  });

  it('speed menu sets playbackRate', async () => {
    const { el, audio } = await render();
    const select = el.querySelector('[data-testid="speed"]') as HTMLSelectElement;
    expect(Array.from(select.options).map((o) => o.value)).toEqual(['0.5', '0.75', '1', '1.25', '1.5', '2']);
    select.value = '1.5';
    select.dispatchEvent(new Event('change'));
    expect(audio.playbackRate).toBe(1.5);
  });

  it('waveform click seeks proportionally', async () => {
    expect(fractionAt(150, { left: 100, width: 200 })).toBe(0.25);
    expect(fractionAt(50, { left: 100, width: 200 })).toBe(0);
    expect(fractionAt(500, { left: 100, width: 200 })).toBe(1);
    const { cmp, audio } = await render();
    cmp.seekFraction(0.25);
    expect(audio.currentTime).toBe(15);
  });

  it('arrow keys seek ±5 s', async () => {
    const { el, audio } = await render();
    el.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }));
    el.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }));
    expect(audio.currentTime).toBe(10);
    el.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft' }));
    expect(audio.currentTime).toBe(5);
    el.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft' }));
    el.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft' }));
    expect(audio.currentTime).toBe(0);
  });

  it('bucketPeaks keeps the maximum of each bucket', () => {
    expect(bucketPeaks([0.1, 0.9, 0.2, 0.3], 2)).toEqual([0.9, 0.3]);
    expect(bucketPeaks([], 4)).toEqual([]);
  });
});
