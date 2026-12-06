import { Injectable, InjectionToken, inject } from '@angular/core';
import type { IpcChannel, IpcEvent, IpcRequest, IpcResponse } from '@ovi/shared-contracts';
import type { OviApi } from './ovi-api';

export const OVI_API = new InjectionToken<OviApi | null>('OVI_API', {
  providedIn: 'root',
  factory: () => (typeof window !== 'undefined' && window.ovi ? window.ovi : null),
});

export class IpcError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly data?: Record<string, unknown>,
  ) {
    super(message);
    this.name = 'IpcError';
  }
}

/** Typed access to the preload bridge. Throws IpcError for every failed request. */
@Injectable({ providedIn: 'root' })
export class IpcService {
  private readonly api = inject(OVI_API);

  async invoke<C extends IpcChannel>(channel: C, payload: IpcRequest<C>): Promise<IpcResponse<C>> {
    if (!this.api) throw new IpcError('NO_BRIDGE', 'Desktop bridge is not available');
    const r = await this.api.invoke(channel, payload);
    if (!r.ok) throw new IpcError(r.error.code, r.error.message, r.error.data);
    return r.data;
  }

  on(event: IpcEvent, cb: (payload: unknown) => void): () => void {
    return this.api ? this.api.on(event, cb) : () => undefined;
  }
}
