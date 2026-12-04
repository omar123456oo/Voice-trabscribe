import { ChangeDetectionStrategy, Component, computed, inject, input, output } from '@angular/core';
import type { JobDto } from '@ovi/shared-contracts';
import { formatDate } from '../../core/format';
import { TranslationService } from '../../core/i18n/translation.service';

/** Table of background jobs with live progress. */
@Component({
  selector: 'ovi-job-list',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <table class="data-table" data-testid="job-list">
      <thead>
        <tr>
          <th>{{ i18n.t('jobs.task') }}</th>
          @if (projectNames()) {
            <th>{{ i18n.t('jobs.project') }}</th>
          }
          <th>{{ i18n.t('jobs.status') }}</th>
          <th class="progress-col">{{ i18n.t('jobs.progress') }}</th>
          <th>{{ i18n.t('jobs.created') }}</th>
          <th><span class="visually-hidden">{{ i18n.t('jobs.actions') }}</span></th>
        </tr>
      </thead>
      <tbody>
        @for (j of jobs(); track j.id) {
          <tr [attr.data-job]="j.id" [attr.data-status]="j.status">
            <td>
              <div class="task">{{ i18n.t('jobs.type.' + j.jobType) }}</div>
              @if (j.label) {
                <div class="sub" dir="auto">{{ j.label }}</div>
              }
              @if (j.status === 'failed' && j.errorMessage) {
                <div class="err" role="note" data-testid="job-error">{{ j.errorMessage }}</div>
              }
            </td>
            @if (projectNames(); as names) {
              <td dir="auto">{{ j.projectId ? (names[j.projectId] ?? '–') : '–' }}</td>
            }
            <td><span class="chip" [class]="chipClass(j)">{{ i18n.t('jobs.state.' + j.status) }}</span></td>
            <td class="progress-col">
              @if (j.status === 'running' || j.status === 'queued') {
                <div class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" [attr.aria-valuenow]="pct(j)">
                  <div class="bar__fill" [style.width.%]="pct(j)"></div>
                </div>
                <span class="sub num" data-testid="job-progress">
                  {{ pct(j) }}%@if (j.stage) { · {{ i18n.t('jobs.stage.' + j.stage) }} }
                </span>
              }
            </td>
            <td class="num sub">{{ date(j.createdAt) }}</td>
            <td>
              @if (j.status === 'running' || j.status === 'queued') {
                <button type="button" class="btn btn--quiet btn--sm" (click)="cancel.emit(j.id)" data-testid="job-cancel">
                  {{ i18n.t('jobs.cancel') }}
                </button>
              }
            </td>
          </tr>
        }
      </tbody>
    </table>
  `,
  styles: `
    :host { display: block; overflow-x: auto; }
    .task { font-weight: 600; }
    .sub { color: var(--ovi-muted); font-size: 0.8125rem; }
    .err { color: var(--ovi-error); font-size: 0.8125rem; margin-top: 2px; max-width: 60ch; }
    .progress-col { width: 220px; }
    .bar { height: 6px; border-radius: 3px; background: var(--ovi-line); overflow: hidden; margin-bottom: 4px; }
    .bar__fill { height: 100%; background: var(--ovi-signal); transition: width 200ms linear; }
    .visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
  `,
})
export class JobListComponent {
  protected readonly i18n = inject(TranslationService);
  readonly jobs = input.required<readonly JobDto[]>();
  /** When given, a project column is shown. */
  readonly projectNames = input<Partial<Record<string, string>> | null>(null);
  readonly cancel = output<string>();

  private readonly locale = computed(() => (this.i18n.lang() === 'ar' ? 'ar' : 'en-GB'));

  protected pct(j: JobDto): number {
    return Math.round(j.progress * 100);
  }

  protected date(iso: string): string {
    return formatDate(iso, this.locale());
  }

  protected chipClass(j: JobDto): string {
    const tone = { completed: 'chip--ok', failed: 'chip--error', running: 'chip--warn', queued: '', cancelled: '' }[j.status];
    return `chip ${tone}`;
  }
}
