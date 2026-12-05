import { ChangeDetectionStrategy, Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { MatDialog } from '@angular/material/dialog';
import type { ModelDto } from '@ovi/shared-contracts';
import { firstValueFrom } from 'rxjs';
import { EngineStatusService } from '../../core/engine-status.service';
import { describeError } from '../../core/errors';
import { formatBytes, formatDate } from '../../core/format';
import { TranslationService } from '../../core/i18n/translation.service';
import { IpcService } from '../../core/ipc.service';
import { NotificationService } from '../../core/notification.service';
import { ConfirmDialogComponent, type ConfirmData } from '../../shared/confirm-dialog.component';
import { StateMessageComponent } from '../../shared/state-message.component';

/** Installed AI models: list, install from a local package, remove, and a recommendation for what to install next. */
@Component({
  selector: 'ovi-model-manager',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [StateMessageComponent],
  templateUrl: './model-manager.component.html',
  styleUrl: './model-manager.component.scss',
})
export class ModelManagerComponent {
  protected readonly i18n = inject(TranslationService);
  protected readonly engine = inject(EngineStatusService);
  private readonly ipc = inject(IpcService);
  private readonly dialog = inject(MatDialog);
  private readonly notify = inject(NotificationService, { optional: true });

  protected readonly models = signal<ModelDto[] | null>(null);
  protected readonly error = signal('');
  protected readonly recommended = signal<{ modelKey: string; reason: string } | null>(null);
  protected readonly installing = signal(false);
  private readonly locale = computed(() => (this.i18n.lang() === 'ar' ? 'ar' : 'en-GB'));

  protected readonly showRecommendation = computed(() => {
    const rec = this.recommended();
    const list = this.models();
    if (!rec || !list) return false;
    return !list.some((m) => m.name === rec.modelKey && m.status !== 'invalid');
  });

  constructor() {
    effect(() => {
      if (this.engine.status().state !== 'ready') return;
      untracked(() => void this.load());
    });
  }

  async load(): Promise<void> {
    this.error.set('');
    try {
      const [models, recommended] = await Promise.all([this.ipc.invoke('models:list', {}), this.ipc.invoke('models:recommended', {})]);
      this.models.set(models);
      this.recommended.set(recommended);
    } catch (e) {
      this.error.set(describeError(this.i18n, e));
    }
  }

  protected async install(): Promise<void> {
    this.installing.set(true);
    try {
      const picked = await this.ipc.invoke('models:pick-package', {});
      if (!picked) return;
      await this.ipc.invoke('models:install', { token: picked.token });
      this.notify?.success(this.i18n.t('models.installed'));
      await this.load();
    } catch (e) {
      this.notify?.error(describeError(this.i18n, e));
    } finally {
      this.installing.set(false);
    }
  }

  protected async remove(m: ModelDto): Promise<void> {
    const ref = this.dialog.open<ConfirmDialogComponent, ConfirmData, boolean>(ConfirmDialogComponent, {
      data: {
        title: this.i18n.t('models.remove.title'),
        message: this.i18n.t('models.remove.message', { name: m.name }),
        confirmLabel: this.i18n.t('models.remove.confirm'),
        cancelLabel: this.i18n.t('projects.create.cancel'),
        danger: true,
      },
    });
    if (!(await firstValueFrom(ref.afterClosed()))) return;
    try {
      await this.ipc.invoke('models:remove', { id: m.id });
      this.notify?.success(this.i18n.t('models.removed', { name: m.name }));
      await this.load();
    } catch (e) {
      this.notify?.error(describeError(this.i18n, e));
    }
  }

  protected size(bytes: number): string {
    return formatBytes(bytes, this.locale());
  }

  protected date(iso: string): string {
    return formatDate(iso, this.locale());
  }
}
