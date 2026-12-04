import { ChangeDetectionStrategy, Component, computed, effect, inject, signal } from '@angular/core';
import { MatDialog } from '@angular/material/dialog';
import { RouterLink } from '@angular/router';
import type { DashboardStatsDto, ProjectDto, SystemInfoDto } from '@ovi/shared-contracts';
import { EngineStatusService } from '../../core/engine-status.service';
import { formatBytes, formatDate } from '../../core/format';
import { TranslationService } from '../../core/i18n/translation.service';
import { IpcError, IpcService } from '../../core/ipc.service';
import { NotificationService } from '../../core/notification.service';
import { StateMessageComponent } from '../../shared/state-message.component';
import { CreateProjectDialogComponent } from '../projects/create-project-dialog/create-project-dialog.component';

@Component({
  selector: 'ovi-dashboard',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [StateMessageComponent, RouterLink],
  templateUrl: './dashboard.component.html',
  styleUrl: './dashboard.component.scss',
})
export class DashboardComponent {
  protected readonly i18n = inject(TranslationService);
  protected readonly engine = inject(EngineStatusService);
  private readonly ipc = inject(IpcService);
  private readonly dialog = inject(MatDialog, { optional: true });
  private readonly notify = inject(NotificationService, { optional: true });

  protected readonly stats = signal<DashboardStatsDto | null>(null);
  protected readonly info = signal<SystemInfoDto | null>(null);
  protected readonly loadError = signal('');
  protected readonly loading = signal(false);

  protected readonly locale = computed(() => (this.i18n.lang() === 'ar' ? 'ar' : 'en-GB'));
  protected readonly activeJobs = computed(() => {
    const s = this.stats();
    return s ? s.jobs.queued + s.jobs.running : 0;
  });
  protected readonly usableGpu = computed(() => this.info()?.gpus.find((g) => g.usable) ?? null);

  constructor() {
    effect(() => {
      if (this.engine.status().state === 'ready') void this.load();
    });
  }

  async load(): Promise<void> {
    this.loading.set(true);
    this.loadError.set('');
    try {
      const [stats, info] = await Promise.all([
        this.ipc.invoke('dashboard:stats', {}),
        this.info() ? Promise.resolve(this.info()!) : this.ipc.invoke('system:info', {}),
      ]);
      this.stats.set(stats);
      this.info.set(info);
    } catch (e) {
      this.loadError.set(e instanceof IpcError ? e.message : String(e));
    } finally {
      this.loading.set(false);
    }
  }

  retryEngine(): void {
    void this.engine.restart();
  }

  openCreateProject(): void {
    if (!this.dialog) return;
    this.dialog
      .open<CreateProjectDialogComponent, void, ProjectDto>(CreateProjectDialogComponent, { autoFocus: 'first-tabbable' })
      .afterClosed()
      .subscribe((project) => {
        if (!project) return;
        this.notify?.success(this.i18n.t('projects.create.created'));
        void this.load();
      });
  }

  protected bytes(n: number): string {
    return formatBytes(n, this.locale());
  }

  protected date(iso: string): string {
    return formatDate(iso, this.locale());
  }

  protected num(n: number): string {
    return new Intl.NumberFormat(this.locale()).format(n);
  }
}
