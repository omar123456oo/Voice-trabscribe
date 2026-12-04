import { TestBed } from '@angular/core/testing';
import { provideZonelessChangeDetection, signal } from '@angular/core';
import { MatDialog } from '@angular/material/dialog';
import { provideRouter } from '@angular/router';
import type { EngineStatusDto } from '@ovi/shared-contracts';
import { of } from 'rxjs';
import { EngineStatusService } from '../../../core/engine-status.service';
import { IpcService } from '../../../core/ipc.service';
import { ProjectListComponent } from './project-list.component';

const P = { id: '3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11', name: 'تمرين الشمال', description: null, status: 'active', createdAt: '2026-12-04T00:00:00Z', updatedAt: '2026-12-04T00:00:00Z' };

async function render(confirm = false) {
  const invoke = vi.fn(async (ch: string, _p?: unknown) => {
    if (ch === 'projects:list') return [P];
    if (ch === 'projects:delete') return { ok: true };
    throw new Error(ch);
  });
  const open = vi.fn(() => ({ afterClosed: () => of(confirm) }));
  TestBed.configureTestingModule({
    imports: [ProjectListComponent],
    providers: [
      provideZonelessChangeDetection(),
      provideRouter([]),
      { provide: IpcService, useValue: { invoke, on: () => () => undefined } },
      { provide: EngineStatusService, useValue: { status: signal<EngineStatusDto>({ state: 'ready' }) } },
      { provide: MatDialog, useValue: { open } },
    ],
  });
  const fixture = TestBed.createComponent(ProjectListComponent);
  const settle = async () => {
    for (let i = 0; i < 3; i++) {
      await fixture.whenStable();
      fixture.detectChanges();
    }
  };
  await settle();
  return { el: fixture.nativeElement as HTMLElement, invoke, open, settle };
}

describe('ProjectListComponent', () => {
  it('project list filters by search text', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    try {
      const { el, invoke } = await render();
      const input = el.querySelector('[data-testid="project-search"]') as HTMLInputElement;
      input.value = 'الشمال';
      input.dispatchEvent(new Event('input'));
      input.value = ' الشمال ';
      input.dispatchEvent(new Event('input'));
      vi.advanceTimersByTime(250);
      const searches = invoke.mock.calls.filter((c) => c[0] === 'projects:list' && (c[1] as { query?: string }).query);
      expect(searches).toEqual([['projects:list', { limit: 500, status: 'active', query: 'الشمال' }]]);
    } finally {
      vi.useRealTimers();
    }
  });

  it('status filter reloads with the chosen status', async () => {
    const { el, invoke, settle } = await render();
    (el.querySelector('[data-testid="status-archived"]') as HTMLButtonElement).click();
    await settle();
    expect(invoke).toHaveBeenCalledWith('projects:list', { limit: 500, status: 'archived' });
  });

  it('delete asks for confirmation with project name', async () => {
    const { el, invoke, open, settle } = await render(false);
    (el.querySelector('[data-testid="delete"]') as HTMLButtonElement).click();
    await settle();
    expect(open).toHaveBeenCalledTimes(1);
    const data = (open.mock.calls[0] as unknown[])[1] as { data: { message: string; danger: boolean } };
    expect(data.data.message).toContain('تمرين الشمال');
    expect(data.data.danger).toBe(true);
    expect(invoke.mock.calls.some((c) => c[0] === 'projects:delete')).toBe(false);
  });

  it('deletes after confirmation', async () => {
    const { el, invoke, settle } = await render(true);
    (el.querySelector('[data-testid="delete"]') as HTMLButtonElement).click();
    await settle();
    await vi.waitFor(() => expect(invoke).toHaveBeenCalledWith('projects:delete', { id: P.id }));
  });
});
