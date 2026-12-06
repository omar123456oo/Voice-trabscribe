import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import type { UiLanguage, UiTheme } from '@ovi/shared-contracts';
import { describeError } from '../../core/errors';
import { TranslationService } from '../../core/i18n/translation.service';
import { ThemeService } from '../../core/theme.service';
import { StateMessageComponent } from '../../shared/state-message.component';

/** User preferences: interface language and appearance. Both apply immediately and persist in the engine's settings. */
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
  protected readonly error = signal('');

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
