import { ChangeDetectionStrategy, Component, computed, effect, inject, signal } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { EngineStatusService } from './core/engine-status.service';
import { TranslationService } from './core/i18n/translation.service';
import { ThemeService } from './core/theme.service';
import { NAV_ITEMS } from './app.routes';

@Component({
  selector: 'ovi-root',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterOutlet, RouterLink, RouterLinkActive],
  templateUrl: './app.component.html',
  styleUrl: './app.component.scss',
})
export class AppComponent {
  protected readonly i18n = inject(TranslationService);
  protected readonly engine = inject(EngineStatusService);
  private readonly theme = inject(ThemeService);
  protected readonly nav = NAV_ITEMS;
  protected readonly collapsed = signal(false);
  protected readonly engineLabel = computed(() => this.i18n.t(`engine.${this.engine.status().state}`));

  constructor() {
    // Settings live in the engine: load the saved language and theme once the engine is ready.
    effect(() => {
      if (this.engine.status().state !== 'ready') return;
      if (!this.i18n.loaded()) void this.i18n.init();
      if (!this.theme.loaded()) void this.theme.init();
    });
  }

  toggleLang(): void {
    void this.i18n.setLang(this.i18n.lang() === 'ar' ? 'en' : 'ar');
  }
}
