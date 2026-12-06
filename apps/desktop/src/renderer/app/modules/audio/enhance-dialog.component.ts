import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { MAT_DIALOG_DATA, MatDialogModule, MatDialogRef } from '@angular/material/dialog';

export type EnhanceIntensity = 'low' | 'medium' | 'high';

export interface EnhanceData {
  title: string;
  text: string;
  options: { value: EnhanceIntensity; label: string }[];
  submitLabel: string;
  cancelLabel: string;
}

/** Noise-suppression intensity picker. The original audio is never changed; a separate enhanced copy is made. */
@Component({
  selector: 'ovi-enhance-dialog',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [MatDialogModule],
  template: `
    <h2 mat-dialog-title>{{ data.title }}</h2>
    <mat-dialog-content>
      <p class="text">{{ data.text }}</p>
      <div class="options" role="radiogroup">
        @for (o of data.options; track o.value) {
          <label class="option">
            <input type="radio" name="intensity" [value]="o.value" [checked]="choice() === o.value" (change)="choice.set(o.value)"
              [attr.data-testid]="'intensity-' + o.value" />
            {{ o.label }}
          </label>
        }
      </div>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button type="button" class="btn btn--quiet" (click)="ref.close()">{{ data.cancelLabel }}</button>
      <button type="button" class="btn btn--primary" (click)="ref.close(choice())" data-testid="enhance-submit">{{ data.submitLabel }}</button>
    </mat-dialog-actions>
  `,
  styles: `.text { color: var(--ovi-muted); max-width: 52ch; } .options { display: flex; flex-direction: column; gap: 8px; } .option { display: flex; gap: 8px; align-items: center; }`,
})
export class EnhanceDialogComponent {
  protected readonly data = inject<EnhanceData>(MAT_DIALOG_DATA);
  protected readonly ref = inject<MatDialogRef<EnhanceDialogComponent, EnhanceIntensity>>(MatDialogRef);
  protected readonly choice = signal<EnhanceIntensity>('medium');
}
