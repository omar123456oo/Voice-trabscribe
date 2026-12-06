import { TestBed } from '@angular/core/testing';
import { provideZonelessChangeDetection, signal } from '@angular/core';
import type { EngineStatusDto, ProjectDto, RecordingDto } from '@ovi/shared-contracts';
import { EngineStatusService } from '../../core/engine-status.service';
import { IpcService } from '../../core/ipc.service';
import { ReportsComponent } from './reports.component';

const P: ProjectDto = {
  id: '3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11',
  name: 'Tower',
  description: null,
  status: 'active',
  createdAt: '2026-12-04T00:00:00Z',
  updatedAt: '2026-12-04T00:00:00Z',
};
const R: RecordingDto = {
  id: '9a1d2c3b-4e5f-4a6b-8c7d-0e1f2a3b4c5d',
  projectId: P.id,
  source: 'import',
  fileName: 'meeting.mp4',
  format: 'mov,mp4',
  codec: 'aac',
  durationMs: 65_000,
  sampleRate: 48000,
  channels: 2,
  sizeBytes: 1000,
  status: 'processed',
  note: null,
  createdAt: '2026-12-04T00:00:00Z',
};

async function render(opts: { projects?: ProjectDto[]; recordings?: RecordingDto[]; exportResult?: unknown; exportError?: Error } = {}) {
  const invoke = vi.fn(async (ch: string, _p?: unknown) => {
    if (ch === 'projects:list') return opts.projects ?? [P];
    if (ch === 'recordings:list') return opts.recordings ?? [R];
    if (ch === 'reports:export') {
      if (opts.exportError) throw opts.exportError;
      return opts.exportResult === undefined ? { sizeBytes: 2048 } : opts.exportResult;
    }
    throw new Error(ch);
  });
  TestBed.configureTestingModule({
    imports: [ReportsComponent],
    providers: [
      provideZonelessChangeDetection(),
      { provide: IpcService, useValue: { invoke, on: () => () => undefined } },
      { provide: EngineStatusService, useValue: { status: signal<EngineStatusDto>({ state: 'ready' }) } },
    ],
  });
  const fixture = TestBed.createComponent(ReportsComponent);
  const settle = async () => {
    for (let i = 0; i < 4; i++) {
      await fixture.whenStable();
      fixture.detectChanges();
    }
  };
  await settle();
  return { el: fixture.nativeElement as HTMLElement, invoke, settle };
}

describe('ReportsComponent', () => {
  it('lists recordings of the first project', async () => {
    const { el, invoke } = await render();
    expect(invoke).toHaveBeenCalledWith('recordings:list', { projectId: P.id });
    expect(el.querySelector('[data-testid="reports-table"]')?.textContent).toContain('meeting.mp4');
  });

  it('exports with a default name built from project and file name, and shows the saved size', async () => {
    const { el, invoke, settle } = await render();
    (el.querySelector(`[data-testid="export-${R.id}"]`) as HTMLButtonElement).click();
    await settle();
    expect(invoke).toHaveBeenCalledWith('reports:export', expect.objectContaining({ recordingId: R.id, defaultName: 'Tower - meeting', reportType: 'A' }));
    expect(el.querySelector('[data-testid="reports-saved"]')?.textContent).toContain('2');
    expect(el.querySelector('[data-testid="reports-error"]')).toBeFalsy();
  });

  it('treats a cancelled save dialog as no-op: no message, no error', async () => {
    const { el, settle } = await render({ exportResult: null });
    (el.querySelector(`[data-testid="export-${R.id}"]`) as HTMLButtonElement).click();
    await settle();
    expect(el.querySelector('[data-testid="reports-saved"]')).toBeFalsy();
    expect(el.querySelector('[data-testid="reports-error"]')).toBeFalsy();
  });

  it('shows an error when the export fails', async () => {
    const { el, settle } = await render({ exportError: new Error('boom') });
    (el.querySelector(`[data-testid="export-${R.id}"]`) as HTMLButtonElement).click();
    await settle();
    expect(el.querySelector('[data-testid="reports-error"]')).toBeTruthy();
  });

  it('hides recordings still being recorded and shows empty states', async () => {
    const live = { ...R, status: 'recording' as const };
    const { el } = await render({ recordings: [live] });
    expect(el.querySelector('[data-testid="reports-no-recordings"]')).toBeTruthy();
    TestBed.resetTestingModule();
    const none = await render({ projects: [] });
    expect(none.el.querySelector('[data-testid="reports-no-projects"]')).toBeTruthy();
  });
});
