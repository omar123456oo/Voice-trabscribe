import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { TranslationService } from '../../core/i18n/translation.service';

interface GuideSection {
  id: string;
  icon: string;
  /** Number of numbered steps; text keys are `guide.<id>.step<N>`. */
  steps: number;
  /** Screenshot base names in assets/guide (`<name>-<lang>.png`). */
  images: string[];
  tip?: boolean;
  /** Number of question/answer pairs; keys are `guide.<id>.q<N>` / `guide.<id>.a<N>`. */
  faq?: number;
}

/** Step-by-step user guide with real screenshots of the app, in English and Arabic. */
@Component({
  selector: 'ovi-guide',
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './guide.component.html',
  styleUrl: './guide.component.scss',
})
export class GuideComponent {
  protected readonly i18n = inject(TranslationService);
  protected readonly zoomed = signal<string | null>(null);

  protected readonly sections: GuideSection[] = [
    { id: 'start', icon: 'space_dashboard', steps: 3, images: ['01-dashboard'] },
    { id: 'models', icon: 'deployed_code', steps: 4, images: ['02-models'], tip: true },
    { id: 'projects', icon: 'folder', steps: 4, images: ['03-create-project', '04-project-empty'] },
    { id: 'import', icon: 'upload_file', steps: 5, images: ['05-import', '06-recording'], tip: true },
    { id: 'transcribe', icon: 'subtitles', steps: 6, images: ['07-transcribe-dialog', '08-transcript'], tip: true },
    { id: 'edit', icon: 'edit_note', steps: 4, images: ['22-transcript-edit'], tip: true },
    { id: 'enhance', icon: 'noise_control_off', steps: 4, images: ['09-enhance-dialog', '10-ab-compare'] },
    {
      id: 'speakers',
      icon: 'record_voice_over',
      steps: 6,
      images: ['11-speakers', '21-speaker-named', '14-speakers-screen'],
      tip: true,
    },
    {
      id: 'topics',
      icon: 'topic',
      steps: 6,
      images: ['12-topics', '19-topic-edit', '20-topic-versions', '15-topics-screen'],
      tip: true,
    },
    { id: 'reports', icon: 'picture_as_pdf', steps: 5, images: ['13-reports', '23-report-cover', '24-report-page'] },
    { id: 'jobs', icon: 'pending_actions', steps: 3, images: ['16-jobs'] },
    { id: 'live', icon: 'mic', steps: 4, images: ['17-live-recording'] },
    { id: 'backup', icon: 'inventory_2', steps: 5, images: ['25-project-backup', '26-projects-list'], tip: true },
    { id: 'settings', icon: 'settings', steps: 4, images: ['18-settings'] },
    { id: 'shortcuts', icon: 'keyboard', steps: 5, images: [] },
    { id: 'faq', icon: 'help', steps: 0, images: [], faq: 7 },
  ];

  protected stepKeys(s: GuideSection): string[] {
    return Array.from({ length: s.steps }, (_, i) => `guide.${s.id}.step${i + 1}`);
  }

  protected faqKeys(s: GuideSection): { q: string; a: string }[] {
    return Array.from({ length: s.faq ?? 0 }, (_, i) => ({
      q: `guide.${s.id}.q${i + 1}`,
      a: `guide.${s.id}.a${i + 1}`,
    }));
  }

  protected src(name: string): string {
    return `assets/guide/${name}-${this.i18n.lang()}.png`;
  }

  protected go(id: string): void {
    document.getElementById(`guide-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
}
