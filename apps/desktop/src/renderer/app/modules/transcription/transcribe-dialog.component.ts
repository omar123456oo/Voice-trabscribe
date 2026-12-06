import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { FormControl, FormGroup, ReactiveFormsModule, Validators } from '@angular/forms';
import { MAT_DIALOG_DATA, MatDialogModule, MatDialogRef } from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatSelectModule } from '@angular/material/select';
import type { ModelDto } from '@ovi/shared-contracts';

export interface TranscribeLanguageOption {
  value: 'ar' | 'en' | 'auto';
  label: string;
}

export interface TranscribeData {
  title: string;
  models: ModelDto[];
  modelLabel: string;
  languageLabel: string;
  languages: TranscribeLanguageOption[];
  vocabularyLabel: string;
  submitLabel: string;
  cancelLabel: string;
}

export interface TranscribeResult {
  modelId: string;
  language: 'ar' | 'en' | 'auto';
  vocabularyPrompt?: string;
}

/** Model / language / vocabulary-prompt picker shown before starting a transcription job. */
@Component({
  selector: 'ovi-transcribe-dialog',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [ReactiveFormsModule, MatDialogModule, MatFormFieldModule, MatInputModule, MatSelectModule],
  template: `
    <h2 mat-dialog-title>{{ data.title }}</h2>
    <form [formGroup]="form" (ngSubmit)="submit()">
      <mat-dialog-content>
        <mat-form-field appearance="outline" class="full">
          <mat-label>{{ data.modelLabel }}</mat-label>
          <mat-select formControlName="modelId" cdkFocusInitial data-testid="transcribe-model">
            @for (m of data.models; track m.id) {
              <mat-option [value]="m.id">{{ m.name }} ({{ m.version }})</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline" class="full">
          <mat-label>{{ data.languageLabel }}</mat-label>
          <mat-select formControlName="language" data-testid="transcribe-language">
            @for (l of data.languages; track l.value) {
              <mat-option [value]="l.value">{{ l.label }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline" class="full">
          <mat-label>{{ data.vocabularyLabel }}</mat-label>
          <textarea matInput formControlName="vocabularyPrompt" rows="3" dir="auto" data-testid="transcribe-vocabulary"></textarea>
        </mat-form-field>
      </mat-dialog-content>
      <mat-dialog-actions align="end">
        <button type="button" class="btn btn--quiet" (click)="ref.close()">{{ data.cancelLabel }}</button>
        <button type="submit" class="btn btn--primary" [disabled]="!valid()" data-testid="transcribe-submit">{{ data.submitLabel }}</button>
      </mat-dialog-actions>
    </form>
  `,
  styles: `.full { width: 100%; } mat-dialog-content { min-width: min(480px, 80vw); }`,
})
export class TranscribeDialogComponent {
  protected readonly data = inject<TranscribeData>(MAT_DIALOG_DATA);
  protected readonly ref = inject<MatDialogRef<TranscribeDialogComponent, TranscribeResult>>(MatDialogRef);

  protected readonly modelId = new FormControl<string | null>(this.data.models[0]?.id ?? null, {
    validators: [Validators.required],
  });
  protected readonly language = new FormControl<'ar' | 'en' | 'auto'>(this.data.languages[0]?.value ?? 'auto', {
    nonNullable: true,
  });
  protected readonly vocabularyPrompt = new FormControl('', { nonNullable: true });
  protected readonly form = new FormGroup({
    modelId: this.modelId,
    language: this.language,
    vocabularyPrompt: this.vocabularyPrompt,
  });

  private readonly modelValue = toSignal(this.modelId.valueChanges, { initialValue: this.modelId.value });
  protected readonly valid = computed(() => !!this.modelValue());

  protected submit(): void {
    if (!this.valid()) return;
    const prompt = this.vocabularyPrompt.value.trim();
    this.ref.close({
      modelId: this.modelId.value!,
      language: this.language.value,
      vocabularyPrompt: prompt ? prompt : undefined,
    });
  }
}
