import type { ChildProcessWithoutNullStreams } from 'node:child_process';
import { createInterface } from 'node:readline';

/** Error from the engine or from the transport. appCode is a stable string for the UI. */
export class EngineRpcError extends Error {
  constructor(
    readonly rpcCode: number,
    message: string,
    readonly appCode: string = mapRpcCode(rpcCode),
    readonly data?: Record<string, unknown>,
  ) {
    super(message);
    this.name = 'EngineRpcError';
  }
}

function mapRpcCode(code: number): string {
  switch (code) {
    case -32602:
      return 'INVALID_INPUT';
    case -32601:
      return 'NOT_SUPPORTED';
    default:
      return 'ENGINE_ERROR';
  }
}

interface Pending {
  resolve: (v: unknown) => void;
  reject: (e: Error) => void;
  timer: NodeJS.Timeout;
}

export interface EngineClientOptions {
  timeoutMs?: number;
  onProtocolNoise?: (line: string) => void;
}

type ChildLike = Pick<ChildProcessWithoutNullStreams, 'stdin' | 'stdout' | 'once'>;

/** JSON-RPC 2.0 client over a child process's stdin/stdout (one JSON object per line). */
export class EngineClient {
  private nextId = 1;
  private readonly pending = new Map<number, Pending>();
  private readonly listeners: ((method: string, params: unknown) => void)[] = [];
  private disposed = false;
  private readonly timeoutMs: number;

  constructor(
    private readonly child: ChildLike,
    private readonly opts: EngineClientOptions = {},
  ) {
    this.timeoutMs = opts.timeoutMs ?? 30_000;
    child.stdout.setEncoding('utf8');
    const rl = createInterface({ input: child.stdout, crlfDelay: Infinity });
    rl.on('line', (line) => this.onLine(line));
    child.once('exit', () => this.dispose('engine exited'));
    child.stdin.on('error', () => this.dispose('engine stdin closed'));
  }

  onNotification(cb: (method: string, params: unknown) => void): void {
    this.listeners.push(cb);
  }

  call<T = unknown>(method: string, params: unknown = {}, opts: { timeoutMs?: number } = {}): Promise<T> {
    if (this.disposed) {
      return Promise.reject(new EngineRpcError(-32001, 'AI engine is not running', 'ENGINE_UNAVAILABLE'));
    }
    const id = this.nextId++;
    const timeoutMs = opts.timeoutMs ?? this.timeoutMs;
    return new Promise<T>((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new EngineRpcError(-32002, `AI engine did not answer ${method} in time`, 'ENGINE_TIMEOUT'));
      }, timeoutMs);
      this.pending.set(id, { resolve: resolve as (v: unknown) => void, reject, timer });
      const frame = JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n';
      this.child.stdin.write(frame, 'utf8', (err) => {
        if (err) this.failPending(id, err.message);
      });
    });
  }

  /** Reject every pending call; later calls reject immediately. */
  dispose(reason: string): void {
    if (this.disposed) return;
    this.disposed = true;
    for (const id of [...this.pending.keys()]) this.failPending(id, reason);
  }

  private failPending(id: number, reason: string): void {
    const p = this.pending.get(id);
    if (!p) return;
    clearTimeout(p.timer);
    this.pending.delete(id);
    p.reject(new EngineRpcError(-32001, `AI engine unavailable: ${reason}`, 'ENGINE_UNAVAILABLE'));
  }

  private onLine(raw: string): void {
    const line = raw.trim();
    if (!line) return;
    let msg: {
      id?: number;
      method?: string;
      params?: unknown;
      result?: unknown;
      error?: { code: number; message: string; data?: { code?: string; data?: Record<string, unknown> } };
    };
    try {
      msg = JSON.parse(line);
    } catch {
      this.opts.onProtocolNoise?.(line);
      return;
    }
    if (typeof msg !== 'object' || msg === null) {
      this.opts.onProtocolNoise?.(line);
      return;
    }
    if (msg.method !== undefined && msg.id === undefined) {
      for (const l of this.listeners) l(msg.method, msg.params);
      return;
    }
    const p = typeof msg.id === 'number' ? this.pending.get(msg.id) : undefined;
    if (!p) return;
    clearTimeout(p.timer);
    this.pending.delete(msg.id as number);
    if (msg.error) {
      p.reject(
        new EngineRpcError(
          msg.error.code,
          msg.error.message,
          msg.error.data?.code ?? mapRpcCode(msg.error.code),
          msg.error.data?.data,
        ),
      );
    } else {
      p.resolve(msg.result);
    }
  }
}
