import { ChangeDetectionStrategy, Component, computed, effect, inject, signal, untracked } from '@angular/core';
import type { ProjectDto, RecordingDto } from '@ovi/shared-contracts';
import { EngineStatusService } from '../../core/engine-status.service';
import { describeError } from '../../core/errors';
import { formatBytes, formatDate, formatDuration } from '../../core/format';
import { TranslationService } from '../../core/i18n/translation.service';
import { IpcService } from '../../core/ipc.service';
import { StateMessageComponent } from '../../shared/state-message.component';

/** Export a recording's transcript (speakers, timestamps, recording details) to a PDF file the user chooses. */
@Component({
  selector: 'ovi-reports',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [StateMessageComponent],
  templateUrl: './reports.component.html',
  styleUrl: './reports.component.scss',
})
export class ReportsComponent {
  protected readonly i18n = inject(TranslationService);
  protected readonly engine = inject(EngineStatusService);
  private readonly ipc = inject(IpcService);

  protected readonly projects = signal<ProjectDto[] | null>(null);
  protected readonly projectId = signal('');
  protected readonly recordings = signal<RecordingDto[] | null>(null);
  protected readonly error = signal('');
  /** Recording id currently being exported; one export at a time. */
  protected readonly exporting = signal<string | null>(null);
  protected readonly saved = signal<{ recordingId: string; sizeBytes: number } | null>(null);
  protected readonly reportType = signal<'A' | 'B' | 'C'>('A');
  protected readonly template = signal<'standard' | 'compact' | 'large'>('standard');
  /** Report labels language; defaults to the interface language. */
  protected readonly reportLang = signal<'en' | 'ar' | null>(null);
  protected readonly types = ['A', 'B', 'C'] as const;
  protected readonly templates = ['standard', 'compact', 'large'] as const;
  protected readonly locale = computed(() => (this.i18n.lang() === 'ar' ? 'ar' : 'en-GB'));
  protected readonly formatBytes = formatBytes;
  protected readonly formatDate = formatDate;
  protected readonly formatDuration = formatDuration;

  constructor() {
    effect(() => {
      if (this.engine.status().state !== 'ready') return;
      untracked(() => void this.load());
    });
  }

  async load(): Promise<void> {
    this.error.set('');
    try {
      const list = await this.ipc.invoke('projects:list', { limit: 500 });
      this.projects.set(list);
      const keep = list.find((p) => p.id === this.projectId());
      await this.selectProject(keep?.id ?? list[0]?.id ?? '');
    } catch (e) {
      this.error.set(describeError(this.i18n, e));
    }
  }

  protected async selectProject(id: string): Promise<void> {
    this.projectId.set(id);
    this.saved.set(null);
    this.recordings.set(null);
    if (!id) return;
    try {
      const list = await this.ipc.invoke('recordings:list', { projectId: id });
      if (this.projectId() === id) this.recordings.set(list.filter((r) => r.status !== 'recording'));
    } catch (e) {
      this.error.set(describeError(this.i18n, e));
    }
  }

  protected async exportPdf(r: RecordingDto): Promise<void> {
    if (this.exporting()) return;
    const project = this.projects()?.find((p) => p.id === r.projectId);
    const base = r.fileName.replace(/\.[^.]+$/, '');
    const defaultName = `${project ? `${project.name} - ` : ''}${base}`.slice(0, 400);
    this.exporting.set(r.id);
    this.error.set('');
    this.saved.set(null);
    try {
      const result = await this.ipc.invoke('reports:export', {
        recordingId: r.id,
        defaultName,
        reportType: this.reportType(),
        template: this.template(),
        language: this.reportLang() ?? this.i18n.lang(),
      });
      if (result) this.saved.set({ recordingId: r.id, sizeBytes: result.sizeBytes });
    } catch (e) {
      this.error.set(describeError(this.i18n, e));
    } finally {
      this.exporting.set(null);
    }
  }
}
