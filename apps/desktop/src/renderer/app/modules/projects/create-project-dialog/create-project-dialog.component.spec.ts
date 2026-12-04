import { TestBed } from '@angular/core/testing';
import { provideZonelessChangeDetection } from '@angular/core';
import { MatDialogRef } from '@angular/material/dialog';
import { IpcService } from '../../../core/ipc.service';
import { CreateProjectDialogComponent } from './create-project-dialog.component';

async function render() {
  const close = vi.fn();
  const invoke = vi.fn().mockResolvedValue({ id: 'x', name: 'n' });
  TestBed.configureTestingModule({
    imports: [CreateProjectDialogComponent],
    providers: [
      provideZonelessChangeDetection(),
      { provide: MatDialogRef, useValue: { close } },
      { provide: IpcService, useValue: { invoke } },
    ],
  });
  const fixture = TestBed.createComponent(CreateProjectDialogComponent);
  fixture.detectChanges();
  await fixture.whenStable();
  return { fixture, el: fixture.nativeElement as HTMLElement, close, invoke };
}

function type(input: HTMLInputElement, value: string) {
  input.value = value;
  input.dispatchEvent(new Event('input'));
}

describe('CreateProjectDialogComponent', () => {
  it('create dialog disables submit for blank name', async () => {
    const { fixture, el } = await render();
    const submit = el.querySelector<HTMLButtonElement>('[data-testid="create-submit"]')!;
    expect(submit.disabled).toBe(true);
    type(el.querySelector<HTMLInputElement>('[data-testid="project-name"]')!, '   ');
    fixture.detectChanges();
    expect(submit.disabled).toBe(true);
    type(el.querySelector<HTMLInputElement>('[data-testid="project-name"]')!, 'مشروع');
    fixture.detectChanges();
    expect(submit.disabled).toBe(false);
  });

  it('submits trimmed values and closes with the created project', async () => {
    const { fixture, el, invoke, close } = await render();
    type(el.querySelector<HTMLInputElement>('[data-testid="project-name"]')!, '  Alpha ');
    fixture.detectChanges();
    el.querySelector<HTMLButtonElement>('[data-testid="create-submit"]')!.click();
    await fixture.whenStable();
    expect(invoke).toHaveBeenCalledWith('projects:create', { name: 'Alpha' });
    expect(close).toHaveBeenCalledWith({ id: 'x', name: 'n' });
  });
});
