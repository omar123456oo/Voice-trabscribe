import { dialog, type BrowserWindow } from 'electron';

export const AUDIO_EXTENSIONS = ['wav', 'mp3', 'm4a', 'mp4', 'aac', 'flac', 'ogg', 'oga', 'opus', 'webm', 'wma'];
export const MAX_PICKED_FILES = 50;

/** Native open dialog for audio files. Returns absolute paths; empty when cancelled. */
export async function pickAudioFiles(win: BrowserWindow | null): Promise<string[]> {
  const options: Electron.OpenDialogOptions = {
    title: 'Import audio',
    properties: ['openFile', 'multiSelections'],
    filters: [
      { name: 'Audio', extensions: AUDIO_EXTENSIONS },
      { name: 'All files', extensions: ['*'] },
    ],
  };
  const r = win ? await dialog.showOpenDialog(win, options) : await dialog.showOpenDialog(options);
  return r.canceled ? [] : r.filePaths.slice(0, MAX_PICKED_FILES);
}

/** Characters Windows does not allow in file names, plus control characters. */
export function safeFileName(name: string): string {
  // eslint-disable-next-line no-control-regex
  const cleaned = name.replace(/[<>:"/\\|?*\u0000-\u001f]/g, ' ').replace(/\s+/g, ' ').trim().replace(/[. ]+$/, '');
  return cleaned.slice(0, 120) || 'project';
}

/** Save dialog for a project backup. Returns the chosen path (ending in .oviproj) or null. */
export async function pickBackupDestination(win: BrowserWindow | null, defaultName: string): Promise<string | null> {
  const options: Electron.SaveDialogOptions = {
    title: 'Export project',
    defaultPath: `${safeFileName(defaultName)}.oviproj`,
    filters: [{ name: 'Project backup', extensions: ['oviproj'] }],
    properties: ['showOverwriteConfirmation', 'createDirectory'],
  };
  const r = win ? await dialog.showSaveDialog(win, options) : await dialog.showSaveDialog(options);
  if (r.canceled || !r.filePath) return null;
  return r.filePath.toLowerCase().endsWith('.oviproj') ? r.filePath : `${r.filePath}.oviproj`;
}

/** Save dialog for a PDF report. Returns the chosen path (ending in .pdf) or null. */
export async function pickReportDestination(win: BrowserWindow | null, defaultName: string): Promise<string | null> {
  const options: Electron.SaveDialogOptions = {
    title: 'Export PDF report',
    defaultPath: `${safeFileName(defaultName)}.pdf`,
    filters: [{ name: 'PDF document', extensions: ['pdf'] }],
    properties: ['showOverwriteConfirmation', 'createDirectory'],
  };
  const r = win ? await dialog.showSaveDialog(win, options) : await dialog.showSaveDialog(options);
  if (r.canceled || !r.filePath) return null;
  return r.filePath.toLowerCase().endsWith('.pdf') ? r.filePath : `${r.filePath}.pdf`;
}

/** Open dialog for a project backup. */
export async function pickBackupFile(win: BrowserWindow | null): Promise<string | null> {
  const options: Electron.OpenDialogOptions = {
    title: 'Restore project',
    properties: ['openFile'],
    filters: [{ name: 'Project backup', extensions: ['oviproj'] }],
  };
  const r = win ? await dialog.showOpenDialog(win, options) : await dialog.showOpenDialog(options);
  return r.canceled || r.filePaths.length === 0 ? null : r.filePaths[0];
}

/** Open dialog for an image used as the logo on PDF reports. Returns the chosen file, or null when cancelled. */
export async function pickReportLogo(win: BrowserWindow | null): Promise<string | null> {
  const options: Electron.OpenDialogOptions = {
    title: 'Choose report logo',
    properties: ['openFile'],
    filters: [{ name: 'Image', extensions: ['png', 'jpg', 'jpeg', 'webp', 'bmp', 'gif'] }],
  };
  const r = win ? await dialog.showOpenDialog(win, options) : await dialog.showOpenDialog(options);
  return r.canceled || r.filePaths.length === 0 ? null : r.filePaths[0];
}

/** Open dialog for a local model package directory. Returns the chosen directory, or null when cancelled. */
export async function pickModelPackage(win: BrowserWindow | null): Promise<string | null> {
  const options: Electron.OpenDialogOptions = {
    title: 'Install model',
    properties: ['openDirectory'],
  };
  const r = win ? await dialog.showOpenDialog(win, options) : await dialog.showOpenDialog(options);
  return r.canceled || r.filePaths.length === 0 ? null : r.filePaths[0];
}
