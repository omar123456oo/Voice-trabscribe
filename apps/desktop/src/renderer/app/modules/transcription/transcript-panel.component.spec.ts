import { TestBed } from '@angular/core/testing';
import { provideZonelessChangeDetection } from '@angular/core';
import type { TranscriptSegmentDto } from '@ovi/shared-contracts';
import { IpcService } from '../../core/ipc.service';
import { TranscriptPanelComponent } from './transcript-panel.component';

const RECORDING_ID = 'a1a1a1a1-aaaa-4aaa-8aaa-aaaaaaaaaaaa';

function seg(over: Partial<TranscriptSegmentDto>): TranscriptSegmentDto {
  return {
    id: 's0',
    recordingId: RECORDING_ID,
    speakerId: null,
    seq: 0,
    startMs: 0,
    endMs: 1000,
    originalText: 'original',
    editedText: null,
    language: 'en',
    confidence: 0.9,
    isOverlap: false,
    isUserModified: false,
    updatedAt: '2026-12-04T00:00:00Z',
    ...over,
  };
}

const SEG_1 = seg({ id: 's1', seq: 0, startMs: 0, endMs: 1000, originalText: 'Hello', isUserModified: false });
const SEG_2 = seg({ id: 's2', seq: 1, startMs: 1000, endMs: 2000, originalText: 'World', editedText: 'Edited world', isUserModified: true });

async function render(segments: TranscriptSegmentDto[] = [SEG_1, SEG_2], currentTimeMs = 0) {
  const invoke = vi.fn(async (ch: string, p?: unknown) => {
    if (ch === 'transcripts:list') return segments;
    if (ch === 'transcripts:update-segment') {
      const req = p as { id: string; editedText: string };
      return seg({ id: req.id, editedText: req.editedText, isUserModified: true });
    }
    if (ch === 'transcripts:reset-segment') {
      const req = p as { id: string };
      return seg({ id: req.id, editedText: null, isUserModified: false });
    }
    throw new Error(ch);
  });
  TestBed.configureTestingModule({
    imports: [TranscriptPanelComponent],
    providers: [provideZonelessChangeDetection(), { provide: IpcService, useValue: { invoke, on: () => () => undefined } }],
  });
  const fixture = TestBed.createComponent(TranscriptPanelComponent);
  fixture.componentRef.setInput('recordingId', RECORDING_ID);
  fixture.componentRef.setInput('currentTimeMs', currentTimeMs);
  const settle = async () => {
    for (let i = 0; i < 3; i++) {
      await fixture.whenStable();
      fixture.detectChanges();
    }
  };
  await settle();
  return { fixture, el: fixture.nativeElement as HTMLElement, invoke, settle };
}

describe('TranscriptPanelComponent', () => {
  it('renders segments in seq order, preferring editedText over originalText', async () => {
    const { el } = await render();
    const rows = Array.from(el.querySelectorAll('[data-testid="segment-text"]')) as HTMLTextAreaElement[];
    expect(rows.map((r) => r.value)).toEqual(['Hello', 'Edited world']);
  });

  it('clicking a segment emits seekTo with its startMs', async () => {
    const { fixture, el } = await render();
    const seekTo = vi.fn();
    fixture.componentInstance.seekTo.subscribe(seekTo);
    (el.querySelector('[data-segment="s2"]') as HTMLElement).click();
    expect(seekTo).toHaveBeenCalledWith(1000);
  });

  it('editing text and blurring commits only when text changed', async () => {
    const { el, invoke, settle } = await render();
    const textarea = el.querySelector('[data-testid="segment-text"][data-segment="s1"]') as HTMLTextAreaElement;

    // blur without changing text: no RPC call
    textarea.dispatchEvent(new Event('blur'));
    await settle();
    expect(invoke.mock.calls.some((c) => c[0] === 'transcripts:update-segment')).toBe(false);

    // change text then blur: commits
    textarea.value = 'Hello there';
    textarea.dispatchEvent(new Event('input'));
    textarea.dispatchEvent(new Event('blur'));
    await settle();
    expect(invoke).toHaveBeenCalledWith('transcripts:update-segment', { id: 's1', editedText: 'Hello there' });
  });

  it('shows a revert button only for user-modified segments, which calls reset-segment', async () => {
    const { el, invoke, settle } = await render();
    expect(el.querySelector('[data-testid="segment-revert"][data-segment="s1"]')).toBeNull();
    const revertBtn = el.querySelector('[data-testid="segment-revert"][data-segment="s2"]') as HTMLButtonElement;
    expect(revertBtn).not.toBeNull();
    revertBtn.click();
    await settle();
    expect(invoke).toHaveBeenCalledWith('transcripts:reset-segment', { id: 's2' });
  });

  it('reloads when refreshKey changes even though recordingId stays the same (I6)', async () => {
    const { fixture, el, invoke, settle } = await render();
    expect(invoke.mock.calls.filter((c) => c[0] === 'transcripts:list')).toHaveLength(1);

    fixture.componentRef.setInput('refreshKey', 'job-1');
    await settle();
    expect(invoke.mock.calls.filter((c) => c[0] === 'transcripts:list')).toHaveLength(2);

    // same refreshKey again: no extra reload (effect should not fire redundantly)
    fixture.componentRef.setInput('refreshKey', 'job-1');
    await settle();
    expect(invoke.mock.calls.filter((c) => c[0] === 'transcripts:list')).toHaveLength(2);
    void el;
  });

  it('is read-only while a transcribe job for the recording is running: no edit/revert RPCs, textarea readOnly', async () => {
    const { el, invoke, settle, fixture } = await render();
    fixture.componentRef.setInput('readOnly', true);
    await settle();

    const textarea = el.querySelector('[data-testid="segment-text"][data-segment="s1"]') as HTMLTextAreaElement;
    expect(textarea.readOnly).toBe(true);
    expect(el.querySelector('[data-testid="segment-revert"][data-segment="s2"]')).toBeNull();

    textarea.value = 'should not commit';
    textarea.dispatchEvent(new Event('input'));
    textarea.dispatchEvent(new Event('blur'));
    await settle();
    expect(invoke.mock.calls.some((c) => c[0] === 'transcripts:update-segment')).toBe(false);
  });

  it('marks the segment containing the current time as active', async () => {
    const { el, fixture, settle } = await render(undefined, 1500);
    await settle();
    expect(el.querySelector('[data-segment="s2"]')?.classList.contains('active')).toBe(true);
    expect(el.querySelector('[data-segment="s1"]')?.classList.contains('active')).toBe(false);

    fixture.componentRef.setInput('currentTimeMs', 200);
    await settle();
    expect(el.querySelector('[data-segment="s1"]')?.classList.contains('active')).toBe(true);
    expect(el.querySelector('[data-segment="s2"]')?.classList.contains('active')).toBe(false);
  });
});
