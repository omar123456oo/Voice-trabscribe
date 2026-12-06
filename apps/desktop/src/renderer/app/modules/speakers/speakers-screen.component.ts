import { ChangeDetectionStrategy, Component, effect, inject, signal, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';
import type { ProjectDto, RecordingDto } from '@ovi/shared-contracts';
import { EngineStatusService } from '../../core/engine-status.service';
import { describeError } from '../../core/errors';
import { TranslationService } from '../../core/i18n/translation.service';
import { IpcService } from '../../core/ipc.service';
import { StateMessageComponent } from '../../shared/state-message.component';
import { SpeakersPanelComponent } from './speakers-panel.component';

/** Speaker management across projects: pick a transcribed recording, then manage its speakers. */
@Component({
  selector: 'ovi-speakers-screen',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, StateMessageComponent, SpeakersPanelComponent],
  template: `
    <header class="page-head">
      <div>
        <h1>{{ i18n.t('nav.speakers') }}</h1>
        <p class="lead">{{ i18n.t('speakers.lead') }}</p>
      </div>
    </header>
    @if (error()) {
      <ovi-state-message icon="error" tone="error" [text]="error()" />
    }
    @if (projects()?.length === 0) {
      <ovi-state-message icon="folder_off" [text]="i18n.t('reports.noProjects')" data-testid="speakers-no-projects" />
    } @else {
      <section class="panel toolbar">
        <label class="field">
          <span class="field__label">{{ i18n.t('recording.project') }}</span>
          <select class="text-input" (change)="selectProject($any($event.target).value)" data-testid="speakers-project">
            @for (p of projects() ?? []; track p.id) {
              <option [value]="p.id" [selected]="p.id === projectId()">{{ p.name }}</option>
            }
          </select>
        </label>
        <label class="field">
          <span class="field__label">{{ i18n.t('audio.file') }}</span>
          <select class="text-input" (change)="recordingId.set($any($event.target).value)" [disabled]="!recordings().length"
            data-testid="speakers-recording">
            @for (r of recordings(); track r.id) {
              <option [value]="r.id" [selected]="r.id === recordingId()">{{ r.fileName }}</option>
            }
          </select>
        </label>
        @if (projectId()) {
          <a class="btn btn--quiet" [routerLink]="['/projects', projectId()]">{{ i18n.t('speakers.openProject') }}</a>
        }
      </section>
      @if (recordingId(); as rid) {
        <section class="panel pad"><ovi-speakers-panel [recordingId]="rid" /></section>
      } @else if (projects()?.length) {
        <ovi-state-message icon="record_voice_over" [text]="i18n.t('speakers.noTranscribed')" data-testid="speakers-none" />
      }
    }
  `,
  styles: `
    :host { display: block; }
    .panel, ovi-state-message { display: block; margin-top: 20px; }
    .toolbar { display: flex; align-items: flex-end; gap: 16px; padding: 16px 18px; flex-wrap: wrap; }
    .field { display: flex; flex-direction: column; gap: 6px; min-width: 240px; }
    .field__label { font-size: 0.8125rem; font-weight: 600; color: var(--ovi-muted); }
    .pad { padding: 14px 16px; }
  `,
})
export class SpeakersScreenComponent {
  protected readonly i18n = inject(TranslationService);
  private readonly engine = inject(EngineStatusService);
  private readonly ipc = inject(IpcService);

  protected readonly projects = signal<ProjectDto[] | null>(null);
  protected readonly projectId = signal('');
  protected readonly recordings = signal<RecordingDto[]>([]);
  protected readonly recordingId = signal('');
  protected readonly error = signal('');

  constructor() {
    effect(() => {
      if (this.engine.status().state !== 'ready') return;
      untracked(() => void this.load());
    });
  }

  private async load(): Promise<void> {
    try {
      const list = await this.ipc.invoke('projects:list', { limit: 500 });
      this.projects.set(list);
      await this.selectProject(list[0]?.id ?? '');
    } catch (e) {
      this.error.set(describeError(this.i18n, e));
    }
  }

  protected async selectProject(id: string): Promise<void> {
    this.projectId.set(id);
    this.recordings.set([]);
    this.recordingId.set('');
    if (!id) return;
    try {
      const list = (await this.ipc.invoke('recordings:list', { projectId: id })).filter((r) => r.status === 'processed');
      if (this.projectId() !== id) return;
      this.recordings.set(list);
      this.recordingId.set(list[0]?.id ?? '');
    } catch (e) {
      this.error.set(describeError(this.i18n, e));
    }
  }
}
