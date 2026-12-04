import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { EngineStatusService } from './core/engine-status.service';
import { TranslationService } from './core/i18n/translation.service';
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
  protected readonly nav = NAV_ITEMS;
  protected readonly collapsed = signal(false);
  protected readonly engineLabel = computed(() => this.i18n.t(`engine.${this.engine.status().state}`));

  toggleLang(): void {
    void this.i18n.setLang(this.i18n.lang() === 'ar' ? 'en' : 'ar');
  }
}
