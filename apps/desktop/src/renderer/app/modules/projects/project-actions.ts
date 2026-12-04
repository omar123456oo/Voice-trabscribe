import { MatDialog } from '@angular/material/dialog';
import type { ProjectDto } from '@ovi/shared-contracts';
import { firstValueFrom } from 'rxjs';
import type { TranslationService } from '../../core/i18n/translation.service';
import type { IpcService } from '../../core/ipc.service';
import { ConfirmDialogComponent, type ConfirmData } from '../../shared/confirm-dialog.component';
import { PromptDialogComponent, type PromptData } from '../../shared/prompt-dialog.component';

/** Rename, archive and delete, shared by the project list and the project page. */
export class ProjectActions {
  constructor(
    private readonly dialog: MatDialog,
    private readonly ipc: IpcService,
    private readonly i18n: TranslationService,
  ) {}

  /** Returns the renamed project, or null when cancelled. */
  async rename(p: ProjectDto): Promise<ProjectDto | null> {
    const ref = this.dialog.open<PromptDialogComponent, PromptData, string>(PromptDialogComponent, {
      data: {
        title: this.i18n.t('projects.rename.title'),
        label: this.i18n.t('projects.create.name'),
        value: p.name,
        maxLength: 200,
        submitLabel: this.i18n.t('projects.rename.submit'),
        cancelLabel: this.i18n.t('projects.create.cancel'),
      },
    });
    const name = await firstValueFrom(ref.afterClosed());
    if (!name || name === p.name) return null;
    return this.ipc.invoke('projects:rename', { id: p.id, name });
  }

  async setArchived(p: ProjectDto, archived: boolean): Promise<ProjectDto> {
    return this.ipc.invoke('projects:set-archived', { id: p.id, archived });
  }

  /** Asks for confirmation (showing the project name). True when deleted. */
  async delete(p: ProjectDto): Promise<boolean> {
    const ref = this.dialog.open<ConfirmDialogComponent, ConfirmData, boolean>(ConfirmDialogComponent, {
      data: {
        title: this.i18n.t('projects.delete.title'),
        message: this.i18n.t('projects.delete.message', { name: p.name }),
        confirmLabel: this.i18n.t('projects.delete.confirm'),
        cancelLabel: this.i18n.t('projects.create.cancel'),
        danger: true,
      },
    });
    if (!(await firstValueFrom(ref.afterClosed()))) return false;
    await this.ipc.invoke('projects:delete', { id: p.id });
    return true;
  }
}
