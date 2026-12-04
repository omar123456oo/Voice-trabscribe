import { TestBed } from '@angular/core/testing';
import { provideZonelessChangeDetection } from '@angular/core';
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog';
import { PromptDialogComponent } from './prompt-dialog.component';

describe('PromptDialogComponent', () => {
  it('enables submit as soon as the text changes and returns the trimmed text', async () => {
    const close = vi.fn();
    TestBed.configureTestingModule({
      imports: [PromptDialogComponent],
      providers: [
        provideZonelessChangeDetection(),
        { provide: MatDialogRef, useValue: { close } },
        { provide: MAT_DIALOG_DATA, useValue: { title: 'T', label: 'L', value: '', maxLength: 10, submitLabel: 'OK', cancelLabel: 'C' } },
      ],
    });
    const fixture = TestBed.createComponent(PromptDialogComponent);
    await fixture.whenStable();
    const el = fixture.nativeElement as HTMLElement;
    const input = el.querySelector('[data-testid="prompt-input"]') as HTMLInputElement;
    const submit = el.querySelector('[data-testid="prompt-submit"]') as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    input.value = '  جديد ';
    input.dispatchEvent(new Event('input'));
    await fixture.whenStable();
    expect(submit.disabled).toBe(false);
    submit.click();
    expect(close).toHaveBeenCalledWith('جديد');
    input.value = 'x'.repeat(11);
    input.dispatchEvent(new Event('input'));
    await fixture.whenStable();
    expect(submit.disabled).toBe(true);
  });
});
