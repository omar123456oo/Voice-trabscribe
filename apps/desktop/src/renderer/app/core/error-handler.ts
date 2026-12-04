import { ErrorHandler, Injectable } from '@angular/core';

/** Last-resort handler: log to the console (captured by Electron logs), never crash the UI. */
@Injectable()
export class AppErrorHandler implements ErrorHandler {
  handleError(error: unknown): void {
    console.error('[renderer] unhandled error', error);
  }
}
