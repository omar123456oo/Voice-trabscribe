import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideZonelessChangeDetection, signal } from '@angular/core';
import { provideRouter } from '@angular/router';
import type { DashboardStatsDto, EngineStatusDto } from '@ovi/shared-contracts';
import { EngineStatusService } from '../../core/engine-status.service';
import { IpcService } from '../../core/ipc.service';
import { DashboardComponent } from './dashboard.component';

const emptyStats: DashboardStatsDto = {
  totalProjects: 0,
  totalRecordings: 0,
  processedRecordings: 0,
  jobs: { queued: 0, running: 0, failed: 0, completed: 0 },
  storage: { dataDirBytes: 4096, diskFreeBytes: 500e9, diskTotalBytes: 1000e9 },
  models: { installed: 0, verified: 0 },
  recentProjects: [],
};

async function render(state: EngineStatusDto, stats: DashboardStatsDto = emptyStats, ffmpeg: { available: boolean; version?: string } = { available: true, version: 'n8.1.4' }) {
  const status = signal<EngineStatusDto>(state);
  const restart = vi.fn().mockResolvedValue(undefined);
  const invoke = vi.fn().mockImplementation(async (ch: string) => {
    if (ch === 'dashboard:stats') return stats;
    if (ch === 'system:info') return { os: 'Linux', cpuModel: 'CPU', cpuThreads: 4, ramTotalBytes: 8e9, ramAvailableBytes: 4e9, gpus: [], pythonVersion: '3.12.3', ffmpeg };
    throw new Error(`unexpected ${ch}`);
  });
  TestBed.configureTestingModule({
    imports: [DashboardComponent],
    providers: [
      provideZonelessChangeDetection(),
      provideRouter([]),
      { provide: IpcService, useValue: { invoke, on: () => () => undefined } },
      { provide: EngineStatusService, useValue: { status, restart } },
    ],
  });
  const fixture: ComponentFixture<DashboardComponent> = TestBed.createComponent(DashboardComponent);
  await fixture.whenStable();
  fixture.detectChanges();
  await fixture.whenStable();
  fixture.detectChanges();
  return { fixture, el: fixture.nativeElement as HTMLElement, restart, invoke, status };
}

describe('DashboardComponent', () => {
  it('dashboard shows zeros and empty-state on empty stats', async () => {
    const { el } = await render({ state: 'ready' });
    expect(el.querySelector('[data-testid="metric-projects"]')?.textContent).toContain('0');
    expect(el.querySelector('[data-testid="metric-failed"]')?.textContent).toContain('0');
    expect(el.querySelector('[data-testid="recent-empty"]')).not.toBeNull();
    expect(el.querySelector('[data-testid="models-none"]')).not.toBeNull();
  });

  it('dashboard shows error-state with retry when engine state is error', async () => {
    const { el, restart, invoke } = await render({ state: 'error', message: 'AI engine could not be started: ENOENT' });
    const err = el.querySelector('[data-testid="engine-error"]');
    expect(err?.textContent).toContain('ENOENT');
    const retry = el.querySelector<HTMLButtonElement>('[data-testid="engine-retry"]');
    expect(retry).not.toBeNull();
    retry!.click();
    expect(restart).toHaveBeenCalled();
    expect(invoke).not.toHaveBeenCalledWith('dashboard:stats', {});
  });

  it('lists recent projects with exact Arabic names', async () => {
    const name = 'مشروع تجريبي – Test 1';
    const { el } = await render({ state: 'ready' }, {
      ...emptyStats,
      totalProjects: 1,
      recentProjects: [{ id: '3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11', name, description: null, status: 'active', createdAt: '2026-12-04T10:00:00Z', updatedAt: '2026-12-04T10:00:00Z' }],
    });
    expect(el.querySelector('[data-testid="recent-projects"]')?.textContent).toContain(name);
    expect(el.querySelector('[data-testid="metric-projects"]')?.textContent).toContain('1');
  });

  it('shows audio tools status from system info', async () => {
    const { el } = await render({ state: 'ready' });
    expect(el.querySelector('[data-testid="audio-tools"]')?.textContent).toContain('n8.1.4');
  });

  it('warns when FFmpeg is missing', async () => {
    const { el } = await render({ state: 'ready' }, emptyStats, { available: false });
    expect(el.querySelector('[data-testid="audio-tools-missing"]')).not.toBeNull();
  });
});
