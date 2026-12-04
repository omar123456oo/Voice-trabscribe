import { TestBed } from '@angular/core/testing';
import { provideZonelessChangeDetection, signal } from '@angular/core';
import { provideRouter } from '@angular/router';
import type { EngineStatusDto } from '@ovi/shared-contracts';
import { AUDIO_BACKEND, type AudioBackend, type AudioInput } from '../../../core/audio/audio-backend';
import { EngineStatusService } from '../../../core/engine-status.service';
import { IpcService } from '../../../core/ipc.service';
import { LiveRecordingComponent } from './live-recording.component';

const project = {
  id: '3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11',
  name: 'Ops',
  description: null,
  status: 'active',
  createdAt: '2026-12-04T00:00:00Z',
  updatedAt: '2026-12-04T00:00:00Z',
};

async function render(inputs: AudioInput[]) {
  const backend: AudioBackend = {
    listInputs: async () => inputs,
    onDeviceChange: () => () => undefined,
    open: async () => ({ sampleRate: 48000, close: async () => undefined }),
  };
  TestBed.configureTestingModule({
    imports: [LiveRecordingComponent],
    providers: [
      provideZonelessChangeDetection(),
      provideRouter([]),
      { provide: IpcService, useValue: { invoke: vi.fn(async () => [project]), on: () => () => undefined } },
      { provide: EngineStatusService, useValue: { status: signal<EngineStatusDto>({ state: 'ready' }) } },
      { provide: AUDIO_BACKEND, useValue: backend },
    ],
  });
  const fixture = TestBed.createComponent(LiveRecordingComponent);
  for (let i = 0; i < 3; i++) {
    await fixture.whenStable();
    fixture.detectChanges();
  }
  return fixture.nativeElement as HTMLElement;
}

describe('LiveRecordingComponent', () => {
  it('shows device-missing state when no audioinput devices', async () => {
    const el = await render([]);
    expect(el.querySelector('[data-testid="no-device"]')).not.toBeNull();
    expect((el.querySelector('[data-testid="start"]') as HTMLButtonElement).disabled).toBe(true);
  });

  it('enables recording when a project and a microphone exist', async () => {
    const el = await render([{ deviceId: 'm1', label: 'USB mic' }]);
    expect(el.querySelector('[data-testid="no-device"]')).toBeNull();
    expect((el.querySelector('[data-testid="start"]') as HTMLButtonElement).disabled).toBe(false);
    expect((el.querySelector('[data-testid="live-transcription"] input') as HTMLInputElement).disabled).toBe(true);
    expect(el.querySelector('[data-testid="recorder-clock"]')!.textContent!.trim()).toBe('0:00');
  });
});
