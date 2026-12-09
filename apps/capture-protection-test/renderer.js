'use strict';

const toggle = document.getElementById('protection-toggle');
const statusLine = document.getElementById('status');
const platformLine = document.getElementById('platform');
const visibilityShortcutLine = document.getElementById('visibility-shortcut');
const protectionShortcutLine = document.getElementById('protection-shortcut');
const collapseShortcutLine = document.getElementById('collapse-shortcut');
const shortcutForm = document.getElementById('shortcut-form');
const visibilityKey = document.getElementById('visibility-key');
const protectionKey = document.getElementById('protection-key');
const collapseKey = document.getElementById('collapse-key');
const saveShortcuts = document.getElementById('save-shortcuts');
const shortcutSaveStatus = document.getElementById('shortcut-save-status');
const collapseButton = document.getElementById('collapse-button');
const modeLight = document.getElementById('mode-light');
const modeDark = document.getElementById('mode-dark');
const appearanceStatus = document.getElementById('appearance-status');
const inkButtons = ['neutral', 'blue', 'green', 'warm'].map((ink) =>
  [ink, document.getElementById(`ink-${ink}`)]);
const shortcutKeys = [visibilityKey, protectionKey, collapseKey];
let recordingKey = null;
let appearance = { mode: 'dark', ink: 'neutral' };
let appearanceWrite = Promise.resolve();
let textSize = 16;

function renderAppearance(next) {
  appearance = next;
  document.documentElement.dataset.mode = next.mode;
  document.documentElement.dataset.ink = next.ink;
  modeLight.setAttribute('aria-pressed', String(next.mode === 'light'));
  modeDark.setAttribute('aria-pressed', String(next.mode === 'dark'));
  modeLight.disabled = false;
  modeDark.disabled = false;
  for (const [ink, button] of inkButtons) {
    button.setAttribute('aria-pressed', String(next.ink === ink));
    button.disabled = false;
  }
}

function changeAppearance(patch) {
  appearanceWrite = appearanceWrite.then(async () => {
    renderAppearance(await window.captureProtection.setAppearance({ ...appearance, ...patch }));
    appearanceStatus.textContent = '';
  }).catch((error) => {
    appearanceStatus.textContent = `Unable to save appearance: ${error.message}`;
  });
  return appearanceWrite;
}

modeLight.addEventListener('click', () => changeAppearance({ mode: 'light' }));
modeDark.addEventListener('click', () => changeAppearance({ mode: 'dark' }));
for (const [ink, button] of inkButtons) {
  button.addEventListener('click', () => changeAppearance({ ink }));
}

window.captureProtection.onAppearanceChanged(renderAppearance);
window.captureProtection.getAppearance().then(renderAppearance).catch((error) => {
  appearanceStatus.textContent = `Unable to load appearance: ${error.message}`;
});

function render(status) {
  toggle.checked = status.enabled;
  toggle.disabled = !status.supported;
  statusLine.classList.toggle('on', status.enabled);
  statusLine.classList.toggle('off', !status.enabled);
  statusLine.textContent = status.supported
    ? (status.enabled ? 'Setting ON - capture exclusion requested' : 'Setting OFF - window may appear in capture')
    : 'Unsupported platform - capture exclusion unavailable';
  platformLine.textContent = `Platform: ${status.platform}. This is a setting check, not a capture test.`;
}

async function refresh() {
  try {
    render(await window.captureProtection.getStatus());
  } catch (error) {
    toggle.disabled = true;
    statusLine.textContent = `Unable to read setting: ${error.message}`;
  }
}

function renderShortcuts(shortcuts) {
  const label = (shortcut) => shortcuts.supported
    ? (shortcut.registered ? 'ready' : 'unavailable (key conflict or registration failed)')
    : 'Windows only';
  visibilityShortcutLine.textContent = `${shortcuts.visibility.accelerator} - show/hide window: ${label(shortcuts.visibility)}`;
  protectionShortcutLine.textContent = `${shortcuts.protection.accelerator} - toggle capture protection: ${label(shortcuts.protection)}`;
  collapseShortcutLine.textContent = `${shortcuts.collapse.accelerator} - collapse/restore icon: ${label(shortcuts.collapse)}`;
  visibilityKey.textContent = shortcuts.visibility.accelerator;
  protectionKey.textContent = shortcuts.protection.accelerator;
  collapseKey.textContent = shortcuts.collapse.accelerator;
  for (const control of [...shortcutKeys, saveShortcuts]) {
    control.disabled = !shortcuts.supported;
  }
}

