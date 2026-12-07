import { ChangeDetectionStrategy, Component, effect, inject, signal, untracked } from '@angular/core';
import type { UiLanguage, UiTheme } from '@ovi/shared-contracts';
import { EngineStatusService } from '../../core/engine-status.service';
import { describeError } from '../../core/errors';
import { TranslationService } from '../../core/i18n/translation.service';
import { IpcService } from '../../core/ipc.service';
import { ThemeService } from '../../core/theme.service';
import { StateMessageComponent } from '../../shared/state-message.component';

/**
 * User preferences: interface language and appearance (apply immediately and persist in the engine's settings),
 * and the user's own logo printed on PDF reports next to the application logo.
 */
@Component({
  selector: 'ovi-settings',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [StateMessageComponent],
  templateUrl: './settings.component.html',
  styleUrl: './settings.component.scss',
})
export class SettingsComponent {
  protected readonly i18n = inject(TranslationService);
  protected readonly themes = inject(ThemeService);
  protected readonly engine = inject(EngineStatusService);
  private readonly ipc = inject(IpcService);
  protected readonly error = signal('');
  /** Preview (data URL) of the user's report logo; null when none; undefined while loading. */
  protected readonly reportLogo = signal<string | null | undefined>(undefined);
  protected readonly logoBusy = signal(false);

  constructor() {
    effect(() => {
      if (this.engine.status().state !== 'ready') return;
      untracked(() => void this.loadBranding());
    });
  }

  private async loadBranding(): Promise<void> {
    try {
      this.reportLogo.set((await this.ipc.invoke('branding:get', {})).reportLogo);
    } catch (e) {
      this.error.set(describeError(this.i18n, e));
    }
  }

  protected async chooseLogo(): Promise<void> {
    await this.logoAction(async () => {
      const r = await this.ipc.invoke('branding:pick-report-logo', {});
      if (r) this.reportLogo.set(r.reportLogo);
    });
  }

  protected async removeLogo(): Promise<void> {
    await this.logoAction(async () => {
      this.reportLogo.set((await this.ipc.invoke('branding:remove-report-logo', {})).reportLogo);
    });
  }

  private async logoAction(fn: () => Promise<void>): Promise<void> {
    this.error.set('');
    this.logoBusy.set(true);
    try {
      await fn();
    } catch (e) {
      this.error.set(describeError(this.i18n, e));
    } finally {
      this.logoBusy.set(false);
    }
  }

  /** Native names: each language is labelled in its own script regardless of the current UI language. */
  protected readonly languages: { value: UiLanguage; label: string }[] = [
    { value: 'en', label: 'English' },
    { value: 'ar', label: 'العربية' },
  ];
  protected readonly themeOptions: UiTheme[] = ['light', 'dark', 'system'];

  protected setLang(lang: UiLanguage): void {
    // setLang applies immediately and only logs a failed save (shared with the header toggle).
    void this.i18n.setLang(lang);
  }

  protected async setTheme(theme: UiTheme): Promise<void> {
    this.error.set('');
    try {
      await this.themes.setTheme(theme);
    } catch (e) {
      this.error.set(this.i18n.t('settings.saveError', { reason: describeError(this.i18n, e) }));
    }
  }
}
