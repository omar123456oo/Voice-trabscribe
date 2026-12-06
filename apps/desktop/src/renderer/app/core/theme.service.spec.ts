import { TestBed } from '@angular/core/testing';
import { provideZonelessChangeDetection } from '@angular/core';
import { IpcService } from './ipc.service';
import { ThemeService } from './theme.service';

function setup(saved: unknown, fail = false) {
  const invoke = vi.fn(async (ch: string) => {
    if (fail) throw new Error('engine starting');
    if (ch === 'settings:get') return { 'ui.theme': saved };
    return {};
  });
  TestBed.configureTestingModule({
    providers: [provideZonelessChangeDetection(), { provide: IpcService, useValue: { invoke, on: () => () => undefined } }],
  });
  return { svc: TestBed.inject(ThemeService), invoke };
}

describe('ThemeService', () => {
  it('applies the saved dark theme on init', async () => {
    const { svc } = setup('dark');
    await svc.init();
    expect(svc.theme()).toBe('dark');
    expect(svc.loaded()).toBe(true);
    expect(document.documentElement.dataset['theme']).toBe('dark');
  });

  it('resolves system to light when the OS preference is unavailable', async () => {
    const { svc } = setup('system');
    await svc.init();
    expect(document.documentElement.dataset['theme']).toBe('light');
  });

  it('stays unloaded when settings are unavailable so the shell can retry', async () => {
    const { svc } = setup('dark', true);
    await svc.init();
    expect(svc.loaded()).toBe(false);
    expect(svc.theme()).toBe('system');
  });
});
