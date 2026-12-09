'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

test('shortcut settings show current keys and save edited combinations', async () => {
  const nodes = new Map();
  const element = (id) => {
    if (!nodes.has(id)) nodes.set(id, {
      value: '', textContent: '', disabled: false, checked: false,
      classList: { toggle() {} },
      addEventListener(type, callback) { this[type] = callback; },
      setAttribute(name, value) { this[name] = value; },
    });
    return nodes.get(id);
  };
  const status = (collapse) => ({
    supported: true,
    visibility: { accelerator: 'Control+Alt+Shift+H', registered: true },
    protection: { accelerator: 'Control+Alt+Shift+P', registered: true },
    collapse: { accelerator: collapse, registered: true },
  });
  const windowEvents = new Map();
  const captureCalls = [];
  const root = { dataset: {}, style: {} };
  let submitted;
  let failSave = false;
  const source = fs.readFileSync(path.join(__dirname, '..', 'renderer.js'), 'utf8');
  vm.runInNewContext(source, {
    document: { getElementById: element, documentElement: root },
    window: { captureProtection: {
      getAppearance: async () => ({ mode: 'dark', ink: 'neutral' }),
      onAppearanceChanged() {},
      getStatus: async () => ({ platform: 'win32', supported: true, enabled: false }),
      getShortcuts: async () => status('Control+Alt+Shift+C'),
      setShortcutCapture: async (active) => { captureCalls.push(active); },
      setShortcuts: async (keys) => {
        if (failSave) throw new Error('Key is unavailable');
        submitted = keys;
        return status(keys.collapse);
      },
      onStatusChanged() {},
    }, addEventListener(type, callback) { windowEvents.set(type, callback); } },
  });
  await new Promise(setImmediate);
  assert.equal(element('collapse-key').textContent, 'Control+Alt+Shift+C');
  assert.match(element('collapse-shortcut').textContent, /ready/);

  await element('collapse-key').click();
  await windowEvents.get('keydown')({
    code: 'KeyB', key: 'b', ctrlKey: true, altKey: true, shiftKey: true,
    preventDefault() {}, stopPropagation() {},
  });
  assert.deepEqual(captureCalls, [true, false]);
  assert.equal(element('collapse-key').textContent, 'Control+Alt+Shift+B');
  let prevented = false;
  await element('shortcut-form').submit({ preventDefault() { prevented = true; } });
  assert.equal(prevented, true);
  assert.equal(submitted.collapse, 'Control+Alt+Shift+B');
  assert.equal(element('collapse-key').textContent, 'Control+Alt+Shift+B');
  assert.match(element('shortcut-save-status').textContent, /saved/);

  failSave = true;
  await element('collapse-key').click();
  await windowEvents.get('keydown')({
    code: 'KeyQ', key: 'q', ctrlKey: true, altKey: true, shiftKey: true,
    preventDefault() {}, stopPropagation() {},
  });
  await element('shortcut-form').submit({ preventDefault() {} });
  assert.equal(element('collapse-key').textContent, 'Control+Alt+Shift+Q');
  assert.match(element('shortcut-save-status').textContent, /unchanged: Key is unavailable/);

  await element('collapse-key').click();
  await windowEvents.get('keydown')({
    key: 'Escape', preventDefault() {}, stopPropagation() {},
  });
  assert.equal(element('collapse-key').textContent, 'Control+Alt+Shift+Q');
  assert.match(element('shortcut-save-status').textContent, /cancelled/);

  await element('collapse-key').click();
  await windowEvents.get('keydown')({
    code: 'KeyR', key: 'R', shiftKey: true,
    preventDefault() {}, stopPropagation() {},
  });
  assert.match(element('shortcut-save-status').textContent, /at least two modifiers/);
  windowEvents.get('blur')();
  await new Promise(setImmediate);
  assert.equal(captureCalls.at(-1), false);
  assert.match(element('shortcut-save-status').textContent, /window lost focus/);

  let textSizePreventions = 0;
  const textKey = (code) => ({
    code, ctrlKey: true, shiftKey: true,
    preventDefault() { textSizePreventions++; }, stopPropagation() {},
  });
  for (let i = 0; i < 3; i++) await windowEvents.get('keydown')(textKey('Minus'));
  assert.equal(root.style.fontSize, '14px');
  assert.equal(textSizePreventions, 3);
  for (let i = 0; i < 3; i++) await windowEvents.get('keydown')(textKey('Equal'));
  assert.equal(root.style.fontSize, '16px');

  await element('collapse-key').click();
  await windowEvents.get('keydown')(textKey('Minus'));
  assert.equal(root.style.fontSize, '16px');
  assert.equal(captureCalls.at(-1), true);
  await windowEvents.get('keydown')({ key: 'Escape', preventDefault() {}, stopPropagation() {} });
});
