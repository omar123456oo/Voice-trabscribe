import { TestBed } from '@angular/core/testing';
import { provideZonelessChangeDetection } from '@angular/core';
import { IpcService } from '../../core/ipc.service';
import { SettingsComponent } from './settings.component';

async function render(opts: { failSet?: boolean } = {}) {
  const invoke = vi.fn(async (ch: string, p?: unknown) => {
    if (ch === 'settings:get') return { 'ui.language': 'en', 'ui.theme': 'light' };
    if (ch === 'settings:set') {
      if (opts.failSet) throw new Error('disk full');
      return { [(p as { key: string }).key]: (p as { value: string }).value };
    }
    throw new Error(ch);
  });
  TestBed.configureTestingModule({
    imports: [SettingsComponent],
    providers: [provideZonelessChangeDetection(), { provide: IpcService, useValue: { invoke, on: () => () => undefined } }],
  });
  const fixture = TestBed.createComponent(SettingsComponent);
  const settle = async () => {
    for (let i = 0; i < 3; i++) {
      await fixture.whenStable();
      fixture.detectChanges();
    }
  };
  await settle();
  const click = async (id: string) => {
    (fixture.nativeElement.querySelector(`[data-testid="${id}"]`) as HTMLButtonElement).click();
    await settle();
  };
  return { el: fixture.nativeElement as HTMLElement, invoke, click };
}

describe('SettingsComponent', () => {
  afterEach(() => {
    document.documentElement.lang = 'en';
    document.documentElement.dir = 'ltr';
  });

  it('switches the interface to Arabic and saves it', async () => {
    const { el, invoke, click } = await render();
    await click('lang-ar');
    expect(invoke).toHaveBeenCalledWith('settings:set', { key: 'ui.language', value: 'ar' });
    expect(document.documentElement.dir).toBe('rtl');
    expect(el.querySelector('[data-testid="lang-ar"]')?.getAttribute('aria-pressed')).toBe('true');
  });

  it('applies the dark theme immediately and saves it', async () => {
    const { el, invoke, click } = await render();
    await click('theme-dark');
    expect(invoke).toHaveBeenCalledWith('settings:set', { key: 'ui.theme', value: 'dark' });
    expect(document.documentElement.dataset['theme']).toBe('dark');
    expect(el.querySelector('[data-testid="theme-dark"]')?.getAttribute('aria-pressed')).toBe('true');
    await click('theme-light');
    expect(document.documentElement.dataset['theme']).toBe('light');
  });

  it('shows an error when the theme cannot be saved but keeps it applied', async () => {
    const { el, click } = await render({ failSet: true });
    await click('theme-dark');
    expect(el.querySelector('[data-testid="settings-error"]')).toBeTruthy();
    expect(document.documentElement.dataset['theme']).toBe('dark');
  });
});
