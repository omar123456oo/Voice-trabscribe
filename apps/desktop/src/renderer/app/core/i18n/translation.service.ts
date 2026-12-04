import { DOCUMENT } from '@angular/common';
import { Injectable, inject, signal } from '@angular/core';
import type { UiLanguage } from '@ovi/shared-contracts';
import { IpcService } from '../ipc.service';
import ar from './ar.json';
import en from './en.json';

type Dictionary = Record<string, string>;
const DICTIONARIES: Record<UiLanguage, Dictionary> = { en, ar };

/** Runtime-switchable Arabic/English UI text and document direction. */
@Injectable({ providedIn: 'root' })
export class TranslationService {
  private readonly ipc = inject(IpcService);
  private readonly doc = inject(DOCUMENT);
  private readonly current = signal<UiLanguage>('en');
  readonly lang = this.current.asReadonly();

  /** Load the saved language. Falls back to English when settings are unavailable. */
  async init(): Promise<void> {
    try {
      const settings = await this.ipc.invoke('settings:get', {});
      this.apply(settings['ui.language'] ?? 'en');
    } catch {
      this.apply('en');
    }
  }

  async setLang(lang: UiLanguage): Promise<void> {
    this.apply(lang);
    try {
      await this.ipc.invoke('settings:set', { key: 'ui.language', value: lang });
    } catch (e) {
      console.warn('[i18n] language preference not saved', e);
    }
  }

  t(key: string, params?: Record<string, string | number>): string {
    const text = DICTIONARIES[this.current()][key];
    if (text === undefined) {
      console.warn(`[i18n] missing key "${key}" for ${this.current()}`);
      return key;
    }
    if (!params) return text;
    return text.replace(/\{(\w+)\}/g, (m, name: string) => (name in params ? String(params[name]) : m));
  }

  keys(lang: UiLanguage): string[] {
    return Object.keys(DICTIONARIES[lang]).sort();
  }

  private apply(lang: UiLanguage): void {
    this.current.set(lang);
    const html = this.doc.documentElement;
    html.lang = lang;
    html.dir = lang === 'ar' ? 'rtl' : 'ltr';
  }
}
