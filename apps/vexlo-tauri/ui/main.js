'use strict';

const invoke = (command, args) => window.__TAURI__.core.invoke(command, args);
window.vexloInvoke = invoke;

const tabs = ['interview', 'resume', 'settings'];
let activeTab = 'interview';
let selectionSerial = 0;
let appearance = { mode: 'dark', ink: 'neutral' };
let appearanceWrite = Promise.resolve();
let textSize = 16;
let savedShortcuts = null;
let draftShortcuts = null;
let recording = null;
let recordingStart = null;

const byId = (id) => document.getElementById(id);
const shortcutNames = ['visibility', 'protection', 'collapse'];
const tabList = byId('tab-interview').parentElement;

function updateIndicator() {
  const tab = byId(`tab-${activeTab}`);
  const indicator = tabList.querySelector('.tab-indicator');
  indicator.style.width = `${Math.max(0, tab.offsetWidth - 28)}px`;
  indicator.style.transform = `translateX(${tab.offsetLeft + 14}px)`;
}

function message(error) {
  return error && typeof error.message === 'string' ? error.message : String(error);
}

function showStatus(element, value, failed = false) {
  element.textContent = value;
  element.dataset.error = String(failed);
}

async function selectTab(name) {
  if (name === activeTab) return;
  const sequence = ++selectionSerial;
  if (activeTab === 'settings' && recordingStart) {
    try {
      await recordingStart;
    } catch (error) {
      showStatus(byId('shortcut-status'), `Unable to record shortcut: ${message(error)}`, true);
    }
  }
  if (activeTab === 'settings' && recording) {
    try {
      await stopRecording('Recording cancelled.');
    } catch (error) {
      showStatus(byId('shortcut-status'), `Unable to restore shortcuts: ${message(error)}`, true);
      return;
    }
  }
  if (sequence !== selectionSerial) return;
  for (const tabName of tabs) {
    const selected = tabName === name;
    const tab = byId(`tab-${tabName}`);
    tab.setAttribute('aria-selected', String(selected));
    tab.tabIndex = selected ? 0 : -1;
    byId(`panel-${tabName}`).hidden = !selected;
  }
  activeTab = name;
  updateIndicator();
  byId(`tab-${name}`).focus();
  document.dispatchEvent(new CustomEvent('vexlo:tab', { detail: { name } }));
  if (name === 'settings') {
    refreshShell();
    refreshShortcuts();
  }
}

for (const name of tabs) {
  byId(`tab-${name}`).addEventListener('click', () => selectTab(name));
}
tabList.addEventListener('keydown', (event) => {
  if (recording) return;
  const index = tabs.indexOf(activeTab);
  const next = event.key === 'ArrowRight' ? (index + 1) % tabs.length
    : event.key === 'ArrowLeft' ? (index + tabs.length - 1) % tabs.length
      : event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : -1;
  if (next < 0) return;
  event.preventDefault();
  selectTab(tabs[next]);
});
window.addEventListener('resize', updateIndicator);
updateIndicator();

function renderAppearance(next) {
  if (!next || !['dark', 'light'].includes(next.mode) || !['neutral', 'blue', 'green', 'warm'].includes(next.ink)) return;
  appearance = next;
  document.documentElement.dataset.mode = next.mode;
  document.documentElement.dataset.ink = next.ink;
  for (const mode of ['light', 'dark']) byId(`mode-${mode}`).setAttribute('aria-pressed', String(next.mode === mode));
  for (const ink of ['neutral', 'blue', 'green', 'warm']) byId(`ink-${ink}`).setAttribute('aria-pressed', String(next.ink === ink));
}

function changeAppearance(patch) {
  appearanceWrite = appearanceWrite.then(async () => {
    renderAppearance(await invoke('set_appearance', { appearance: { ...appearance, ...patch } }));
    showStatus(byId('appearance-status'), '');
  }).catch((error) => showStatus(byId('appearance-status'), `Unable to save appearance: ${message(error)}`, true));
  return appearanceWrite;
}

for (const mode of ['light', 'dark']) byId(`mode-${mode}`).addEventListener('click', () => changeAppearance({ mode }));
for (const ink of ['neutral', 'blue', 'green', 'warm']) byId(`ink-${ink}`).addEventListener('click', () => changeAppearance({ ink }));
invoke('get_appearance').then(renderAppearance).catch((error) => showStatus(byId('appearance-status'), `Unable to load appearance: ${message(error)}`, true));

function renderTextSize() {
  document.documentElement.style.fontSize = `${textSize}px`;
  byId('text-size').textContent = `${textSize} px`;
  byId('text-smaller').disabled = textSize <= 14;
  byId('text-larger').disabled = textSize >= 16;
}

function changeTextSize(delta) {
  textSize = Math.max(14, Math.min(16, textSize + delta));
  renderTextSize();
}
byId('text-smaller').addEventListener('click', () => changeTextSize(-1));
byId('text-larger').addEventListener('click', () => changeTextSize(1));
renderTextSize();

function renderShell(status) {
  const toggle = byId('protection-toggle');
  toggle.disabled = !status.supported;
  toggle.checked = Boolean(status.enabled);
  const line = status.supported
    ? status.enabled
      ? `OS reports capture exclusion${status.affinity == null ? '' : ` (affinity 0x${Number(status.affinity).toString(16)})`}. Verify in your sharing app.`
      : 'Capture protection is off. This window may appear in a screen share.'
    : 'Capture protection is unavailable on this platform.';
  showStatus(byId('capture-status'), line, Boolean(status.enabled && status.affinity != null && status.affinity !== 17));
}

async function refreshShell() {
  try { renderShell(await invoke('shell_status')); }
  catch (error) { showStatus(byId('capture-status'), `Unable to read capture state: ${message(error)}`, true); }
}

