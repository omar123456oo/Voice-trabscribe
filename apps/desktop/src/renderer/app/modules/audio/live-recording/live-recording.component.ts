import { ChangeDetectionStrategy, Component, computed, effect, inject, signal } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { MatDialog } from '@angular/material/dialog';
import { ActivatedRoute } from '@angular/router';
import type { ProjectDto, RecordingDto } from '@ovi/shared-contracts';
import { firstValueFrom } from 'rxjs';
import { RecorderService } from '../../../core/audio/recorder.service';
import { EngineStatusService } from '../../../core/engine-status.service';
import { formatDuration } from '../../../core/format';
import { TranslationService } from '../../../core/i18n/translation.service';
import { IpcError, IpcService } from '../../../core/ipc.service';
import { NotificationService } from '../../../core/notification.service';
import { ConfirmDialogComponent, type ConfirmData } from '../../../shared/confirm-dialog.component';
import { StateMessageComponent } from '../../../shared/state-message.component';
import { CreateProjectDialogComponent } from '../../projects/create-project-dialog/create-project-dialog.component';

@Component({
  selector: 'ovi-live-recording',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [StateMessageComponent],
  templateUrl: './live-recording.component.html',
  styleUrl: './live-recording.component.scss',
})
export class LiveRecordingComponent {
  protected readonly i18n = inject(TranslationService);
  protected readonly engine = inject(EngineStatusService);
  protected readonly rec = inject(RecorderService);
  private readonly ipc = inject(IpcService);
  private readonly dialog = inject(MatDialog, { optional: true });
  private readonly notify = inject(NotificationService, { optional: true });
  private readonly query = toSignal(inject(ActivatedRoute).queryParamMap, { initialValue: null });

  protected readonly projects = signal<ProjectDto[] | null>(null);
  protected readonly loadError = signal('');
  protected readonly projectId = signal<string>('');
  protected readonly deviceId = signal<string>('');
  protected readonly saved = signal<RecordingDto | null>(null);

  protected readonly busy = computed(() => ['starting', 'recording', 'paused', 'stopping'].includes(this.rec.state()));
  protected readonly clock = computed(() => formatDuration(this.rec.elapsedMs()));
  protected readonly levelPct = computed(() => Math.round(this.rec.level() * 100));
  protected readonly canStart = computed(
    () => !this.busy() && !!this.projectId() && this.rec.devices().length > 0 && this.engine.status().state === 'ready',
  );

  constructor() {
    effect(() => {
      if (this.engine.status().state === 'ready') void this.load();
    });
    void this.rec.refreshDevices();
  }

  async load(): Promise<void> {
    this.loadError.set('');
    try {
      const list = await this.ipc.invoke('projects:list', { limit: 500 });
      this.projects.set(list);
      const wanted = this.query()?.get('projectId');
      const keep = list.find((p) => p.id === (this.projectId() || wanted));
      this.projectId.set(keep?.id ?? list[0]?.id ?? '');
    } catch (e) {
      this.loadError.set(e instanceof IpcError ? e.message : String(e));
    }
  }

  protected deviceLabel(label: string, index: number): string {
    return label || this.i18n.t('recording.deviceN', { n: index + 1 });
  }

  protected async start(): Promise<void> {
    this.saved.set(null);
    await this.rec.start(this.projectId(), this.deviceId() || null);
  }

  protected async stop(): Promise<void> {
    const saved = await this.rec.stop();
    if (saved) {
      this.saved.set(saved);
      this.notify?.success(this.i18n.t('recording.saved'));
    }
  }

  protected async discard(): Promise<void> {
    const ref = this.dialog?.open<ConfirmDialogComponent, ConfirmData, boolean>(ConfirmDialogComponent, {
      data: {
        title: this.i18n.t('recording.discard'),
        message: this.i18n.t('recording.discardConfirm'),
        confirmLabel: this.i18n.t('recording.discard'),
        cancelLabel: this.i18n.t('projects.create.cancel'),
        danger: true,
      },
    });
    if (ref && (await firstValueFrom(ref.afterClosed()))) await this.rec.discard();
  }

  protected openCreateProject(): void {
    this.dialog
      ?.open<CreateProjectDialogComponent, void, ProjectDto>(CreateProjectDialogComponent, { autoFocus: 'first-tabbable' })
      .afterClosed()
      .subscribe((p) => {
        if (!p) return;
        this.projectId.set(p.id);
        void this.load();
      });
  }

  protected duration(ms: number | null): string {
    return formatDuration(ms ?? 0);
  }
}
