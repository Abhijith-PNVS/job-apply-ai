'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const { createCollapseController } = require('../collapse');
const { createProtectionController } = require('../protection');
const {
  registerShortcuts, normalizeAccelerators,
  VISIBILITY_SHORTCUT, PROTECTION_SHORTCUT, COLLAPSE_SHORTCUT, MOVEMENT_SHORTCUTS,
} = require('../shortcuts');

function harness(fail = new Set()) {
  const callbacks = new Map();
  const registered = new Set();
  const registrations = [];
  const unregistered = [];
  const sent = [];
  let visible = true;
  let focused = false;
  let hasFocus = true;
  let protectedState = false;
  const globalShortcut = {
    register(accelerator, callback) {
      registrations.push(accelerator);
      callbacks.set(accelerator, callback);
      if (fail.has(accelerator)) return false;
      registered.add(accelerator);
      return true;
    },
    isRegistered(accelerator) { return registered.has(accelerator); },
    unregister(accelerator) { unregistered.push(accelerator); registered.delete(accelerator); },
  };
  const window = {
    isDestroyed() { return false; },
    isVisible() { return visible; },
    isFocused() { return hasFocus; },
    hide() { visible = false; hasFocus = false; },
    show() { visible = true; },
    focus() { focused = true; hasFocus = true; },
    setContentProtection(value) { protectedState = value; },
    isContentProtected() { return protectedState; },
    webContents: {
      isDestroyed() { return false; },
      send(channel, status) { sent.push({ channel, status }); },
    },
  };
  return {
    globalShortcut, window, callbacks, registered, registrations, unregistered, sent,
    blur() { hasFocus = false; },
    get visible() { return visible; },
    get focused() { return focused; },
  };
}

function start(state, platform = 'win32', collapseController, options = {}) {
  return registerShortcuts({
    globalShortcut: state.globalShortcut,
    window: state.window,
    protectionController: collapseController || createProtectionController(state.window, platform),
    collapseController,
    platform,
    ...options,
  });
}

test('Windows shortcut hides and restores the taskbar-less window', () => {
  const state = harness();
  const shortcuts = start(state);
  assert.equal(shortcuts.getStatus().visibility.registered, true);
  state.callbacks.get(VISIBILITY_SHORTCUT)();
  assert.equal(state.visible, false);
  state.callbacks.get(VISIBILITY_SHORTCUT)();
  assert.equal(state.visible, true);
  assert.equal(state.focused, true);
  shortcuts.dispose();
  shortcuts.dispose();
  assert.deepEqual(state.unregistered.sort(), [PROTECTION_SHORTCUT, VISIBILITY_SHORTCUT, COLLAPSE_SHORTCUT].sort());
});

test('arrow shortcuts move the visible window and pause during key recording', () => {
  const state = harness();
  const moves = [];
  const shortcuts = start(state, 'win32', null, {
    moveWindow(dx, dy) { moves.push([dx, dy]); },
  });
  for (const [accelerator, dx, dy] of MOVEMENT_SHORTCUTS) {
    assert.equal(state.registered.has(accelerator), true);
    state.callbacks.get(accelerator)();
    assert.deepEqual(moves.at(-1), [dx, dy]);
  }
  shortcuts.suspend();
  for (const [accelerator] of MOVEMENT_SHORTCUTS) assert.equal(state.registered.has(accelerator), false);
  shortcuts.resume();
  for (const [accelerator] of MOVEMENT_SHORTCUTS) assert.equal(state.registered.has(accelerator), true);
  shortcuts.dispose();
  for (const [accelerator] of MOVEMENT_SHORTCUTS) assert.equal(state.registered.has(accelerator), false);
});

test('unavailable recovery shortcut cannot hide the window', () => {
  const state = harness(new Set([VISIBILITY_SHORTCUT]));
  const shortcuts = start(state);
  assert.equal(shortcuts.getStatus().visibility.registered, false);
  assert.equal(shortcuts.getStatus().protection.registered, true);
  state.callbacks.get(VISIBILITY_SHORTCUT)();
  assert.equal(state.visible, true);
  shortcuts.dispose();
  assert.deepEqual(state.unregistered, [PROTECTION_SHORTCUT, COLLAPSE_SHORTCUT]);
});

test('collapse shortcut toggles the restore icon and main window', async () => {
  const state = harness();
  let collapsed = false;
  const collapseController = {
    isCollapsed: () => collapsed,
    expand() { collapsed = false; state.window.show(); state.window.focus(); },
  };
  const shortcuts = start(state, 'win32', collapseController, {
    collapseToIcon() { collapsed = true; state.window.hide(); },
  });
  assert.equal(shortcuts.getStatus().collapse.registered, true);
  state.callbacks.get(COLLAPSE_SHORTCUT)();
  await new Promise(setImmediate);
  assert.equal(collapsed, true);
  assert.equal(state.visible, false);
  state.callbacks.get(COLLAPSE_SHORTCUT)();
  assert.equal(collapsed, false);
  assert.equal(state.visible, true);
  shortcuts.dispose();
});

