import { ChangeDetectionStrategy, Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { MatDialog } from '@angular/material/dialog';
import { RouterLink } from '@angular/router';
import type { ProjectDto } from '@ovi/shared-contracts';
import { EngineStatusService } from '../../../core/engine-status.service';
import { describeError } from '../../../core/errors';
import { formatDate } from '../../../core/format';
import { TranslationService } from '../../../core/i18n/translation.service';
import { IpcService } from '../../../core/ipc.service';
import { NotificationService } from '../../../core/notification.service';
import { JobsService } from '../../../core/jobs.service';
import { StateMessageComponent } from '../../../shared/state-message.component';
import { JobListComponent } from '../../jobs/job-list.component';
import { CreateProjectDialogComponent } from '../create-project-dialog/create-project-dialog.component';
import { ProjectActions } from '../project-actions';

type StatusFilter = 'active' | 'archived' | 'all';

@Component({
  selector: 'ovi-project-list',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, StateMessageComponent, JobListComponent],
  templateUrl: './project-list.component.html',
  styleUrl: './project-list.component.scss',
})
export class ProjectListComponent {
  protected readonly i18n = inject(TranslationService);
  protected readonly engine = inject(EngineStatusService);
  private readonly ipc = inject(IpcService);
  private readonly dialog = inject(MatDialog);
  private readonly notify = inject(NotificationService, { optional: true });
  private readonly actions = new ProjectActions(this.dialog, this.ipc, this.i18n);
  private readonly jobsSvc = inject(JobsService);
  private readonly restoreIds = signal<string[]>([]);
  protected readonly restoring = computed(() => {
    const ids = new Set(this.restoreIds());
    return this.jobsSvc.jobs().filter((j) => ids.has(j.id));
  });
  private readonly restoredKey = computed(() =>
    this.restoring()
      .filter((j) => j.status === 'completed')
      .map((j) => j.id)
      .join(','),
  );

  protected readonly filters: StatusFilter[] = ['active', 'archived', 'all'];
  protected readonly query = signal('');
  protected readonly status = signal<StatusFilter>('active');
  protected readonly projects = signal<ProjectDto[] | null>(null);
  protected readonly error = signal('');
  private readonly locale = computed(() => (this.i18n.lang() === 'ar' ? 'ar' : 'en-GB'));
  private timer: ReturnType<typeof setTimeout> | null = null;

  constructor() {
    effect(() => {
      if (this.engine.status().state !== 'ready') return;
      this.status();
      untracked(() => void this.load());
    });
    effect(() => {
      if (this.restoredKey()) untracked(() => void this.load());
    });
  }

  protected async restore(): Promise<void> {
    await this.run(async () => {
      const job = await this.ipc.invoke('projects:restore', {});
      if (!job) return;
      this.jobsSvc.upsert(job);
      this.restoreIds.update((ids) => [job.id, ...ids]);
    });
  }

  protected async cancelJob(id: string): Promise<void> {
    await this.run(() => this.jobsSvc.cancel(id));
  }

  async load(): Promise<void> {
    this.error.set('');
    try {
      const q = this.query().trim();
      this.projects.set(await this.ipc.invoke('projects:list', { limit: 500, status: this.status(), ...(q ? { query: q } : {}) }));
    } catch (e) {
      this.error.set(describeError(this.i18n, e));
    }
  }

  protected onSearch(text: string): void {
    this.query.set(text);
    if (this.timer) clearTimeout(this.timer);
    this.timer = setTimeout(() => void this.load(), 200);
  }

  protected create(): void {
    this.dialog
      .open<CreateProjectDialogComponent, void, ProjectDto>(CreateProjectDialogComponent, { autoFocus: 'first-tabbable' })
      .afterClosed()
      .subscribe((p) => {
        if (!p) return;
        this.notify?.success(this.i18n.t('projects.create.created'));
        void this.load();
      });
  }

  protected async rename(p: ProjectDto): Promise<void> {
    await this.run(async () => {
      if (await this.actions.rename(p)) await this.load();
    });
  }

  protected async toggleArchive(p: ProjectDto): Promise<void> {
    await this.run(async () => {
      await this.actions.setArchived(p, p.status !== 'archived');
      this.notify?.success(this.i18n.t(p.status === 'archived' ? 'projects.unarchived' : 'projects.archived'));
      await this.load();
    });
  }

  protected async remove(p: ProjectDto): Promise<void> {
    await this.run(async () => {
      if (!(await this.actions.delete(p))) return;
      this.notify?.success(this.i18n.t('projects.deleted', { name: p.name }));
      await this.load();
    });
  }

  protected date(iso: string): string {
    return formatDate(iso, this.locale());
  }

  private async run(fn: () => Promise<void>): Promise<void> {
    try {
      await fn();
    } catch (e) {
      this.notify?.error(describeError(this.i18n, e));
    }
  }
}
