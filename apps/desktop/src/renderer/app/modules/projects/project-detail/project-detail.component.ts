import { ChangeDetectionStrategy, Component, computed, effect, inject, signal, untracked, viewChild } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { MatDialog } from '@angular/material/dialog';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import type { ProjectDto, RecordingDto } from '@ovi/shared-contracts';
import { firstValueFrom, map } from 'rxjs';
import { EngineStatusService } from '../../../core/engine-status.service';
import { describeError } from '../../../core/errors';
import { formatBytes, formatDate, formatTime } from '../../../core/format';
import { TranslationService } from '../../../core/i18n/translation.service';
import { IpcError, IpcService } from '../../../core/ipc.service';
import { JobsService } from '../../../core/jobs.service';
import { NotificationService } from '../../../core/notification.service';
import { ConfirmDialogComponent, type ConfirmData } from '../../../shared/confirm-dialog.component';
import { StateMessageComponent } from '../../../shared/state-message.component';
import { AudioPlayerComponent } from '../../audio/audio-player/audio-player.component';
import { JobListComponent } from '../../jobs/job-list.component';
import { TranscribeDialogComponent, type TranscribeData, type TranscribeResult } from '../../transcription/transcribe-dialog.component';
import { TranscriptPanelComponent } from '../../transcription/transcript-panel.component';
import { ProjectActions } from '../project-actions';

type Tab = 'recordings' | 'history';

@Component({
  selector: 'ovi-project-detail',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, StateMessageComponent, AudioPlayerComponent, JobListComponent, TranscriptPanelComponent],
  templateUrl: './project-detail.component.html',
  styleUrl: './project-detail.component.scss',
})
export class ProjectDetailComponent {
  protected readonly i18n = inject(TranslationService);
  protected readonly engine = inject(EngineStatusService);
  private readonly ipc = inject(IpcService);
  private readonly jobsSvc = inject(JobsService);
  private readonly router = inject(Router);
  private readonly dialog = inject(MatDialog);
  private readonly notify = inject(NotificationService, { optional: true });
  private readonly actions = new ProjectActions(this.dialog, this.ipc, this.i18n);

  protected readonly id = toSignal(inject(ActivatedRoute).paramMap.pipe(map((p) => p.get('id') ?? '')), { initialValue: '' });
  protected readonly project = signal<ProjectDto | null>(null);
  protected readonly recordings = signal<RecordingDto[] | null>(null);
  protected readonly selectedId = signal<string | null>(null);
  protected readonly tab = signal<Tab>('recordings');
  protected readonly notFound = signal(false);
  protected readonly error = signal('');

  protected readonly history = computed(() => this.jobsSvc.jobs().filter((j) => j.projectId === this.id()));
  protected readonly activeImports = computed(() => this.history().filter((j) => j.status === 'queued' || j.status === 'running'));
  protected readonly selected = computed(() => this.recordings()?.find((r) => r.id === this.selectedId()) ?? null);
  protected readonly player = viewChild(AudioPlayerComponent);
  /** Changes whenever a job of this project finishes, to refresh the recordings and the transcript
   * panel (a re-transcribe keeps the same recording id, so it would otherwise never reload, I6). */
  protected readonly finishedKey = computed(() =>
    this.history()
      .filter((j) => j.status === 'completed' || j.status === 'failed' || j.status === 'cancelled')
      .map((j) => j.id)
      .join(','),
  );
  private readonly locale = computed(() => (this.i18n.lang() === 'ar' ? 'ar' : 'en-GB'));

  constructor() {
    effect(() => {
      const id = this.id();
      if (this.engine.status().state !== 'ready' || !id) return;
      untracked(() => void this.load(id));
    });
    effect(() => {
      this.finishedKey();
      untracked(() => {
        if (this.project()) void this.loadRecordings(this.project()!.id);
      });
    });
  }

  async load(id: string): Promise<void> {
    this.error.set('');
    this.notFound.set(false);
    try {
      this.project.set(await this.ipc.invoke('projects:get', { id }));
      await Promise.all([this.loadRecordings(id), this.jobsSvc.load(id)]);
    } catch (e) {
      if (e instanceof IpcError && e.code === 'NOT_FOUND') this.notFound.set(true);
      else this.error.set(describeError(this.i18n, e));
    }
  }

  private async loadRecordings(id: string): Promise<void> {
    try {
      const list = await this.ipc.invoke('recordings:list', { projectId: id });
      this.recordings.set(list);
      if (!list.some((r) => r.id === this.selectedId())) {
        this.selectedId.set(list.find((r) => this.playable(r))?.id ?? null);
      }
    } catch (e) {
      this.error.set(describeError(this.i18n, e));
    }
  }

  protected playable(r: RecordingDto): boolean {
    return r.status === 'imported' || r.status === 'recovered' || r.status === 'processed';
  }

  /** True while a transcribe job for this recording is queued or running. */
  protected transcribing(r: RecordingDto): boolean {
    return this.jobsSvc
      .jobs()
      .some((j) => j.recordingId === r.id && j.jobType === 'transcribe' && (j.status === 'queued' || j.status === 'running'));
  }

