import type { IpcChannel, IpcEvent, IpcRequest, IpcResponse, IpcResult } from '@ovi/shared-contracts';

export interface OviApi {
  invoke<C extends IpcChannel>(channel: C, payload: IpcRequest<C>): Promise<IpcResult<IpcResponse<C>>>;
  on(event: IpcEvent, cb: (payload: unknown) => void): () => void;
  readonly platform: string;
}

declare global {
  interface Window {
    ovi?: OviApi;
  }
}
