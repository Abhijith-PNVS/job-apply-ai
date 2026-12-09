'use strict';

const fs = require('node:fs');
const path = require('node:path');

const VISIBILITY_SHORTCUT = 'Control+Alt+Shift+H';
const PROTECTION_SHORTCUT = 'Control+Alt+Shift+P';
const COLLAPSE_SHORTCUT = 'Control+Alt+Shift+C';
const MOVEMENT_SHORTCUTS = [
  ['Control+Shift+Up', 0, -24],
  ['Control+Shift+Down', 0, 24],
  ['Control+Shift+Left', -24, 0],
  ['Control+Shift+Right', 24, 0],
];
const NAMES = ['visibility', 'protection', 'collapse'];
const DEFAULTS = {
  visibility: VISIBILITY_SHORTCUT,
  protection: PROTECTION_SHORTCUT,
  collapse: COLLAPSE_SHORTCUT,
};

function normalizeAccelerators(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value) ||
      Object.keys(value).sort().join(',') !== NAMES.slice().sort().join(',')) {
    throw new Error('Provide visibility, protection, and collapse shortcuts.');
  }
  const result = {};
  for (const name of NAMES) {
    const raw = value[name];
    if (typeof raw !== 'string' || raw.length > 64) throw new Error(`Invalid ${name} shortcut.`);
    const parts = raw.split('+').map((part) => part.trim().toUpperCase());
    const key = parts.pop();
    const modifiers = new Set(parts.map((part) => part === 'CTRL' ? 'CONTROL' : part));
    if (parts.length < 2 || modifiers.size !== parts.length ||
        [...modifiers].some((part) => !['CONTROL', 'ALT', 'SHIFT'].includes(part)) ||
        !(/^[A-Z0-9]$/.test(key) || /^F(?:[1-9]|1\d|2[0-4])$/.test(key))) {
      throw new Error(`Invalid ${name} shortcut. Use at least two of Ctrl/Alt/Shift plus a letter, digit, or F-key.`);
    }
    result[name] = [
      ...['CONTROL', 'ALT', 'SHIFT'].filter((part) => modifiers.has(part))
        .map((part) => part === 'CONTROL' ? 'Control' : part === 'ALT' ? 'Alt' : 'Shift'),
      key,
    ].join('+');
  }
  if (new Set(Object.values(result)).size !== NAMES.length) {
    throw new Error('Each action needs a different shortcut.');
  }
  return result;
}

function loadAccelerators(settingsPath) {
  if (!settingsPath) return { ...DEFAULTS };
  try {
    return normalizeAccelerators(JSON.parse(fs.readFileSync(settingsPath, 'utf8')));
  } catch {
    return { ...DEFAULTS };
  }
}

function saveAccelerators(settingsPath, accelerators) {
  if (!settingsPath) return;
  fs.mkdirSync(path.dirname(settingsPath), { recursive: true });
  const temporaryPath = `${settingsPath}.${process.pid}.tmp`;
  try {
    fs.writeFileSync(temporaryPath, JSON.stringify(accelerators), 'utf8');
    fs.renameSync(temporaryPath, settingsPath);
  } finally {
    if (fs.existsSync(temporaryPath)) fs.unlinkSync(temporaryPath);
  }
}