test('shortcut edits are validated, registered, and restored after restart', () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'capture-shortcuts-'));
  const settingsPath = path.join(directory, 'shortcuts.json');
  try {
    const state = harness();
    const shortcuts = start(state, 'win32', null, { settingsPath });
    const result = shortcuts.setShortcuts({
      visibility: 'Ctrl+Shift+J',
      protection: 'Alt+Shift+F12',
      collapse: 'Control+Alt+K',
    });
    assert.equal(result.visibility.accelerator, 'Control+Shift+J');
    assert.equal(result.protection.accelerator, 'Alt+Shift+F12');
    assert.equal(result.collapse.accelerator, 'Control+Alt+K');
    assert.equal(state.registered.has(VISIBILITY_SHORTCUT), false);
    state.callbacks.get('Control+Shift+J')();
    assert.equal(state.visible, false);
    state.callbacks.get('Control+Shift+J')();
    assert.equal(state.visible, true);
    assert.deepEqual(JSON.parse(fs.readFileSync(settingsPath, 'utf8')), {
      visibility: 'Control+Shift+J',
      protection: 'Alt+Shift+F12',
      collapse: 'Control+Alt+K',
    });
    shortcuts.dispose();
    const restarted = start(harness(), 'win32', null, { settingsPath });
    assert.equal(restarted.getStatus().collapse.accelerator, 'Control+Alt+K');
    restarted.dispose();
  } finally {
    if (fs.existsSync(settingsPath)) fs.unlinkSync(settingsPath);
    fs.rmdirSync(directory);
  }
});

test('invalid or duplicate shortcuts leave current registrations untouched', () => {
  const state = harness();
  const shortcuts = start(state);
  const before = shortcuts.getStatus();
  assert.throws(() => shortcuts.setShortcuts({
    visibility: 'Control+Shift+H', protection: 'Ctrl+Shift+H', collapse: 'Control+Alt+C',
  }), /different shortcut/);
  assert.throws(() => shortcuts.setShortcuts({
    visibility: 'Control+Shift', protection: 'Control+Alt+P', collapse: 'Control+Alt+C',
  }), /Invalid visibility/);
  assert.throws(() => normalizeAccelerators({
    visibility: 'H', protection: 'Alt+P', collapse: 'Alt+C',
  }), /Invalid visibility/);
  assert.throws(() => normalizeAccelerators({
    visibility: 'Shift+C', protection: 'Control+Alt+P', collapse: 'Control+Alt+C',
  }), /at least two/);
  assert.deepEqual(shortcuts.getStatus(), before);
  assert.equal(state.unregistered.length, 0);
  shortcuts.dispose();
});

test('unavailable new shortcut rolls back to prior recovery binding', () => {
  const unavailable = 'Control+Shift+J';
  const state = harness(new Set([unavailable]));
  const shortcuts = start(state);
  assert.throws(() => shortcuts.setShortcuts({
    visibility: unavailable, protection: 'Control+Alt+P', collapse: 'Control+Alt+C',
  }), /previous shortcuts restored/);
  assert.deepEqual(shortcuts.getStatus().visibility, {
    accelerator: VISIBILITY_SHORTCUT, registered: true,
  });
  state.callbacks.get(VISIBILITY_SHORTCUT)();
  assert.equal(state.visible, false);
  state.callbacks.get(VISIBILITY_SHORTCUT)();
  assert.equal(state.visible, true);
  shortcuts.dispose();
});

test('shortcuts cannot be changed while the main window is hidden', () => {
  const state = harness();
  const shortcuts = start(state);
  state.window.hide();
  assert.throws(() => shortcuts.setShortcuts({
    visibility: 'Control+J', protection: 'Control+P', collapse: 'Control+C',
  }), /Show the main window/);
  assert.equal(shortcuts.getStatus().visibility.accelerator, VISIBILITY_SHORTCUT);
  shortcuts.dispose();
});

test('recording temporarily releases shortcuts and restores them exactly once', () => {
  const state = harness();
  const shortcuts = start(state);
  shortcuts.suspend();
  shortcuts.suspend();
  assert.equal(state.registered.size, 0);
  assert.equal(state.unregistered.length, 3);
  assert.equal(shortcuts.getStatus().visibility.registered, false);
  assert.throws(() => shortcuts.setShortcuts({
    visibility: 'Control+Shift+J', protection: 'Control+Shift+P', collapse: 'Control+Shift+C',
  }), /Finish recording/);
  shortcuts.resume();
  shortcuts.resume();
  assert.equal(state.registered.size, 3);
  assert.equal(state.registrations.length, 6);
  assert.equal(shortcuts.getStatus().visibility.registered, true);
  shortcuts.dispose();
  shortcuts.resume();
  assert.equal(state.registered.size, 0);
});

