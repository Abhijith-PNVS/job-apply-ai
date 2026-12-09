'use strict';

const path = require('node:path');
const { app, BrowserWindow, globalShortcut, ipcMain, screen } = require('electron');
const { createAppearanceController } = require('./appearance');
const { moveBubble } = require('./bubble-position');
const { createCollapseController } = require('./collapse');
const { createProtectionController } = require('./protection');
const { registerShortcuts } = require('./shortcuts');
const { moveVisibleWindow } = require('./window-position');
const { windowOptionsFor } = require('./window-options');

let mainWindow = null;
let bubbleWindow = null;
let bubbleReady = null;
let collapseController = null;
let shortcutController = null;
let appearanceController = null;
let quitting = false;

function authorizedController(event) {
  if (!mainWindow || event.sender !== mainWindow.webContents || !collapseController) {
    throw new Error('Request did not come from the test window.');
  }
  return collapseController;
}

function authorizedAppearance(event, mainOnly = false) {
  const fromMain = mainWindow && event.sender === mainWindow.webContents;
  const fromBubble = bubbleWindow && event.sender === bubbleWindow.webContents;
  if (!appearanceController || !(fromMain || (!mainOnly && fromBubble))) {
    throw new Error('Request did not come from an appearance window.');
  }
  return appearanceController;
}

async function collapseToIcon(controller = collapseController) {
  if (!(await bubbleReady) || controller !== collapseController || !bubbleWindow) {
    throw new Error('Restore icon is unavailable.');
  }
  const bounds = mainWindow.getBounds();
  const icon = bubbleWindow.getBounds();
  const area = screen.getDisplayMatching(bounds).workArea;
  bubbleWindow.setPosition(
    Math.min(Math.max(bounds.x + bounds.width - icon.width - 8, area.x), area.x + area.width - icon.width),
    Math.min(Math.max(bounds.y + 8, area.y), area.y + area.height - icon.height));
  if (process.platform === 'win32') bubbleWindow.setAlwaysOnTop(true, 'screen-saver');
  controller.collapse();
}

function createWindow() {
  const { width: workWidth, height: workHeight } = screen.getPrimaryDisplay().workAreaSize;
  mainWindow = new BrowserWindow({
    width: Math.min(1360, workWidth),
    height: Math.min(900, workHeight),
    minWidth: 620,
    minHeight: 480,
    title: 'VEXLO - Capture check',
    icon: path.join(__dirname, 'assets', 'vexlo-mark.png'),
    backgroundColor: '#000000',
    ...windowOptionsFor(process.platform),
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  bubbleWindow = new BrowserWindow({
    width: 68,
    height: 68,
    show: false,
    frame: false,
    transparent: true,
    resizable: false,
    minimizable: false,
    alwaysOnTop: true,
    skipTaskbar: true,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  collapseController = createCollapseController(
    mainWindow, bubbleWindow, createProtectionController(mainWindow));
  appearanceController = createAppearanceController(
    path.join(app.getPath('userData'), 'appearance.json'), (appearance) => {
      for (const window of [mainWindow, bubbleWindow]) {
        if (window && !window.isDestroyed() && !window.webContents.isDestroyed()) {
          window.webContents.send('appearance:changed', appearance);
        }
      }
    });
  mainWindow.loadFile(path.join(__dirname, 'index.html'));
  bubbleReady = bubbleWindow.loadFile(path.join(__dirname, 'bubble.html')).then(
    () => true, () => false);
  shortcutController = registerShortcuts({
    globalShortcut, window: mainWindow, protectionController: collapseController, collapseController,
    collapseToIcon, moveWindow: (dx, dy) => moveVisibleWindow(mainWindow, bubbleWindow, screen, dx, dy),
    settingsPath: path.join(app.getPath('userData'), 'shortcuts.json'),
  });
  mainWindow.on('blur', () => shortcutController?.resume());
  mainWindow.on('hide', () => shortcutController?.resume());
  bubbleWindow.on('close', (event) => {
    if (!quitting && mainWindow && !mainWindow.isDestroyed()) {
      event.preventDefault();
      collapseController.expand();
    }
  });
  bubbleWindow.on('closed', () => {
    if (!quitting && mainWindow && !mainWindow.isDestroyed()) collapseController?.expand();
    bubbleWindow = null;
    bubbleReady = null;
  });
  mainWindow.on('closed', () => {
    shortcutController?.dispose();
    shortcutController = null;
    mainWindow = null;
    collapseController = null;
    appearanceController = null;
    bubbleWindow?.close();
    bubbleWindow = null;
    bubbleReady = null;
  });
}

app.whenReady().then(() => {
  ipcMain.handle('appearance:get', (event) => authorizedAppearance(event).getAppearance());
  ipcMain.handle('appearance:set', (event, appearance) =>
    authorizedAppearance(event, true).setAppearance(appearance));
  ipcMain.handle('capture-protection:get', (event) => authorizedController(event).getStatus());
  ipcMain.handle('capture-protection:set', (event, enabled) =>
    authorizedController(event).setProtection(enabled));
  ipcMain.handle('capture-protection:collapse', async (event) => {
    const controller = authorizedController(event);
    await collapseToIcon(controller);
    authorizedController(event);
  });
  ipcMain.handle('capture-protection:expand', (event) => {
    if (!bubbleWindow || event.sender !== bubbleWindow.webContents || !collapseController) {
      throw new Error('Request did not come from the restore icon.');
    }
    collapseController.expand();
  });
  ipcMain.handle('capture-protection:bubble:move', (event, dx, dy) =>
    moveBubble(event, bubbleWindow, screen, dx, dy));
  ipcMain.handle('capture-protection:shortcuts', (event) => {
    authorizedController(event);
    return shortcutController.getStatus();
  });
  ipcMain.handle('capture-protection:shortcuts:set', (event, accelerators) => {
    authorizedController(event);
    return shortcutController.setShortcuts(accelerators);
  });
  ipcMain.handle('capture-protection:shortcuts:capture', (event, enabled) => {
    authorizedController(event);
    if (typeof enabled !== 'boolean') throw new Error('Capture mode must be a boolean.');
    return enabled ? shortcutController.suspend() : shortcutController.resume();
  });

  createWindow();
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});

app.on('before-quit', () => { quitting = true; });
app.on('will-quit', () => shortcutController?.dispose());
