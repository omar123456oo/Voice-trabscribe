import { TestBed } from '@angular/core/testing';
import { provideZonelessChangeDetection, signal } from '@angular/core';
import type { EngineStatusDto, JobDto } from '@ovi/shared-contracts';
import { EngineStatusService } from '../../core/engine-status.service';
import { IpcService } from '../../core/ipc.service';
import { ProcessingMonitorComponent } from './processing-monitor.component';

const PID = '3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11';
const job: JobDto = {
  id: '4f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a12',
  projectId: PID,
  recordingId: null,
  jobType: 'import_audio',
  label: 'briefing.mp3',
  status: 'running',
  progress: 0.1,
  stage: 'copying',
  errorMessage: null,
  createdAt: '2026-12-04T00:00:00Z',
  startedAt: '2026-12-04T00:00:00Z',
  finishedAt: null,
};

describe('ProcessingMonitorComponent', () => {
  it('processing monitor updates progress from jobs:updated', async () => {
    let push: (p: unknown) => void = () => undefined;
    const invoke = vi.fn(async (ch: string) => {
      if (ch === 'jobs:list') return [job];
      if (ch === 'projects:list') return [{ id: PID, name: 'تمرين', description: null, status: 'active', createdAt: job.createdAt, updatedAt: job.createdAt }];
      throw new Error(ch);
    });
    TestBed.configureTestingModule({
      imports: [ProcessingMonitorComponent],
      providers: [
        provideZonelessChangeDetection(),
        { provide: IpcService, useValue: { invoke, on: (ev: string, cb: (p: unknown) => void) => (ev === 'jobs:updated' && (push = cb), () => undefined) } },
        { provide: EngineStatusService, useValue: { status: signal<EngineStatusDto>({ state: 'ready' }) } },
      ],
    });
    const fixture = TestBed.createComponent(ProcessingMonitorComponent);
    const el = fixture.nativeElement as HTMLElement;
    const settle = async () => {
      for (let i = 0; i < 3; i++) {
        await fixture.whenStable();
        fixture.detectChanges();
      }
    };
    await settle();
    expect(el.querySelector('[data-testid="job-progress"]')!.textContent).toContain('10%');
    expect(el.textContent).toContain('briefing.mp3');
    expect(el.textContent).toContain('تمرين');

    push({ ...job, progress: 0.65, stage: 'analysing' });
    await settle();
    expect(el.querySelector('[data-testid="job-progress"]')!.textContent).toContain('65%');

    push({ ...job, status: 'failed', progress: 0.65, errorMessage: 'The file is damaged' });
    await settle();
    expect(el.querySelector('[data-testid="job-progress"]')).toBeNull();
    expect(el.querySelector('[data-testid="job-error"]')!.textContent).toContain('The file is damaged');

    push({ id: 'garbage' });
    await settle();
    expect(el.querySelectorAll('tbody tr')).toHaveLength(1);
  });
});
