import { Injectable, inject, signal } from '@angular/core';
import { engineStatusSchema, type EngineStatusDto } from '@ovi/shared-contracts';
import { IpcError, IpcService } from './ipc.service';

/** Live AI engine state, kept current by main-process events. */
@Injectable({ providedIn: 'root' })
export class EngineStatusService {
  private readonly ipc = inject(IpcService);
  private readonly state = signal<EngineStatusDto>({ state: 'starting' });
  readonly status = this.state.asReadonly();

  constructor() {
    this.ipc.on('engine:status-changed', (payload) => {
      const parsed = engineStatusSchema.safeParse(payload);
      if (parsed.success) this.state.set(parsed.data);
    });
    void this.refresh();
  }

  async refresh(): Promise<void> {
    try {
      this.state.set(await this.ipc.invoke('system:status', {}));
    } catch (e) {
      this.state.set({ state: 'error', message: e instanceof IpcError ? e.message : String(e) });
    }
  }

  async restart(): Promise<void> {
    this.state.set({ state: 'starting', message: 'Restarting AI engine' });
    try {
      this.state.set(await this.ipc.invoke('system:status', { restart: true }));
    } catch (e) {
      this.state.set({ state: 'error', message: e instanceof IpcError ? e.message : String(e) });
    }
  }
}
