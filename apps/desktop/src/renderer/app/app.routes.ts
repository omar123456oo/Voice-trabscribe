import { Routes } from '@angular/router';
import { ImportAudioComponent } from './modules/audio/import-audio/import-audio.component';
import { LiveRecordingComponent } from './modules/audio/live-recording/live-recording.component';
import { ProcessingMonitorComponent } from './modules/jobs/processing-monitor.component';
import { ProjectDetailComponent } from './modules/projects/project-detail/project-detail.component';
import { ProjectListComponent } from './modules/projects/project-list/project-list.component';
import { DashboardComponent } from './modules/dashboard/dashboard.component';
import { ModelManagerComponent } from './modules/models/model-manager.component';
import { ReportsComponent } from './modules/reports/reports.component';
import { SettingsComponent } from './modules/settings/settings.component';
import { SpeakersScreenComponent } from './modules/speakers/speakers-screen.component';
import { TopicsScreenComponent } from './modules/topics/topics-screen.component';
import { GuideComponent } from './modules/guide/guide.component';
import { PlannedScreenComponent } from './modules/placeholder/planned-screen.component';

export interface NavItem {
  path: string;
  icon: string;
  titleKey: string;
}

export const NAV_ITEMS: NavItem[] = [
  { path: '', icon: 'space_dashboard', titleKey: 'nav.dashboard' },
  { path: 'recording/new', icon: 'mic', titleKey: 'nav.newRecording' },
  { path: 'import', icon: 'upload_file', titleKey: 'nav.importAudio' },
  { path: 'projects', icon: 'folder', titleKey: 'nav.projects' },
  { path: 'jobs', icon: 'pending_actions', titleKey: 'nav.jobs' },
  { path: 'transcription', icon: 'subtitles', titleKey: 'nav.transcription' },
  { path: 'speakers', icon: 'record_voice_over', titleKey: 'nav.speakers' },
  { path: 'topics', icon: 'topic', titleKey: 'nav.topics' },
  { path: 'reports', icon: 'picture_as_pdf', titleKey: 'nav.reports' },
  { path: 'settings', icon: 'settings', titleKey: 'nav.settings' },
  { path: 'guide', icon: 'menu_book', titleKey: 'nav.guide' },
];

const planned = (path: string, titleKey: string, phase: number) => ({
  path,
  component: PlannedScreenComponent,
  data: { titleKey, phase },
});

export const routes: Routes = [
  { path: '', component: DashboardComponent, pathMatch: 'full' },
  { path: 'recording/new', component: LiveRecordingComponent },
  { path: 'import', component: ImportAudioComponent },
  { path: 'projects', component: ProjectListComponent },
  { path: 'projects/:id', component: ProjectDetailComponent },
  { path: 'jobs', component: ProcessingMonitorComponent },
  { path: 'transcription', component: ModelManagerComponent },
  { path: 'speakers', component: SpeakersScreenComponent },
  { path: 'topics', component: TopicsScreenComponent },
  { path: 'reports', component: ReportsComponent },
  { path: 'settings', component: SettingsComponent },
  { path: 'guide', component: GuideComponent },
  { path: '**', redirectTo: '' },
];
