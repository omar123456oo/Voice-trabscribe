import { TestBed } from '@angular/core/testing';
import { provideZonelessChangeDetection, signal } from '@angular/core';
import { MatDialog } from '@angular/material/dialog';
import { ActivatedRoute, provideRouter } from '@angular/router';
import type { EngineStatusDto, JobDto, ModelDto, RecordingDto } from '@ovi/shared-contracts';
import { of } from 'rxjs';
import { EngineStatusService } from '../../../core/engine-status.service';
import { IpcError, IpcService } from '../../../core/ipc.service';
import { ProjectDetailComponent } from './project-detail.component';

const PID = '3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11';
const RID = '4f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a12';
const MID = '5f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a13';
const JID = '6f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a14';

const PROJECT = { id: PID, name: 'Test project', description: null, status: 'active', createdAt: '2026-12-04T00:00:00Z', updatedAt: '2026-12-04T00:00:00Z' };

const RECORDING: RecordingDto = {
  id: RID,
  projectId: PID,
  source: 'import',
  fileName: 'a.wav',
  format: 'wav',
  codec: 'pcm',
  durationMs: 1000,
  sampleRate: 16000,
  channels: 1,
  sizeBytes: 100,
  status: 'imported',
  note: null,
  createdAt: '2026-12-04T00:00:00Z',
};

const MODEL: ModelDto = {
  id: MID,
  kind: 'asr',
  name: 'whisper-small',
  version: '1.0.0',
  sizeBytes: 100,
  licence: 'MIT',
  status: 'verified',
  installedAt: '2026-12-04T00:00:00Z',
};

function job(overrides: Partial<JobDto> = {}): JobDto {
  return {
    id: JID,
    projectId: PID,
    recordingId: RID,
    jobType: 'transcribe',
    label: null,
    status: 'running',
    progress: 0,
    stage: null,
    errorMessage: null,
    createdAt: '2026-12-04T00:00:00Z',
    startedAt: null,
    finishedAt: null,
    ...overrides,
  };
}

interface RenderOptions {
  jobs?: JobDto[];
  transcribeImpl?: (payload: Record<string, unknown>) => unknown;
  confirmResult?: boolean;
}

async function render(opts: RenderOptions = {}) {
  const transcribeCalls: Record<string, unknown>[] = [];
  const invoke = vi.fn(async (ch: string, p?: unknown) => {
    if (ch === 'projects:get') return PROJECT;
    if (ch === 'recordings:list') return [RECORDING];
    if (ch === 'jobs:list') return opts.jobs ?? [];
    if (ch === 'models:list') return [MODEL];
    if (ch === 'transcription:start') {
      transcribeCalls.push(p as Record<string, unknown>);
      if (opts.transcribeImpl) return opts.transcribeImpl(p as Record<string, unknown>);
      return job({ status: 'queued' });
    }
    throw new Error(ch);
  });
  const dialogResults: unknown[] = [];
  const open = vi.fn((_component: unknown, config?: { data?: unknown }) => {
    dialogResults.push(config?.data);
    const isConfirm = (config?.data as { message?: unknown })?.message !== undefined;
    return { afterClosed: () => of(isConfirm ? (opts.confirmResult ?? true) : { modelId: MID, language: 'ar', vocabularyPrompt: 'كلمة' }) };
  });

  const listeners: Record<string, (payload: unknown) => void> = {};
  const on = (event: string, cb: (payload: unknown) => void) => {
    listeners[event] = cb;
    return () => undefined;
  };

  TestBed.configureTestingModule({
    imports: [ProjectDetailComponent],
    providers: [
      provideZonelessChangeDetection(),
      provideRouter([]),
      { provide: ActivatedRoute, useValue: { paramMap: of(new Map([['id', PID]])) } },
      { provide: IpcService, useValue: { invoke, on } },
      { provide: EngineStatusService, useValue: { status: signal<EngineStatusDto>({ state: 'ready' }) } },
      { provide: MatDialog, useValue: { open } },
    ],
  });
  const fixture = TestBed.createComponent(ProjectDetailComponent);
  const settle = async () => {
    for (let i = 0; i < 4; i++) {
      await fixture.whenStable();
      fixture.detectChanges();
    }
  };
  await settle();
  return { el: fixture.nativeElement as HTMLElement, invoke, open, settle, transcribeCalls, dialogResults, listeners };
}

describe('ProjectDetailComponent transcription', () => {
  it('enables the transcribe button for a playable recording with no active job', async () => {
    const { el } = await render({ jobs: [] });
    const btn = el.querySelector('[data-testid="transcribe"]') as HTMLButtonElement;
    expect(btn).toBeTruthy();
    expect(btn.disabled).toBe(false);
  });

  it('disables the transcribe button while a transcribe job is active for the recording', async () => {
    const { el } = await render({ jobs: [job({ status: 'running' })] });
    const btn = el.querySelector('[data-testid="transcribe"]') as HTMLButtonElement;
    expect(btn.disabled).toBe(true);
  });

  it('re-enables the transcribe button once the active job finishes', async () => {
    const { el, settle, listeners } = await render({ jobs: [job({ status: 'running' })] });
    let btn = el.querySelector('[data-testid="transcribe"]') as HTMLButtonElement;
    expect(btn.disabled).toBe(true);
    // Simulate the live 'jobs:updated' event the engine sends when the job finishes.
    listeners['jobs:updated']?.(job({ status: 'completed' }));
    await settle();
    btn = el.querySelector('[data-testid="transcribe"]') as HTMLButtonElement;
    expect(btn.disabled).toBe(false);
  });

  it('submits the dialog choices to transcription:start', async () => {
    const { el, settle, transcribeCalls } = await render({ jobs: [] });
    (el.querySelector('[data-testid="transcribe"]') as HTMLButtonElement).click();
    await settle();
    expect(transcribeCalls).toEqual([{ recordingId: RID, modelId: MID, language: 'ar', vocabularyPrompt: 'كلمة' }]);
  });

  it('opens a replace confirmation on ALREADY_TRANSCRIBED showing the edited segment count, then retries with replace: true', async () => {
    let calls = 0;
    const { el, settle, transcribeCalls, dialogResults } = await render({
      jobs: [],
      transcribeImpl: (p) => {
        calls++;
        if (calls === 1) {
          if (p['replace']) throw new Error('unexpected: first call should not carry replace');
          throw new IpcError('ALREADY_TRANSCRIBED', 'Already transcribed', { editedSegments: 7 });
        }
        return job({ status: 'queued' });
      },
      confirmResult: true,
    });
    (el.querySelector('[data-testid="transcribe"]') as HTMLButtonElement).click();
    await settle();

    expect(transcribeCalls[0]).toEqual({ recordingId: RID, modelId: MID, language: 'ar', vocabularyPrompt: 'كلمة' });
    const confirmData = dialogResults.find((d) => (d as { message?: string })?.message !== undefined) as { message: string } | undefined;
    expect(confirmData?.message).toContain('7');
    expect(transcribeCalls[1]).toEqual({ recordingId: RID, modelId: MID, language: 'ar', vocabularyPrompt: 'كلمة', replace: true });
  });
});
