import {
  ApplicationConfig,
  ErrorHandler,
  inject,
  provideAppInitializer,
  provideBrowserGlobalErrorListeners,
  provideZonelessChangeDetection,
} from '@angular/core';
import { provideRouter, withHashLocation } from '@angular/router';
import { AppErrorHandler } from './core/error-handler';
import { TranslationService } from './core/i18n/translation.service';
import { ThemeService } from './core/theme.service';
import { routes } from './app.routes';

export const appConfig: ApplicationConfig = {
  providers: [
    provideBrowserGlobalErrorListeners(),
    provideZonelessChangeDetection(),
    provideRouter(routes, withHashLocation()),
    { provide: ErrorHandler, useClass: AppErrorHandler },
    provideAppInitializer(() => Promise.all([inject(TranslationService).init(), inject(ThemeService).init()]).then(() => undefined)),
  ],
};