test('recording cannot suspend recovery while the main window is hidden', () => {
  const state = harness();
  const shortcuts = start(state);
  state.window.hide();
  assert.throws(() => shortcuts.suspend(), /Focus the main window/);
  assert.equal(state.registered.has(VISIBILITY_SHORTCUT), true);
  assert.equal(state.unregistered.length, 0);
  shortcuts.dispose();
});

test('recording cannot suspend after the main window loses focus', () => {
  const state = harness();
  const shortcuts = start(state);
  state.blur();
  assert.throws(() => shortcuts.suspend(), /Focus the main window/);
  assert.equal(state.registered.has(VISIBILITY_SHORTCUT), true);
  shortcuts.dispose();
});

test('visibility shortcut restores the main window from a collapsed icon', () => {
  const state = harness();
  state.window.hide();
  let expanded = false;
  start(state, 'win32', {
    isCollapsed: () => true,
    expand() { expanded = true; state.window.show(); state.window.focus(); },
  });
  state.callbacks.get(VISIBILITY_SHORTCUT)();
  assert.equal(expanded, true);
  assert.equal(state.visible, true);
  assert.equal(state.focused, true);
});

test('protection shortcut updates the icon while collapsed', () => {
  const state = harness();
  let bubbleVisible = false;
  let bubbleProtected = false;
  const bubble = {
    isDestroyed: () => false,
    isVisible: () => bubbleVisible,
    hide() { bubbleVisible = false; },
    show() { bubbleVisible = true; },
    focus() {},
    setContentProtection(value) { bubbleProtected = value; },
    isContentProtected: () => bubbleProtected,
  };
  const collapse = createCollapseController(
    state.window, bubble, createProtectionController(state.window, 'win32'));
  start(state, 'win32', collapse);
  collapse.collapse();
  state.callbacks.get(PROTECTION_SHORTCUT)();
  assert.equal(bubbleProtected, true);
  assert.equal(state.window.isContentProtected(), true);
  state.callbacks.get(PROTECTION_SHORTCUT)();
  assert.equal(bubbleProtected, false);
  state.callbacks.get(VISIBILITY_SHORTCUT)();
  assert.equal(bubbleVisible, false);
  assert.equal(state.visible, true);
});

test('lost recovery registration also prevents hiding', () => {
  const state = harness();
  start(state);
  state.registered.delete(VISIBILITY_SHORTCUT);
  state.callbacks.get(VISIBILITY_SHORTCUT)();
  assert.equal(state.visible, true);
});

test('protection shortcut toggles setting and notifies the renderer', () => {
  const state = harness();
  start(state);
  state.callbacks.get(PROTECTION_SHORTCUT)();
  assert.equal(state.window.isContentProtected(), true);
  assert.deepEqual(state.sent[0], {
    channel: 'capture-protection:changed',
    status: { platform: 'win32', supported: true, enabled: true },
  });
  state.callbacks.get(PROTECTION_SHORTCUT)();
  assert.equal(state.window.isContentProtected(), false);
  assert.equal(state.sent[1].status.enabled, false);
});

test('non-Windows platforms do not register global shortcuts', () => {
  const state = harness();
  const shortcuts = start(state, 'darwin');
  assert.equal(shortcuts.getStatus().supported, false);
  assert.equal(state.callbacks.size, 0);
  shortcuts.dispose();
  assert.equal(state.unregistered.length, 0);
});

test('renderer reflects a global protection toggle', async () => {
  const nodes = new Map();
  const element = (id) => {
    if (!nodes.has(id)) nodes.set(id, {
      checked: false,
      disabled: false,
      textContent: '',
      classList: { toggle() {} },
      addEventListener() {},
      setAttribute() {},
    });
    return nodes.get(id);
  };
  let onStatusChanged;
  const source = fs.readFileSync(path.join(__dirname, '..', 'renderer.js'), 'utf8');
  vm.runInNewContext(source, {
    document: { getElementById: element, documentElement: { dataset: {} } },
    window: { addEventListener() {}, captureProtection: {
      getAppearance: async () => ({ mode: 'dark', ink: 'neutral' }),
      onAppearanceChanged() {},
      getStatus: async () => ({ platform: 'win32', supported: true, enabled: false }),
      getShortcuts: async () => ({
        supported: true,
        visibility: { accelerator: VISIBILITY_SHORTCUT, registered: true },
        protection: { accelerator: PROTECTION_SHORTCUT, registered: true },
        collapse: { accelerator: COLLAPSE_SHORTCUT, registered: true },
      }),
      onStatusChanged(callback) { onStatusChanged = callback; },
    } },
  });
  await new Promise(setImmediate);
  onStatusChanged({ platform: 'win32', supported: true, enabled: true });
  assert.equal(element('protection-toggle').checked, true);
  assert.match(element('status').textContent, /Setting ON/);
  assert.match(element('visibility-shortcut').textContent, /ready/);
});
