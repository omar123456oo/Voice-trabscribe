import { DOCUMENT } from '@angular/common';
import { Injectable, inject, signal } from '@angular/core';
import type { UiTheme } from '@ovi/shared-contracts';
import { IpcService } from './ipc.service';

const DARK_QUERY = '(prefers-color-scheme: dark)';

/** Light/dark/system appearance: applies `data-theme` on <html> and persists the choice. */
@Injectable({ providedIn: 'root' })
export class ThemeService {
  private readonly ipc = inject(IpcService);
  private readonly doc = inject(DOCUMENT);
  private readonly current = signal<UiTheme>('system');
  readonly theme = this.current.asReadonly();
  private readonly settled = signal(false);
  readonly loaded = this.settled.asReadonly();
  private media: MediaQueryList | null = null;

  constructor() {
    const win = this.doc.defaultView;
    this.media = win?.matchMedia ? win.matchMedia(DARK_QUERY) : null;
    this.media?.addEventListener?.('change', () => this.apply(this.current()));
    this.apply('system');
  }

  /** Load the saved theme; keeps the current one when settings are unavailable. Never overrides a user choice. */
  async init(): Promise<void> {
    if (this.settled()) return;
    try {
      const settings = await this.ipc.invoke('settings:get', {});
      if (this.settled()) return;
      this.apply(settings['ui.theme'] ?? 'system');
      this.settled.set(true);
    } catch {
      /* engine not ready yet; retried by the app shell */
    }
  }

  /** Applies immediately; rejects if the preference could not be saved (the applied theme stays). */
  async setTheme(theme: UiTheme): Promise<void> {
    this.settled.set(true);
    this.apply(theme);
    await this.ipc.invoke('settings:set', { key: 'ui.theme', value: theme });
  }

  private apply(theme: UiTheme): void {
    this.current.set(theme);
    const dark = theme === 'dark' || (theme === 'system' && !!this.media?.matches);
    this.doc.documentElement.dataset['theme'] = dark ? 'dark' : 'light';
  }
}
