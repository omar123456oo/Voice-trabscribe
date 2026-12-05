import { TestBed } from '@angular/core/testing';
import { provideZonelessChangeDetection, signal } from '@angular/core';
import { MatDialog } from '@angular/material/dialog';
import type { EngineStatusDto, ModelDto } from '@ovi/shared-contracts';
import { of } from 'rxjs';
import { EngineStatusService } from '../../core/engine-status.service';
import { IpcService } from '../../core/ipc.service';
import { ModelManagerComponent } from './model-manager.component';

const M: ModelDto = {
  id: '3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11',
  kind: 'asr',
  name: 'whisper-small',
  version: '1.0.0',
  sizeBytes: 150_000_000,
  licence: 'MIT',
  status: 'installed',
  installedAt: '2026-12-04T00:00:00Z',
};
// modelKey is the bare catalog key (engine's models.recommended), not the installed "whisper-<key>" name.
const RECOMMENDED = { modelKey: 'small', reason: 'Best balance of speed and accuracy for Arabic.' };

async function render(opts: { models?: ModelDto[]; recommended?: typeof RECOMMENDED; confirm?: boolean; token?: string | null } = {}) {
  const models = opts.models ?? [];
  const recommended = opts.recommended ?? RECOMMENDED;
  const token = opts.token === undefined ? 'a-very-long-pick-token' : opts.token;
  const invoke = vi.fn(async (ch: string, _p?: unknown) => {
    if (ch === 'models:list') return models;
    if (ch === 'models:recommended') return recommended;
    if (ch === 'models:pick-package') return token === null ? null : { token };
    if (ch === 'models:install') return M;
    if (ch === 'models:remove') return { ok: true };
    throw new Error(ch);
  });
  const open = vi.fn(() => ({ afterClosed: () => of(opts.confirm ?? false) }));
  TestBed.configureTestingModule({
    imports: [ModelManagerComponent],
    providers: [
      provideZonelessChangeDetection(),
      { provide: IpcService, useValue: { invoke, on: () => () => undefined } },
      { provide: EngineStatusService, useValue: { status: signal<EngineStatusDto>({ state: 'ready' }) } },
      { provide: MatDialog, useValue: { open } },
    ],
  });
  const fixture = TestBed.createComponent(ModelManagerComponent);
  const settle = async () => {
    for (let i = 0; i < 3; i++) {
      await fixture.whenStable();
      fixture.detectChanges();
    }
  };
  await settle();
  return { el: fixture.nativeElement as HTMLElement, invoke, open, settle };
}

describe('ModelManagerComponent', () => {
  it('shows the empty state when no models are installed', async () => {
    const { el } = await render({ models: [] });
    expect(el.querySelector('[data-testid="models-empty"]')).toBeTruthy();
    expect(el.querySelector('[data-testid="model-table"]')).toBeFalsy();
  });

  it('shows the recommendation banner when the recommended model is not installed', async () => {
    const { el } = await render({ models: [] });
    const banner = el.querySelector('[data-testid="recommended-banner"]');
    expect(banner).toBeTruthy();
    expect(banner?.textContent).toContain(RECOMMENDED.modelKey);
  });

  it('hides the recommendation banner once the recommended model is installed', async () => {
    const { el } = await render({ models: [M], recommended: RECOMMENDED });
    expect(el.querySelector('[data-testid="recommended-banner"]')).toBeFalsy();
  });

  it('install picks a package then installs it with the returned token', async () => {
    const { el, invoke, settle } = await render({ models: [], token: 'a-very-long-pick-token' });
    (el.querySelector('[data-testid="install-model"]') as HTMLButtonElement).click();
    await settle();
    await vi.waitFor(() => expect(invoke).toHaveBeenCalledWith('models:pick-package', {}));
    await vi.waitFor(() => expect(invoke).toHaveBeenCalledWith('models:install', { token: 'a-very-long-pick-token' }));
  });

  it('install does nothing when the package picker is cancelled', async () => {
    const { el, invoke, settle } = await render({ models: [], token: null });
    (el.querySelector('[data-testid="install-model"]') as HTMLButtonElement).click();
    await settle();
    expect(invoke.mock.calls.some((c) => c[0] === 'models:install')).toBe(false);
  });

  it('remove asks for confirmation before calling models:remove', async () => {
    const { el, invoke, open, settle } = await render({ models: [M], confirm: false });
    (el.querySelector('[data-testid="remove-model"]') as HTMLButtonElement).click();
    await settle();
    expect(open).toHaveBeenCalledTimes(1);
    expect(invoke.mock.calls.some((c) => c[0] === 'models:remove')).toBe(false);
  });

  it('removes the model after confirmation', async () => {
    const { el, invoke, settle } = await render({ models: [M], confirm: true });
    (el.querySelector('[data-testid="remove-model"]') as HTMLButtonElement).click();
    await settle();
    await vi.waitFor(() => expect(invoke).toHaveBeenCalledWith('models:remove', { id: M.id }));
  });
});