async function refreshShortcuts() {
  try {
    renderShortcuts(await window.captureProtection.getShortcuts());
  } catch (error) {
    shortcutSaveStatus.textContent = `Unable to read shortcuts: ${error.message}`;
  }
}

async function stopRecording() {
  if (!recordingKey) return;
  recordingKey = null;
  saveShortcuts.disabled = false;
  await window.captureProtection.setShortcutCapture(false);
}

for (const button of shortcutKeys) {
  button.addEventListener('click', async () => {
    try {
      await stopRecording();
      recordingKey = button;
      saveShortcuts.disabled = true;
      shortcutSaveStatus.textContent = 'Preparing to recordâ€¦';
      await window.captureProtection.setShortcutCapture(true);
      if (recordingKey === button) {
        shortcutSaveStatus.textContent = 'Press two modifiers and a letter, digit, or F-key. Escape cancels.';
      }
    } catch (error) {
      recordingKey = null;
      saveShortcuts.disabled = false;
      shortcutSaveStatus.textContent = `Unable to record shortcut: ${error.message}`;
    }
  });
}

window.addEventListener('keydown', async (event) => {
  if (!recordingKey && event.ctrlKey && event.shiftKey && !event.altKey && !event.metaKey
      && (event.code === 'Minus' || event.code === 'Equal')) {
    event.preventDefault();
    textSize = Math.max(14, Math.min(16, textSize + (event.code === 'Minus' ? -1 : 1)));
    document.documentElement.style.fontSize = `${textSize}px`;
    return;
  }
  if (!recordingKey) return;
  event.preventDefault();
  event.stopPropagation();
  if (event.repeat) return;
  if (event.key === 'Escape') {
    try {
      await stopRecording();
      shortcutSaveStatus.textContent = 'Recording cancelled.';
    } catch (error) {
      shortcutSaveStatus.textContent = `Unable to restore shortcuts: ${error.message}`;
    }
    return;
  }
  const code = event.code || '';
  const key = /^Key[A-Z]$/.test(code) ? code.slice(3)
    : /^Digit[0-9]$/.test(code) ? code.slice(5)
      : /^F(?:[1-9]|1\d|2[0-4])$/.test(event.key) ? event.key : null;
  if (!key) return;
  const modifiers = [event.ctrlKey && 'Control', event.altKey && 'Alt', event.shiftKey && 'Shift'].filter(Boolean);
  if (modifiers.length < 2) {
    shortcutSaveStatus.textContent = 'Hold at least two modifiers with the key.';
    return;
  }
  recordingKey.textContent = [...modifiers, key].join('+');
  try {
    await stopRecording();
    shortcutSaveStatus.textContent = 'Shortcut captured. Select Save shortcuts to apply it.';
  } catch (error) {
    shortcutSaveStatus.textContent = `Unable to restore shortcuts: ${error.message}`;
  }
});

window.addEventListener('blur', () => {
  if (!recordingKey) return;
  stopRecording().then(() => {
    shortcutSaveStatus.textContent = 'Recording cancelled when the window lost focus.';
  }).catch((error) => {
    shortcutSaveStatus.textContent = `Unable to restore shortcuts: ${error.message}`;
  });
});

toggle.addEventListener('change', async () => {
  toggle.disabled = true;
  try {
    render(await window.captureProtection.setProtection(toggle.checked));
  } catch (error) {
    statusLine.textContent = `Unable to change setting: ${error.message}`;
    await refresh();
  }
});

collapseButton.addEventListener('click', async () => {
  try {
    await window.captureProtection.collapse();
  } catch (error) {
    statusLine.textContent = `Unable to collapse: ${error.message}`;
  }
});

shortcutForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  saveShortcuts.disabled = true;
  shortcutSaveStatus.textContent = 'Saving shortcutsâ€¦';
  try {
    renderShortcuts(await window.captureProtection.setShortcuts({
      visibility: visibilityKey.textContent,
      protection: protectionKey.textContent,
      collapse: collapseKey.textContent,
    }));
    shortcutSaveStatus.textContent = 'Shortcuts saved.';
  } catch (error) {
    shortcutSaveStatus.textContent = `Shortcuts unchanged: ${error.message}`;
  } finally {
    saveShortcuts.disabled = false;
  }
});

window.captureProtection.onStatusChanged(render);
refresh();
refreshShortcuts();
