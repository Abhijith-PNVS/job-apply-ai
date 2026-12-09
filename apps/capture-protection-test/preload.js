'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('captureProtection', Object.freeze({
  getAppearance: () => ipcRenderer.invoke('appearance:get'),
  setAppearance: (appearance) => ipcRenderer.invoke('appearance:set', appearance),
  getStatus: () => ipcRenderer.invoke('capture-protection:get'),
  setProtection: (enabled) => ipcRenderer.invoke('capture-protection:set', enabled),
  getShortcuts: () => ipcRenderer.invoke('capture-protection:shortcuts'),
  setShortcuts: (accelerators) => ipcRenderer.invoke('capture-protection:shortcuts:set', accelerators),
  setShortcutCapture: (active) => ipcRenderer.invoke('capture-protection:shortcuts:capture', active),
  collapse: () => ipcRenderer.invoke('capture-protection:collapse'),
  expand: () => ipcRenderer.invoke('capture-protection:expand'),
  moveBubble: (dx, dy) => ipcRenderer.invoke('capture-protection:bubble:move', dx, dy),
  onStatusChanged: (callback) => {
    const listener = (_event, status) => callback(status);
    ipcRenderer.on('capture-protection:changed', listener);
    return () => ipcRenderer.removeListener('capture-protection:changed', listener);
  },
  onAppearanceChanged: (callback) => {
    const listener = (_event, appearance) => callback(appearance);
    ipcRenderer.on('appearance:changed', listener);
    return () => ipcRenderer.removeListener('appearance:changed', listener);
  },
}));
