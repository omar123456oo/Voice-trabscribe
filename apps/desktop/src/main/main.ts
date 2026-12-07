import { readFile } from 'node:fs/promises';
import { mkdirSync } from 'node:fs';
import { extname, join, resolve } from 'node:path';
import { app, BrowserWindow, ipcMain, Menu, protocol, session } from 'electron';
import log from 'electron-log/main';
import type { EngineStatusDto } from '@ovi/shared-contracts';
import { EngineProcess, resolveEnginePaths, resolveFfmpegDir } from './engine/engine-process';
import { bundledModelsDir, installBundledModels } from './bundled-models';
import {
  pickAudioFiles,
  pickBackupDestination,
  pickBackupFile,
  pickModelPackage,
  pickReportDestination,
  pickReportLogo,
} from './dialogs';
import { engineEventForwarder, registerIpc } from './ipc/register-ipc';
import { createMediaHandler, MEDIA_SCHEME, type MediaVariant } from './media-protocol';
import { PathTokenStore } from './path-tokens';
import { APP_ORIGIN, applySecurity, CSP, resolveAppFile } from './security';

const MIME: Record<string, string> = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.ico': 'image/x-icon',
  '.woff2': 'font/woff2',
  '.woff': 'font/woff',
  '.ttf': 'font/ttf',
};

// ---- data directories (must be decided before 'ready') ----
const dataDir = process.env.OVI_DATA_DIR ? resolve(process.env.OVI_DATA_DIR) : app.getPath('userData');
if (process.env.OVI_DATA_DIR) app.setPath('userData', join(dataDir, 'electron-profile'));
const logDir = join(dataDir, 'logs');
mkdirSync(logDir, { recursive: true });

log.transports.file.resolvePathFn = () => join(logDir, 'main.log');
log.transports.file.maxSize = 10 * 1024 * 1024;
log.transports.console.level = app.isPackaged ? false : 'info';
log.errorHandler.startCatching({ showDialog: false });

protocol.registerSchemesAsPrivileged([
  { scheme: 'app', privileges: { standard: true, secure: true, supportFetchAPI: true, stream: true } },
  { scheme: MEDIA_SCHEME, privileges: { standard: true, secure: true, supportFetchAPI: true, stream: true } },
]);

// A second launch must not start a second engine on the same database: it hands focus to
// the first instance and exits.
const gotSingleInstanceLock = app.requestSingleInstanceLock();
if (!gotSingleInstanceLock) {
  app.quit();
}

const rendererRoot = join(app.getAppPath(), 'dist', 'renderer', 'browser');
const preloadPath = join(app.getAppPath(), 'dist', 'preload', 'preload.js');

const enginePaths = resolveEnginePaths(app.isPackaged, process.env, {
  platform: process.platform,
  appRoot: app.getAppPath(),
  resourcesPath: process.resourcesPath,
});

const platformInfo = { platform: process.platform, appRoot: app.getAppPath(), resourcesPath: process.resourcesPath };
const engine = new EngineProcess({
  ...enginePaths,
  dataDir,
  logDir,
  env: { OVI_FFMPEG_DIR: resolveFfmpegDir(app.isPackaged, process.env, platformInfo) },
  onLog: (level, message) => log[level](`[engine] ${message}`),
});

let mainWindow: BrowserWindow | null = null;

function broadcastStatus(status: EngineStatusDto): void {
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send('engine:status-changed', status);
}

function registerAppProtocol(): void {
  protocol.handle('app', async (request) => {
    const file = resolveAppFile(rendererRoot, request.url);
    if (!file) return new Response('Not found', { status: 404 });
    try {
      const body = await readFile(file);
      return new Response(body, {
        headers: {
          'Content-Type': MIME[extname(file).toLowerCase()] ?? 'application/octet-stream',
          'Content-Security-Policy': CSP,
          'X-Content-Type-Options': 'nosniff',
        },
      });
    } catch {
      return new Response('Not found', { status: 404 });
    }
  });
}

