import { ChangeDetectionStrategy, Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import type { SpeakerDto, SpeakerRole, SpeakerRoleAssignmentDto } from '@ovi/shared-contracts';
import { describeError } from '../../core/errors';
import { TranslationService } from '../../core/i18n/translation.service';
import { IpcService } from '../../core/ipc.service';
import { NotificationService } from '../../core/notification.service';

export const SPEAKER_ROLES: SpeakerRole[] = ['pilot', 'gci', 'unknown', 'other'];

/** Display name, falling back to "Speaker N" from the diarizer's label. */
export function speakerName(sp: SpeakerDto, fallback: (n: string) => string): string {
  const name = sp.displayName?.trim();
  if (name) return name;
  return fallback(/^\d+$/.test(sp.label) ? String(Number(sp.label) + 1) : sp.label);
}

/**
 * Speakers of one recording: rename, merge, AI role suggestions (always shown as unconfirmed until
 * the user confirms) and user role choices. Merged-away speakers stay listed with a note when their
 * confirmed role differs from the speaker they were merged into.
 */
@Component({
  selector: 'ovi-speakers-panel',
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './speakers-panel.component.html',
  styleUrl: './speakers-panel.component.scss',
})
export class SpeakersPanelComponent {
  protected readonly i18n = inject(TranslationService);
  private readonly ipc = inject(IpcService);
  private readonly notify = inject(NotificationService, { optional: true });

  readonly recordingId = input.required<string>();
  readonly refreshKey = input<string>('');
  readonly readOnly = input<boolean>(false);
  /** Emitted after any change that affects which speaker a segment belongs to or a speaker's name. */
  readonly changed = output<void>();

  protected readonly speakers = signal<SpeakerDto[] | null>(null);
  protected readonly roles = signal<SpeakerRoleAssignmentDto[]>([]);
  protected readonly error = signal('');
  protected readonly busy = signal(false);
  protected readonly roleOptions = SPEAKER_ROLES;

  protected readonly active = computed(() => (this.speakers() ?? []).filter((s) => !s.isMergedInto));
  protected readonly merged = computed(() => (this.speakers() ?? []).filter((s) => !!s.isMergedInto));

  constructor() {
    effect(() => {
      const id = this.recordingId();
      this.refreshKey();
      untracked(() => void this.load(id));
    });
  }

  async load(recordingId = this.recordingId()): Promise<void> {
    this.error.set('');
    try {
      const [speakers, roles] = await Promise.all([
        this.ipc.invoke('speakers:list', { recordingId }),
        this.ipc.invoke('speaker-roles:list', { recordingId }),
      ]);
      if (this.recordingId() !== recordingId) return;
      this.speakers.set(speakers);
      this.roles.set(roles);
    } catch (e) {
      this.error.set(describeError(this.i18n, e));
    }
  }

  protected name(sp: SpeakerDto): string {
    return speakerName(sp, (n) => this.i18n.t('speakers.defaultName', { n }));
  }

  /** The speaker's current role: the newest assignment (user choices and confirmations included). */
  protected role(sp: SpeakerDto): SpeakerRoleAssignmentDto | null {
    const mine = this.roles().filter((r) => r.speakerId === sp.id);
    if (!mine.length) return null;
    return [...mine].sort((a, b) => a.createdAt.localeCompare(b.createdAt)).at(-1)!;
  }

  protected roleLabel(a: SpeakerRoleAssignmentDto): string {
    return a.role === 'other' && a.customRole ? a.customRole : this.i18n.t(`speakers.role.${a.role}`);
  }

  protected target(sp: SpeakerDto): SpeakerDto | null {
    return (this.speakers() ?? []).find((s) => s.id === sp.isMergedInto) ?? null;
  }

  /** Review Focus 3: a merged-away speaker whose confirmed role differs from its merge target's. */
  protected roleConflict(sp: SpeakerDto): boolean {
    const mine = this.role(sp);
    const target = this.target(sp);
    if (!mine?.isConfirmed || !target) return false;
    const theirs = this.role(target);
    return !theirs || theirs.role !== mine.role || theirs.customRole !== mine.customRole;
  }

  protected async rename(sp: SpeakerDto, value: string): Promise<void> {
    const next = value.trim() || null;
    if (next === (sp.displayName ?? null)) return;
    await this.run(async () => {
      const updated = await this.ipc.invoke('speakers:rename', { id: sp.id, displayName: next });
      this.speakers.set((this.speakers() ?? []).map((s) => (s.id === updated.id ? updated : s)));
      this.changed.emit();
    });
  }

  protected async merge(source: SpeakerDto, targetId: string): Promise<void> {
    if (!targetId || targetId === source.id) return;
    await this.run(async () => {
      await this.ipc.invoke('speakers:merge', { sourceId: source.id, targetId });
      await this.load();
      this.changed.emit();
    });
  }

  protected async suggest(): Promise<void> {
    await this.run(async () => {
      await this.ipc.invoke('speaker-roles:suggest', { recordingId: this.recordingId() });
      await this.load();
    });
  }

  protected async confirm(a: SpeakerRoleAssignmentDto): Promise<void> {
    await this.run(async () => {
      const updated = await this.ipc.invoke('speaker-roles:confirm', { assignmentId: a.id });
      this.roles.set(this.roles().map((r) => (r.id === updated.id ? updated : r)));
    });
  }

  protected async setRole(sp: SpeakerDto, role: string): Promise<void> {
    if (!(SPEAKER_ROLES as string[]).includes(role)) return;
    await this.run(async () => {
      const created = await this.ipc.invoke('speaker-roles:set', { speakerId: sp.id, role: role as SpeakerRole });
      this.roles.set([...this.roles(), created]);
    });
  }

  private async run(fn: () => Promise<void>): Promise<void> {
    if (this.readOnly()) return;
    this.busy.set(true);
    try {
      await fn();
    } catch (e) {
      this.notify?.error(describeError(this.i18n, e));
    } finally {
      this.busy.set(false);
    }
  }
}
