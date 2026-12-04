import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { AbstractControl, FormControl, FormGroup, ReactiveFormsModule, ValidationErrors, Validators } from '@angular/forms';
import { MatDialogModule, MatDialogRef } from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import type { ProjectDto } from '@ovi/shared-contracts';
import { TranslationService } from '../../../core/i18n/translation.service';
import { IpcError, IpcService } from '../../../core/ipc.service';

function notBlank(c: AbstractControl): ValidationErrors | null {
  return typeof c.value === 'string' && c.value.trim().length > 0 ? null : { blank: true };
}

@Component({
  selector: 'ovi-create-project-dialog',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [ReactiveFormsModule, MatDialogModule, MatFormFieldModule, MatInputModule],
  template: `
    <h2 mat-dialog-title>{{ i18n.t('projects.create.title') }}</h2>
    <form [formGroup]="form" (ngSubmit)="submit()">
      <mat-dialog-content>
        <mat-form-field appearance="outline" class="full">
          <mat-label>{{ i18n.t('projects.create.name') }}</mat-label>
          <input matInput formControlName="name" maxlength="200" dir="auto" cdkFocusInitial data-testid="project-name" />
          <mat-hint>{{ i18n.t('projects.create.nameHint') }}</mat-hint>
        </mat-form-field>
        <mat-form-field appearance="outline" class="full">
          <mat-label>{{ i18n.t('projects.create.description') }}</mat-label>
          <textarea matInput formControlName="description" rows="3" maxlength="2000" dir="auto" data-testid="project-description"></textarea>
        </mat-form-field>
        @if (error()) {
          <p class="form-error" role="alert" data-testid="create-error">{{ error() }}</p>
        }
      </mat-dialog-content>
      <mat-dialog-actions align="end">
        <button type="button" class="btn btn--quiet" (click)="ref.close()">{{ i18n.t('projects.create.cancel') }}</button>
        <button type="submit" class="btn btn--primary" [disabled]="form.invalid || saving()" data-testid="create-submit">
          {{ i18n.t('projects.create.submit') }}
        </button>
      </mat-dialog-actions>
    </form>
  `,
  styles: `
    .full { width: 100%; }
    mat-dialog-content { min-width: min(520px, 80vw); display: grid; gap: 8px; }
    .form-error { color: var(--ovi-error); margin: 0; }
  `,
})
export class CreateProjectDialogComponent {
  protected readonly i18n = inject(TranslationService);
  protected readonly ref = inject<MatDialogRef<CreateProjectDialogComponent, ProjectDto>>(MatDialogRef);
  private readonly ipc = inject(IpcService);
  protected readonly saving = signal(false);
  protected readonly error = signal('');

  protected readonly form = new FormGroup({
    name: new FormControl('', { nonNullable: true, validators: [Validators.required, notBlank, Validators.maxLength(200)] }),
    description: new FormControl('', { nonNullable: true, validators: [Validators.maxLength(2000)] }),
  });

  async submit(): Promise<void> {
    if (this.form.invalid || this.saving()) return;
    this.saving.set(true);
    this.error.set('');
    const name = this.form.controls.name.value.trim();
    const description = this.form.controls.description.value.trim();
    try {
      const project = await this.ipc.invoke('projects:create', description ? { name, description } : { name });
      this.ref.close(project);
    } catch (e) {
      const message = e instanceof IpcError ? e.message : String(e);
      this.error.set(this.i18n.t('projects.create.failed', { message }));
    } finally {
      this.saving.set(false);
    }
  }
}