byId('protection-toggle').addEventListener('change', async () => {
  const toggle = byId('protection-toggle');
  toggle.disabled = true;
  try { renderShell(await invoke('set_protection', { enabled: toggle.checked })); }
  catch (error) {
    showStatus(byId('capture-status'), `Unable to change protection: ${message(error)}`, true);
    await refreshShell();
  }
});
byId('collapse-button').addEventListener('click', async () => {
  try { renderShell(await invoke('collapse')); }
  catch (error) { showStatus(byId('capture-status'), `Unable to collapse: ${message(error)}`, true); }
});
refreshShell();

function renderShortcuts(status) {
  savedShortcuts = Object.fromEntries(shortcutNames.map((name) => [name, status[name].accelerator]));
  if (!draftShortcuts) draftShortcuts = { ...savedShortcuts };
  for (const name of shortcutNames) {
    const button = byId(`${name}-key`);
    button.textContent = recording === name ? 'Press your keys' : draftShortcuts[name];
    button.disabled = !status.supported;
    button.dataset.dirty = String(draftShortcuts[name] !== savedShortcuts[name]);
  }
  byId('save-shortcuts').disabled = !status.supported || Boolean(recording) || shortcutNames.every((name) => draftShortcuts[name] === savedShortcuts[name]);
  byId('shortcut-availability').textContent = status.supported
    ? shortcutNames.map((name) => `${name}: ${status[name].registered ? 'ready' : 'unavailable'}`).join(' · ')
    : 'Editable global shortcuts are available on Windows only.';
}

async function refreshShortcuts() {
  try {
    let status = await invoke('shortcuts_status');
    if (status.recording && !recording) status = await invoke('shortcut_recording', { enabled: false });
    renderShortcuts(status);
  } catch (error) { showStatus(byId('shortcut-status'), `Unable to read shortcuts: ${message(error)}`, true); }
}

async function stopRecording(statusText = '') {
  if (!recording) return;
  const status = await invoke('shortcut_recording', { enabled: false });
  recording = null;
  renderShortcuts(status);
  if (statusText) showStatus(byId('shortcut-status'), statusText);
}

for (const name of shortcutNames) {
  byId(`${name}-key`).addEventListener('click', async () => {
    try {
      await stopRecording();
      const start = invoke('shortcut_recording', { enabled: true });
      recordingStart = start.then(status => {
        recording = name;
        renderShortcuts(status);
        return status;
      }).finally(() => {
        recordingStart = null;
      });
      await recordingStart;
      showStatus(byId('shortcut-status'), 'Press at least two modifiers and a letter, digit or F-key. Escape cancels.');
    } catch (error) { showStatus(byId('shortcut-status'), `Unable to record shortcut: ${message(error)}`, true); }
  });
}

function accelerator(event) {
  if (event.metaKey) return null;
  const code = event.code || '';
  const key = /^Key[A-Z]$/.test(code) ? code.slice(3)
    : /^Digit[0-9]$/.test(code) ? code.slice(5)
      : /^F(?:[1-9]|1\d|2[0-4])$/.test(event.key) ? event.key : null;
  const modifiers = [event.ctrlKey && 'Control', event.altKey && 'Alt', event.shiftKey && 'Shift'].filter(Boolean);
  return key && modifiers.length >= 2 ? [...modifiers, key].join('+') : null;
}

window.addEventListener('keydown', async (event) => {
  if (recording) {
    event.preventDefault();
    event.stopPropagation();
    if (event.repeat) return;
    if (event.key === 'Escape') {
      const name = recording;
      try {
        await stopRecording('Recording cancelled.');
        byId(`${name}-key`).focus();
      }
      catch (error) { showStatus(byId('shortcut-status'), `Unable to restore shortcuts: ${message(error)}`, true); }
      return;
    }
    const captured = accelerator(event);
    if (!captured) {
      showStatus(byId('shortcut-status'), 'Hold at least two modifiers with a letter, digit or F-key.');
      return;
    }
    const name = recording;
    try {
      await stopRecording();
      draftShortcuts[name] = captured;
      renderShortcuts(await invoke('shortcuts_status'));
      byId(`${name}-key`).focus();
      showStatus(byId('shortcut-status'), 'Captured but not saved. Select Save shortcuts to apply.');
    } catch (error) { showStatus(byId('shortcut-status'), `Unable to restore shortcuts: ${message(error)}`, true); }
    return;
  }
  if (event.ctrlKey && event.shiftKey && !event.altKey && !event.metaKey && (event.code === 'Minus' || event.code === 'Equal')) {
    event.preventDefault();
    changeTextSize(event.code === 'Minus' ? -1 : 1);
  }
});

window.addEventListener('blur', () => {
  if (!recording) return;
  stopRecording('Recording cancelled when the window lost focus.').catch((error) => {
    showStatus(byId('shortcut-status'), `Unable to restore shortcuts: ${message(error)}`, true);
  });
});
window.addEventListener('focus', refreshShell);

byId('shortcut-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  byId('save-shortcuts').disabled = true;
  try {
    const status = await invoke('set_shortcuts', { shortcuts: { ...draftShortcuts } });
    draftShortcuts = null;
    renderShortcuts(status);
    showStatus(byId('shortcut-status'), 'Shortcuts saved.');
  } catch (error) {
    try { renderShortcuts(await invoke('shortcuts_status')); } catch { /* Keep the draft visible. */ }
    showStatus(byId('shortcut-status'), `Shortcuts unchanged: ${message(error)}`, true);
  }
});

if (window.__TAURI__.event?.listen) {
  window.__TAURI__.event.listen('appearance-changed', (event) => renderAppearance(event.payload));
  window.__TAURI__.event.listen('shell-status-changed', (event) => renderShell(event.payload));
}
