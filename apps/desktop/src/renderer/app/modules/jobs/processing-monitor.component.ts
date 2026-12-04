import { ChangeDetectionStrategy, Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { EngineStatusService } from '../../core/engine-status.service';
import { describeError } from '../../core/errors';
import { TranslationService } from '../../core/i18n/translation.service';
import { IpcService } from '../../core/ipc.service';
import { JobsService } from '../../core/jobs.service';
import { NotificationService } from '../../core/notification.service';
import { StateMessageComponent } from '../../shared/state-message.component';
import { JobListComponent } from './job-list.component';

type Filter = 'all' | 'active' | 'failed';

@Component({
  selector: 'ovi-processing-monitor',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [JobListComponent, StateMessageComponent],
  template: `
    <header class="page-head">
      <div>
        <h1>{{ i18n.t('jobs.title') }}</h1>
        <p class="lead">{{ i18n.t('jobs.lead') }}</p>
      </div>
      <div class="segmented" role="group" [attr.aria-label]="i18n.t('jobs.filter')">
        @for (f of filters; track f) {
          <button type="button" [attr.aria-pressed]="filter() === f" (click)="filter.set(f)" [attr.data-testid]="'filter-' + f">
            {{ i18n.t('jobs.filter.' + f) }}
          </button>
        }
      </div>
    </header>
    @if (loadError()) {
      <ovi-state-message icon="error" tone="error" [text]="loadError()">
        <button type="button" class="btn btn--quiet" (click)="load()">{{ i18n.t('engine.retry') }}</button>
      </ovi-state-message>
    }
    @if (shown().length === 0) {
      <ovi-state-message icon="task_alt" [text]="i18n.t('jobs.empty')" data-testid="jobs-empty" />
    } @else {
      <section class="panel">
        <ovi-job-list [jobs]="shown()" [projectNames]="names()" (cancel)="cancel($event)" />
      </section>
    }
  `,
  styles: `:host { display: block; } .panel, ovi-state-message { display: block; margin-top: 20px; }`,
})
export class ProcessingMonitorComponent {
  protected readonly i18n = inject(TranslationService);
  private readonly engine = inject(EngineStatusService);
  private readonly ipc = inject(IpcService);
  private readonly jobsSvc = inject(JobsService);
  private readonly notify = inject(NotificationService, { optional: true });

  protected readonly filters: Filter[] = ['all', 'active', 'failed'];
  protected readonly filter = signal<Filter>('all');
  protected readonly names = signal<Record<string, string>>({});
  protected readonly loadError = signal('');
  protected readonly shown = computed(() => {
    const f = this.filter();
    return this.jobsSvc
      .jobs()
      .filter((j) => f === 'all' || (f === 'failed' ? j.status === 'failed' : j.status === 'queued' || j.status === 'running'));
  });

  constructor() {
    effect(() => {
      if (this.engine.status().state === 'ready') untracked(() => void this.load());
    });
  }

  async load(): Promise<void> {
    this.loadError.set('');
    try {
      const [, projects] = await Promise.all([this.jobsSvc.load(), this.ipc.invoke('projects:list', { status: 'all', limit: 500 })]);
      this.names.set(Object.fromEntries(projects.map((p) => [p.id, p.name])));
    } catch (e) {
      this.loadError.set(describeError(this.i18n, e));
    }
  }

  protected async cancel(id: string): Promise<void> {
    try {
      await this.jobsSvc.cancel(id);
    } catch (e) {
      this.notify?.error(describeError(this.i18n, e));
    }
  }
}
