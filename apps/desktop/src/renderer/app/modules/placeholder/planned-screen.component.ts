import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { TranslationService } from '../../core/i18n/translation.service';
import { StateMessageComponent } from '../../shared/state-message.component';

/** Honest placeholder for screens of later phases. Shows no sample data. */
@Component({
  selector: 'ovi-planned-screen',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [StateMessageComponent, RouterLink],
  template: `
    <header class="page-head">
      <h1>{{ i18n.t(titleKey()) }}</h1>
    </header>
    <ovi-state-message icon="construction" [title]="i18n.t('common.plannedTitle')"
      [text]="i18n.t('common.plannedFor', { phase: phase() })" data-testid="planned-state">
      <a routerLink="/" class="btn btn--quiet">{{ i18n.t('common.backToDashboard') }}</a>
    </ovi-state-message>
  `,
})
export class PlannedScreenComponent {
  protected readonly i18n = inject(TranslationService);
  private readonly data = toSignal(inject(ActivatedRoute).data, { initialValue: {} as Record<string, unknown> });
  protected readonly titleKey = computed(() => String(this.data()['titleKey'] ?? 'nav.dashboard'));
  protected readonly phase = computed(() => Number(this.data()['phase'] ?? 0));
}
