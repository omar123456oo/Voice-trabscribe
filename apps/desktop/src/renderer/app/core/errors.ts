import { IpcError } from './ipc.service';
import type { TranslationService } from './i18n/translation.service';

/** Translated text for an engine error code, falling back to the engine's own message. */
export function errorText(i18n: TranslationService, code: string | undefined, fallback: string): string {
  if (!code) return fallback;
  const key = `errors.${code}`;
  const text = i18n.t(key);
  return text === key ? fallback : text;
}

export function describeError(i18n: TranslationService, e: unknown): string {
  if (e instanceof IpcError) return errorText(i18n, e.code, e.message);
  return e instanceof Error ? e.message : String(e);
}