  protected select(r: RecordingDto): void {
    if (this.playable(r)) this.selectedId.set(r.id);
  }

  protected async rename(): Promise<void> {
    const p = this.project();
    if (!p) return;
    await this.run(async () => {
      const renamed = await this.actions.rename(p);
      if (renamed) this.project.set(renamed);
    });
  }

  protected async toggleArchive(): Promise<void> {
    const p = this.project();
    if (!p) return;
    await this.run(async () => {
      this.project.set(await this.actions.setArchived(p, p.status !== 'archived'));
      this.notify?.success(this.i18n.t(p.status === 'archived' ? 'projects.unarchived' : 'projects.archived'));
    });
  }

  protected async remove(): Promise<void> {
    const p = this.project();
    if (!p) return;
    await this.run(async () => {
      if (!(await this.actions.delete(p))) return;
      this.jobsSvc.dropProject(p.id);
      this.notify?.success(this.i18n.t('projects.deleted', { name: p.name }));
      await this.router.navigate(['/projects']);
    });
  }

  protected async exportProject(): Promise<void> {
    const p = this.project();
    if (!p) return;
    await this.run(async () => {
      const job = await this.ipc.invoke('projects:export', { id: p.id });
      if (!job) return;
      this.jobsSvc.upsert(job);
      this.notify?.success(this.i18n.t('projects.exportStarted'));
      this.tab.set('history');
    });
  }

  protected async cancelJob(id: string): Promise<void> {
    await this.run(() => this.jobsSvc.cancel(id));
  }

  protected async transcribe(): Promise<void> {
    const r = this.selected();
    if (!r || !this.playable(r) || this.transcribing(r)) return;
    await this.run(async () => {
      const models = (await this.ipc.invoke('models:list', {})).filter((m) => m.status !== 'invalid');
      const ref = this.dialog.open<TranscribeDialogComponent, TranscribeData, TranscribeResult>(TranscribeDialogComponent, {
        data: {
          title: this.i18n.t('transcription.dialog.title'),
          models,
          modelLabel: this.i18n.t('transcription.dialog.model'),
          languageLabel: this.i18n.t('transcription.dialog.language'),
          languages: [
            { value: 'auto', label: this.i18n.t('transcription.dialog.language.auto') },
            { value: 'ar', label: this.i18n.t('transcription.dialog.language.ar') },
            { value: 'en', label: this.i18n.t('transcription.dialog.language.en') },
          ],
          vocabularyLabel: this.i18n.t('transcription.dialog.vocabulary'),
          submitLabel: this.i18n.t('transcription.dialog.submit'),
          cancelLabel: this.i18n.t('projects.create.cancel'),
        },
      });
      const choice = await firstValueFrom(ref.afterClosed());
      if (!choice) return;
      await this.startTranscription(r.id, choice);
    });
  }

  private async startTranscription(recordingId: string, choice: TranscribeResult, replace = false): Promise<void> {
    try {
      const job = await this.ipc.invoke('transcription:start', {
        recordingId,
        modelId: choice.modelId,
        language: choice.language,
        vocabularyPrompt: choice.vocabularyPrompt,
        ...(replace ? { replace: true } : {}),
      });
      this.jobsSvc.upsert(job);
      this.notify?.success(this.i18n.t('transcription.started'));
      this.tab.set('history');
    } catch (e) {
      if (e instanceof IpcError && e.code === 'ALREADY_TRANSCRIBED') {
        const raw = e.data?.['editedSegments'];
        const count = typeof raw === 'number' ? raw : 0;
        const ref = this.dialog.open<ConfirmDialogComponent, ConfirmData, boolean>(ConfirmDialogComponent, {
          data: {
            title: this.i18n.t('transcription.replace.title'),
            message: this.i18n.t('transcription.replace.message', { count }),
            confirmLabel: this.i18n.t('transcription.replace.confirm'),
            cancelLabel: this.i18n.t('projects.create.cancel'),
            danger: true,
          },
        });
        if (await firstValueFrom(ref.afterClosed())) await this.startTranscription(recordingId, choice, true);
        return;
      }
      throw e;
    }
  }

  protected statusChip(r: RecordingDto): string {
    const tone: Record<string, string> = { imported: 'chip--ok', processed: 'chip--ok', recovered: 'chip--warn', failed: 'chip--error', recording: 'chip--live', processing: 'chip--warn' };
    return `chip ${tone[r.status] ?? ''}`;
  }

  protected time(ms: number | null): string {
    return ms === null ? '–' : formatTime(ms);
  }

  protected size(n: number | null): string {
    return n === null ? '–' : formatBytes(n, this.locale());
  }

  protected khz(hz: number | null): string {
    return hz === null ? '–' : `${new Intl.NumberFormat(this.locale(), { maximumFractionDigits: 1 }).format(hz / 1000)} kHz`;
  }

  protected channels(n: number | null): string {
    return n === 1 ? this.i18n.t('audio.mono') : n === 2 ? this.i18n.t('audio.stereo') : n === null ? '–' : String(n);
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
