import { TestBed } from '@angular/core/testing';
import { provideZonelessChangeDetection } from '@angular/core';
import { IpcService } from '../ipc.service';
import { TranslationService } from './translation.service';

describe('TranslationService', () => {
  let svc: TranslationService;
  const invoke = vi.fn().mockResolvedValue({});

  beforeEach(() => {
    invoke.mockClear();
    TestBed.configureTestingModule({
      providers: [provideZonelessChangeDetection(), { provide: IpcService, useValue: { invoke } }],
    });
    svc = TestBed.inject(TranslationService);
  });

  afterEach(() => {
    document.documentElement.removeAttribute('dir');
    document.documentElement.removeAttribute('lang');
  });

  it('translation switch sets html dir=rtl for ar', async () => {
    await svc.setLang('ar');
    expect(document.documentElement.dir).toBe('rtl');
    expect(document.documentElement.lang).toBe('ar');
    expect(svc.lang()).toBe('ar');
    expect(invoke).toHaveBeenCalledWith('settings:set', { key: 'ui.language', value: 'ar' });
    await svc.setLang('en');
    expect(document.documentElement.dir).toBe('ltr');
  });

  it('translates with parameters in both languages', async () => {
    expect(svc.t('dashboard.title')).toBe('Dashboard');
    await svc.setLang('ar');
    expect(svc.t('dashboard.title')).toBe('لوحة المعلومات');
    expect(svc.t('common.plannedFor', { phase: 3 })).toContain('3');
  });

  it('missing translation key returns key and logs warning', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    expect(svc.t('no.such.key')).toBe('no.such.key');
    expect(warn).toHaveBeenCalled();
    warn.mockRestore();
  });

  it('en and ar dictionaries have the same keys', () => {
    expect(svc.keys('ar')).toEqual(svc.keys('en'));
  });

  it('loads saved language on a later init when the first init failed', async () => {
    invoke.mockRejectedValueOnce(new Error('ENGINE_UNAVAILABLE'));
    await svc.init();
    expect(svc.lang()).toBe('en');
    expect(svc.loaded()).toBe(false);
    invoke.mockResolvedValueOnce({ 'ui.language': 'ar' });
    await svc.init();
    expect(svc.lang()).toBe('ar');
    expect(svc.loaded()).toBe(true);
  });

  it('does not override a language the user chose before settings loaded', async () => {
    invoke.mockRejectedValueOnce(new Error('ENGINE_UNAVAILABLE'));
    await svc.init();
    await svc.setLang('ar');
    invoke.mockResolvedValueOnce({ 'ui.language': 'en' });
    await svc.init();
    expect(svc.lang()).toBe('ar');
  });
});