function registerMediaProtocol(): void {
  const lookup = async (id: string, variant: MediaVariant): Promise<string> => {
    if (engine.status().state !== 'ready') throw new Error('engine not ready');
    const r = await engine.client().call<{ path?: unknown }>('recordings.path', { id, variant });
    if (typeof r?.path !== 'string') throw new Error('bad path');
    return r.path;
  };
  protocol.handle(MEDIA_SCHEME, createMediaHandler(dataDir, lookup));
}

function createWindow(): void {
  // Development/automation only: keep the window off screen (screenshots still render). Ignored when packaged.
  const hidden = !app.isPackaged && process.env.OVI_HIDE_WINDOW === '1';
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1100,
    minHeight: 700,
    show: false,
    title: 'Offline AI Voice Intelligence',
    backgroundColor: '#0f172a',
    webPreferences: {
      preload: preloadPath,
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      spellcheck: false,
      backgroundThrottling: !hidden,
      offscreen: hidden,
      devTools: !app.isPackaged || process.env.OVI_DEVTOOLS === '1',
    },
  });
  applySecurity(session.defaultSession, mainWindow, (m) => log.warn(m));
  if (!hidden) mainWindow.once('ready-to-show', () => mainWindow?.show());
  else {
    // Keep the off-screen page producing frames (animations, layout checks, screenshots).
    mainWindow.webContents.on('paint', () => undefined);
    mainWindow.webContents.setFrameRate(30);
    mainWindow.webContents.startPainting();
  }
  mainWindow.on('closed', () => (mainWindow = null));
  if (process.env.OVI_DEVTOOLS === '1') mainWindow.webContents.openDevTools({ mode: 'detach' });
  void mainWindow.loadURL(`${APP_ORIGIN}/index.html`);
}

app.on('web-contents-created', (_e, contents) => {
  contents.on('will-attach-webview', (event) => event.preventDefault());
});

app.on('second-instance', () => {
  if (mainWindow) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
  }
});

app.whenReady().then(async () => {
  if (!gotSingleInstanceLock) return;
  Menu.setApplicationMenu(null);
  registerAppProtocol();
  registerMediaProtocol();
  const logIpc = (level: 'warn' | 'error', m: string) => log[level](m);
  registerIpc(ipcMain, engine, logIpc, {
    pickFiles: () => pickAudioFiles(mainWindow),
    tokens: new PathTokenStore(),
    pickBackupDestination: (name) => pickBackupDestination(mainWindow, name),
    pickReportDestination: (name) => pickReportDestination(mainWindow, name),
    pickBackupFile: () => pickBackupFile(mainWindow),
    pickReportLogo: () => pickReportLogo(mainWindow),
    pickModelPackage: () => pickModelPackage(mainWindow),
  });
  engine.on(
    'notification',
    engineEventForwarder((channel, payload) => {
      if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send(channel, payload);
    }, logIpc),
  );
  const modelsDir = bundledModelsDir(process.env, process.execPath);
  let bundledChecked = false;
  engine.on('status', (s: EngineStatusDto) => {
    log.info(`engine status: ${s.state}${s.message ? ` (${s.message})` : ''}`);
    broadcastStatus(s);
    if (s.state === 'ready' && modelsDir && !bundledChecked) {
      bundledChecked = true;
      installBundledModels(engine.client(), modelsDir, log)
        .then((names) => names.length && log.info(`installed bundled models: ${names.join(', ')}`))
        .catch((e) => log.warn(`bundled models: ${String(e)}`));
    }
  });
  log.info(`starting; data dir=${dataDir}; python=${enginePaths.pythonPath}`);
  createWindow();
  await engine.start();
});

let quitting = false;
app.on('before-quit', (event) => {
  if (quitting) return;
  event.preventDefault();
  quitting = true;
  engine
    .stop()
    .catch((e) => log.error('engine stop failed', e))
    .finally(() => app.quit());
});

app.on('window-all-closed', () => app.quit());
