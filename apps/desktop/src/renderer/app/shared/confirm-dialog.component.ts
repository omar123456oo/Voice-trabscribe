import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { MAT_DIALOG_DATA, MatDialogModule, MatDialogRef } from '@angular/material/dialog';

export interface ConfirmData {
  title: string;
  message: string;
  confirmLabel: string;
  cancelLabel: string;
  danger?: boolean;
}

/** Yes/no dialog. Closes with true when confirmed. */
@Component({
  selector: 'ovi-confirm-dialog',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [MatDialogModule],
  template: `
    <h2 mat-dialog-title>{{ data.title }}</h2>
    <mat-dialog-content><p class="msg" dir="auto" data-testid="confirm-message">{{ data.message }}</p></mat-dialog-content>
    <mat-dialog-actions align="end">
      <button type="button" class="btn btn--quiet" (click)="ref.close(false)" cdkFocusInitial>{{ data.cancelLabel }}</button>
      <button type="button" class="btn" [class.btn--danger-solid]="data.danger" [class.btn--primary]="!data.danger"
        (click)="ref.close(true)" data-testid="confirm-ok">{{ data.confirmLabel }}</button>
    </mat-dialog-actions>
  `,
  styles: `.msg { margin: 0; max-width: 52ch; }`,
})
export class ConfirmDialogComponent {
  protected readonly data = inject<ConfirmData>(MAT_DIALOG_DATA);
  protected readonly ref = inject<MatDialogRef<ConfirmDialogComponent, boolean>>(MatDialogRef);
}
