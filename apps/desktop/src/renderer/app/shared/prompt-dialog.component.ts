import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { FormControl, ReactiveFormsModule, Validators } from '@angular/forms';
import { MAT_DIALOG_DATA, MatDialogModule, MatDialogRef } from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';

export interface PromptData {
  title: string;
  label: string;
  value: string;
  maxLength: number;
  submitLabel: string;
  cancelLabel: string;
}

/** One-field text dialog. Closes with the trimmed text, or undefined when cancelled. */
@Component({
  selector: 'ovi-prompt-dialog',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [ReactiveFormsModule, MatDialogModule, MatFormFieldModule, MatInputModule],
  template: `
    <h2 mat-dialog-title>{{ data.title }}</h2>
    <form (ngSubmit)="submit()">
      <mat-dialog-content>
        <mat-form-field appearance="outline" class="full">
          <mat-label>{{ data.label }}</mat-label>
          <input matInput [formControl]="text" [maxlength]="data.maxLength" dir="auto" cdkFocusInitial data-testid="prompt-input" />
        </mat-form-field>
      </mat-dialog-content>
      <mat-dialog-actions align="end">
        <button type="button" class="btn btn--quiet" (click)="ref.close()">{{ data.cancelLabel }}</button>
        <button type="submit" class="btn btn--primary" [disabled]="!valid()" data-testid="prompt-submit">{{ data.submitLabel }}</button>
      </mat-dialog-actions>
    </form>
  `,
  styles: `.full { width: 100%; } mat-dialog-content { min-width: min(480px, 80vw); }`,
})
export class PromptDialogComponent {
  protected readonly data = inject<PromptData>(MAT_DIALOG_DATA);
  protected readonly ref = inject<MatDialogRef<PromptDialogComponent, string>>(MatDialogRef);
  protected readonly text = new FormControl(this.data.value, { nonNullable: true, validators: [Validators.required] });

  protected valid(): boolean {
    const v = this.text.value.trim();
    return v.length > 0 && v.length <= this.data.maxLength;
  }

  protected submit(): void {
    if (this.valid()) this.ref.close(this.text.value.trim());
  }
}
