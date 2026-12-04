import { ChangeDetectionStrategy, Component, input } from '@angular/core';

/** Empty, error and planned states share one quiet layout: icon, title, explanation, actions. */
@Component({
  selector: 'ovi-state-message',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="state" [class.state--error]="tone() === 'error'" role="status">
      <span class="material-symbols-outlined state__icon" aria-hidden="true">{{ icon() }}</span>
      <div class="state__body">
        @if (title()) {
          <p class="state__title">{{ title() }}</p>
        }
        <p class="state__text">{{ text() }}</p>
        <div class="state__actions"><ng-content /></div>
      </div>
    </div>
  `,
  styles: `
    .state { display: flex; gap: 14px; align-items: flex-start; padding: 18px 20px; border: 1px dashed var(--ovi-line-strong); border-radius: 6px; background: var(--ovi-surface); }
    .state--error { border: 1px solid var(--ovi-error); background: var(--ovi-error-wash); }
    .state__icon { font-size: 22px; color: var(--ovi-muted); margin-top: 1px; }
    .state--error .state__icon { color: var(--ovi-error); }
    .state__title { margin: 0 0 4px; font-weight: 600; }
    .state__text { margin: 0; color: var(--ovi-muted); max-width: 62ch; }
    .state__actions:not(:empty) { margin-top: 12px; display: flex; gap: 8px; }
  `,
})
export class StateMessageComponent {
  readonly icon = input('info');
  readonly title = input<string>('');
  readonly text = input.required<string>();
  readonly tone = input<'neutral' | 'error'>('neutral');
}
