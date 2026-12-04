import { TestBed } from '@angular/core/testing';
import { provideZonelessChangeDetection, signal } from '@angular/core';
import { provideRouter } from '@angular/router';
import type { EngineStatusDto } from '@ovi/shared-contracts';
import { EngineStatusService } from '../../../core/engine-status.service';
import { IpcService } from '../../../core/ipc.service';
import { ImportAudioComponent } from './import-audio.component';

const PID = '3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11';
const T1 = 'tok-aaaaaaaaaaaaaaaaaaaa';
const T2 = 'tok-bbbbbbbbbbbbbbbbbbbb';

describe('ImportAudioComponent', () => {
  it('import preview shows metadata and per-file errors', async () => {
    const invoke = vi.fn(async (ch: string, _p?: unknown) => {
      if (ch === 'projects:list') return [{ id: PID, name: 'Ops', description: null, status: 'active', createdAt: 'x', updatedAt: 'x' }];
      if (ch === 'audio:pick-files')
        return [
          { token: T1, fileName: 'briefing.wav', sizeBytes: 2048, ok: true, info: { format: 'wav', codec: 'pcm_s16le', durationMs: 65_000, sampleRate: 16000, channels: 1 } },
          { token: T2, fileName: 'broken.mp3', sizeBytes: 300, ok: false, error: { code: 'CORRUPT_FILE', message: 'engine text' } },
        ];
      if (ch === 'audio:import') return [];
      throw new Error(ch);
    });
    TestBed.configureTestingModule({
      imports: [ImportAudioComponent],
      providers: [
        provideZonelessChangeDetection(),
        provideRouter([]),
        { provide: IpcService, useValue: { invoke, on: () => () => undefined } },
        { provide: EngineStatusService, useValue: { status: signal<EngineStatusDto>({ state: 'ready' }) } },
      ],
    });
    const fixture = TestBed.createComponent(ImportAudioComponent);
    const el = fixture.nativeElement as HTMLElement;
    const settle = async () => {
      for (let i = 0; i < 3; i++) {
        await fixture.whenStable();
        fixture.detectChanges();
      }
    };
    await settle();
    (el.querySelector('[data-testid="pick-files"]') as HTMLButtonElement).click();
    await settle();

    const rows = el.querySelectorAll('[data-testid="candidates"] tbody tr');
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain('briefing.wav');
    expect(rows[0].textContent).toContain('00:01:05');
    expect(rows[0].textContent).toContain('16 kHz');
    expect(rows[0].textContent).toContain('Mono');
    expect(rows[1].querySelector('[data-testid="candidate-error"]')!.textContent).toContain('damaged');
    expect((rows[1].querySelector('input') as HTMLInputElement).disabled).toBe(true);

    const btn = el.querySelector('[data-testid="import-selected"]') as HTMLButtonElement;
    expect(btn.textContent).toContain('1');
    btn.click();
    await settle();
    expect(invoke).toHaveBeenCalledWith('audio:import', { projectId: PID, tokens: [T1] });
  });
});
