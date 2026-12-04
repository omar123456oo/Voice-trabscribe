import { contextBridge, ipcRenderer, type IpcRendererEvent } from 'electron';
import { isIpcChannel, isIpcEvent, type IpcChannel, type IpcEvent } from '@ovi/shared-contracts/allowlist';

// The only API the renderer gets. No ipcRenderer, no Node.js.
const api = {
  invoke(channel: IpcChannel, payload: unknown = {}): Promise<unknown> {
    if (!isIpcChannel(channel)) {
      return Promise.resolve({ ok: false, error: { code: 'FORBIDDEN', message: 'Unknown channel' } });
    }
    return ipcRenderer.invoke(channel, payload);
  },
  on(event: IpcEvent, cb: (payload: unknown) => void): () => void {
    if (!isIpcEvent(event) || typeof cb !== 'function') return () => undefined;
    const listener = (_e: IpcRendererEvent, payload: unknown) => cb(payload);
    ipcRenderer.on(event, listener);
    return () => {
      ipcRenderer.removeListener(event, listener);
    };
  },
  platform: process.platform,
};

contextBridge.exposeInMainWorld('ovi', Object.freeze(api));
