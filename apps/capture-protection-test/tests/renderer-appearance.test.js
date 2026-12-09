'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

test('mode and text swatches update the app and use the appearance API', async () => {
  const nodes = new Map();
  const element = (id) => {
    if (!nodes.has(id)) nodes.set(id, {
      textContent: '', checked: false, disabled: false,
      classList: { toggle() {} },
      addEventListener(type, callback) { this[type] = callback; },
      setAttribute(name, value) { this[name] = value; },
    });
    return nodes.get(id);
  };
  const root = { dataset: {} };
  const writes = [];
  let changed;
  const source = fs.readFileSync(path.join(__dirname, '..', 'renderer.js'), 'utf8');
  vm.runInNewContext(source, {
    document: { getElementById: element, documentElement: root },
    window: { addEventListener() {}, captureProtection: {
      getAppearance: async () => ({ mode: 'dark', ink: 'neutral' }),
      setAppearance: async (value) => { writes.push(value); return value; },
      onAppearanceChanged(callback) { changed = callback; },
      getStatus: async () => ({ platform: 'win32', supported: true, enabled: false }),
      getShortcuts: async () => ({
        supported: true,
        visibility: { accelerator: 'Control+Alt+Shift+H', registered: true },
        protection: { accelerator: 'Control+Alt+Shift+P', registered: true },
        collapse: { accelerator: 'Control+Alt+Shift+C', registered: true },
      }),
      onStatusChanged() {},
    } },
  });
  await new Promise(setImmediate);
  await element('mode-light').click();
  await element('ink-green').click();
  assert.deepEqual(writes.map((value) => `${value.mode}/${value.ink}`), ['light/neutral', 'light/green']);
  assert.equal(root.dataset.mode, 'light');
  assert.equal(root.dataset.ink, 'green');
  assert.equal(element('ink-green')['aria-pressed'], 'true');
  changed({ mode: 'dark', ink: 'blue' });
  assert.equal(root.dataset.mode, 'dark');
  assert.equal(root.dataset.ink, 'blue');
});

test('floating icon follows appearance changes', async () => {
  const root = { dataset: {} };
  let changed;
  const source = fs.readFileSync(path.join(__dirname, '..', 'bubble.js'), 'utf8');
  vm.runInNewContext(source, {
    document: {
      documentElement: root,
      getElementById: () => ({ addEventListener() {} }),
    },
    window: { captureProtection: {
      getAppearance: async () => ({ mode: 'light', ink: 'green' }),
      onAppearanceChanged(callback) { changed = callback; },
    } },
  });
  await new Promise(setImmediate);
  assert.equal(root.dataset.mode, 'light');
  assert.equal(root.dataset.ink, 'green');
  changed({ mode: 'dark', ink: 'warm' });
  assert.equal(root.dataset.mode, 'dark');
  assert.equal(root.dataset.ink, 'warm');
});

test('dragging the floating icon moves it without restoring the main window', () => {
  const handlers = {};
  const moves = [];
  let restores = 0;
  const button = {
    addEventListener(type, callback) { handlers[type] = callback; },
    setPointerCapture() {},
  };
  const source = fs.readFileSync(path.join(__dirname, '..', 'bubble.js'), 'utf8');
  vm.runInNewContext(source, {
    document: { documentElement: { dataset: {} }, getElementById: () => button },
    window: { captureProtection: {
      moveBubble: (dx, dy) => { moves.push([dx, dy]); return Promise.resolve(); },
      expand: () => { restores++; },
      getAppearance: async () => ({ mode: 'dark', ink: 'neutral' }),
      onAppearanceChanged() {},
    } },
  });
  handlers.pointerdown({ button: 0, pointerId: 1, screenX: 100, screenY: 100 });
  handlers.pointermove({ pointerId: 1, screenX: 103, screenY: 103 });
  assert.equal(moves.length, 0);
  handlers.pointermove({ pointerId: 1, screenX: 110, screenY: 112 });
  handlers.pointermove({ pointerId: 1, screenX: 114, screenY: 115 });
  handlers.pointerup({ pointerId: 1 });
  handlers.click({ detail: 1 });
  assert.deepEqual(moves, [[10, 12], [4, 3]]);
  assert.equal(restores, 0);
  handlers.pointerdown({ button: 0, pointerId: 2, screenX: 100, screenY: 100 });
  handlers.pointerup({ pointerId: 2 });
  handlers.click({ detail: 1 });
  assert.equal(restores, 1);
});
