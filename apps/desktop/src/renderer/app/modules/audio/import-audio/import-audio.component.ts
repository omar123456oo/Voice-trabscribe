import { ChangeDetectionStrategy, Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { MatDialog } from '@angular/material/dialog';
import { ActivatedRoute, RouterLink } from '@angular/router';
import type { AudioCandidateDto, ProjectDto } from '@ovi/shared-contracts';
import { EngineStatusService } from '../../../core/engine-status.service';
import { describeError, errorText } from '../../../core/errors';
import { formatBytes, formatTime } from '../../../core/format';
import { TranslationService } from '../../../core/i18n/translation.service';
import { IpcService } from '../../../core/ipc.service';
import { JobsService } from '../../../core/jobs.service';
import { StateMessageComponent } from '../../../shared/state-message.component';
import { JobListComponent } from '../../jobs/job-list.component';
import { CreateProjectDialogComponent } from '../../projects/create-project-dialog/create-project-dialog.component';

@Component({
  selector: 'ovi-import-audio',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [StateMessageComponent, JobListComponent, RouterLink],
  templateUrl: './import-audio.component.html',
  styleUrl: './import-audio.component.scss',
})
export class ImportAudioComponent {
  protected readonly i18n = inject(TranslationService);
  protected readonly engine = inject(EngineStatusService);
  private readonly ipc = inject(IpcService);
  private readonly jobsSvc = inject(JobsService);
  private readonly dialog = inject(MatDialog, { optional: true });
  private readonly query = toSignal(inject(ActivatedRoute).queryParamMap, { initialValue: null });

  protected readonly projects = signal<ProjectDto[] | null>(null);
  protected readonly projectId = signal('');
  protected readonly candidates = signal<AudioCandidateDto[]>([]);
  protected readonly selected = signal<Set<string>>(new Set());
  protected readonly picking = signal(false);
  protected readonly importing = signal(false);
  protected readonly error = signal('');
  protected readonly startedIds = signal<string[]>([]);

  protected readonly started = computed(() => {
    const ids = new Set(this.startedIds());
    return this.jobsSvc.jobs().filter((j) => ids.has(j.id));
  });
  protected readonly selectedCount = computed(() => this.selected().size);
  private readonly locale = computed(() => (this.i18n.lang() === 'ar' ? 'ar' : 'en-GB'));

  constructor() {
    effect(() => {
      if (this.engine.status().state === 'ready') untracked(() => void this.load());
    });
  }

  async load(): Promise<void> {
    try {
      const list = await this.ipc.invoke('projects:list', { limit: 500 });
      this.projects.set(list);
      const wanted = this.query()?.get('projectId');
      const keep = list.find((p) => p.id === (this.projectId() || wanted));
      this.projectId.set(keep?.id ?? list[0]?.id ?? '');
    } catch (e) {
      this.error.set(describeError(this.i18n, e));
    }
  }

  protected async pick(): Promise<void> {
    this.picking.set(true);
    this.error.set('');
    try {
      const found = await this.ipc.invoke('audio:pick-files', {});
      if (found.length === 0) return;
      this.candidates.set(found);
      this.selected.set(new Set(found.filter((c) => c.ok).map((c) => c.token)));
    } catch (e) {
      this.error.set(describeError(this.i18n, e));
    } finally {
      this.picking.set(false);
    }
  }

  protected toggle(token: string, on: boolean): void {
    this.selected.update((s) => {
      const next = new Set(s);
      if (on) next.add(token);
      else next.delete(token);
      return next;
    });
  }

  protected async importSelected(): Promise<void> {
    const tokens = [...this.selected()];
    if (!tokens.length || !this.projectId()) return;
    this.importing.set(true);
    this.error.set('');
    try {
      const jobs = await this.ipc.invoke('audio:import', { projectId: this.projectId(), tokens });
      jobs.forEach((j) => this.jobsSvc.upsert(j));
      this.startedIds.update((ids) => [...jobs.map((j) => j.id), ...ids]);
      this.candidates.set([]);
      this.selected.set(new Set());
    } catch (e) {
      this.error.set(describeError(this.i18n, e));
    } finally {
      this.importing.set(false);
    }
  }

  protected clear(): void {
    this.candidates.set([]);
    this.selected.set(new Set());
  }

  protected async cancelJob(id: string): Promise<void> {
    try {
      await this.jobsSvc.cancel(id);
    } catch (e) {
      this.error.set(describeError(this.i18n, e));
    }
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

  protected candidateError(c: AudioCandidateDto): string {
    return errorText(this.i18n, c.error?.code, c.error?.message ?? '');
  }

  protected size(n: number): string {
    return formatBytes(n, this.locale());
  }

  protected time(ms: number): string {
    return formatTime(ms);
  }

  protected channels(n: number): string {
    return n === 1 ? this.i18n.t('audio.mono') : n === 2 ? this.i18n.t('audio.stereo') : String(n);
  }

  protected khz(hz: number): string {
    return `${new Intl.NumberFormat(this.locale(), { maximumFractionDigits: 1 }).format(hz / 1000)} kHz`;
  }
}