function registerShortcuts({
  globalShortcut, window, protectionController, collapseController, collapseToIcon,
  moveWindow, settingsPath, platform = process.platform,
}) {
  const supported = platform === 'win32';
  let accelerators = loadAccelerators(settingsPath);
  const registered = { visibility: false, protection: false, collapse: false };
  const movementRegistered = new Set();
  let suspended = false;
  let disposed = false;

  function getStatus() {
    return {
      supported,
      ...Object.fromEntries(NAMES.map((name) => [name, {
        accelerator: accelerators[name], registered: registered[name],
      }])),
    };
  }

  const callbacks = {
    visibility() {
      if (!registered.visibility || window.isDestroyed()) return;
      if (collapseController?.isCollapsed()) {
        collapseController.expand();
        return;
      }
      if (window.isVisible()) {
        // Never strand a taskbar-less window if the recovery shortcut is unavailable.
        if (globalShortcut.isRegistered(accelerators.visibility)) window.hide();
      } else {
        window.show();
        window.focus();
      }
    },
    protection() {
      if (!registered.protection || window.isDestroyed()) return;
      try {
        const status = protectionController.getStatus();
        const updated = protectionController.setProtection(!status.enabled);
        if (!window.webContents.isDestroyed()) {
          window.webContents.send('capture-protection:changed', updated);
        }
      } catch {
        // A failed setting change must not crash the app or interrupt the other shortcuts.
      }
    },
    collapse() {
      if (!registered.collapse || window.isDestroyed() || !collapseController) return;
      if (collapseController.isCollapsed()) {
        collapseController.expand();
      } else {
        Promise.resolve().then(() => collapseToIcon()).catch(() => {
          // A failed collapse leaves the main window visible.
        });
      }
    },
  };

  function unregisterAll() {
    for (const name of NAMES) {
      if (registered[name]) {
        globalShortcut.unregister(accelerators[name]);
        registered[name] = false;
      }
    }
    for (const accelerator of movementRegistered) globalShortcut.unregister(accelerator);
    movementRegistered.clear();
  }

  function registerAll() {
    for (const name of NAMES) {
      try {
        registered[name] = globalShortcut.register(accelerators[name], callbacks[name]) === true;
      } catch {
        registered[name] = false;
      }
    }
    if (moveWindow) {
      for (const [accelerator, dx, dy] of MOVEMENT_SHORTCUTS) {
        try {
          if (globalShortcut.register(accelerator, () => {
            if (!disposed) moveWindow(dx, dy);
          }) === true) movementRegistered.add(accelerator);
        } catch {
          // Another application may own this global key.
        }
      }
    }
  }

  if (supported) registerAll();

  function suspend() {
    if (!supported) throw new Error('Global shortcuts are available only on Windows.');
    if (window.isDestroyed() || !window.isVisible() || !window.isFocused() ||
        collapseController?.isCollapsed()) {
      throw new Error('Focus the main window before recording a shortcut.');
    }
    if (!suspended && !disposed) {
      suspended = true;
      unregisterAll();
    }
    return getStatus();
  }

  function resume() {
    if (suspended && !disposed) {
      suspended = false;
      registerAll();
      if (!registered.visibility && !window.isDestroyed() && !window.isVisible()) window.show();
    }
    return getStatus();
  }

  function setShortcuts(value) {
    if (!supported) throw new Error('Global shortcuts are available only on Windows.');
    if (suspended) throw new Error('Finish recording before saving shortcuts.');
    if (window.isDestroyed() || !window.isVisible() || collapseController?.isCollapsed()) {
      throw new Error('Show the main window before changing shortcuts.');
    }
    const next = normalizeAccelerators(value);
    if (NAMES.every((name) => next[name] === accelerators[name])) return getStatus();
    const previous = accelerators;
    unregisterAll();
    accelerators = next;
    registerAll();
    if (NAMES.every((name) => registered[name])) {
      try {
        saveAccelerators(settingsPath, next);
        return getStatus();
      } catch {
        // The UI must not claim a saved binding that will disappear after restart.
      }
    }
    unregisterAll();
    accelerators = previous;
    registerAll();
    if (!registered.visibility) {
      window.show();
      window.focus();
    }
    throw new Error('Shortcut unavailable or could not be saved; previous shortcuts restored.');
  }

  function dispose() {
    disposed = true;
    suspended = false;
    unregisterAll();
  }

  return { getStatus, setShortcuts, suspend, resume, dispose };
}

module.exports = {
  registerShortcuts, normalizeAccelerators,
  VISIBILITY_SHORTCUT, PROTECTION_SHORTCUT, COLLAPSE_SHORTCUT, MOVEMENT_SHORTCUTS,
};
