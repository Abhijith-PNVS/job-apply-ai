'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const { EventEmitter } = require('node:events');
const { createAppearanceController, validateAppearance } = require('../appearance');

test('appearance accepts only the two modes and four named text colors', () => {
  for (const mode of ['dark', 'light']) {
    for (const ink of ['neutral', 'blue', 'green', 'warm']) {
      assert.deepEqual(validateAppearance({ mode, ink }), { mode, ink });
    }
  }
  for (const value of [
    null, {}, { mode: 'auto', ink: 'blue' }, { mode: 'dark', ink: '#fff' },
    { mode: 'dark', ink: 'blue', extra: true },
  ]) {
    assert.throws(() => validateAppearance(value), /valid appearance/);
  }
});

test('appearance persists locally and notifies only after an actual change', () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'capture-appearance-'));
  const settingsPath = path.join(directory, 'appearance.json');
  const changes = [];
  try {
    const appearance = createAppearanceController(settingsPath, (value) => changes.push(value));
    assert.deepEqual(appearance.getAppearance(), { mode: 'dark', ink: 'neutral' });
    assert.deepEqual(appearance.setAppearance({ mode: 'light', ink: 'green' }),
      { mode: 'light', ink: 'green' });
    assert.deepEqual(appearance.setAppearance({ mode: 'light', ink: 'green' }),
      { mode: 'light', ink: 'green' });
    assert.equal(changes.length, 1);
    assert.deepEqual(changes[0], { mode: 'light', ink: 'green' });
    assert.deepEqual(JSON.parse(fs.readFileSync(settingsPath, 'utf8')),
      { mode: 'light', ink: 'green' });
    assert.deepEqual(createAppearanceController(settingsPath, () => {}).getAppearance(),
      { mode: 'light', ink: 'green' });
    assert.throws(() => appearance.setAppearance({ mode: 'light', ink: 'purple' }),
      /valid appearance/);
    assert.equal(changes.length, 1);
    assert.deepEqual(appearance.getAppearance(), { mode: 'light', ink: 'green' });
    fs.writeFileSync(settingsPath, '{bad json', 'utf8');
    assert.deepEqual(createAppearanceController(settingsPath, () => {}).getAppearance(),
      { mode: 'dark', ink: 'neutral' });
  } finally {
    if (fs.existsSync(settingsPath)) fs.unlinkSync(settingsPath);
    fs.rmdirSync(directory);
  }
});

test('preload exposes appearance calls and a removable change listener', async () => {
  const events = new EventEmitter();
  const calls = [];
  let api;
  const ipcRenderer = {
    invoke(channel, value) {
      calls.push([channel, value]);
      return Promise.resolve(value);
    },
    on: events.on.bind(events),
    removeListener: events.removeListener.bind(events),
  };
  const source = fs.readFileSync(path.join(__dirname, '..', 'preload.js'), 'utf8');
  vm.runInNewContext(source, {
    require: () => ({ ipcRenderer, contextBridge: {
      exposeInMainWorld(_name, exposed) { api = exposed; },
    } }),
  });
  await api.getAppearance();
  await api.setAppearance({ mode: 'light', ink: 'blue' });
  assert.deepEqual(calls, [
    ['appearance:get', undefined],
    ['appearance:set', { mode: 'light', ink: 'blue' }],
  ]);
  const changes = [];
  const unsubscribe = api.onAppearanceChanged((value) => changes.push(value));
  events.emit('appearance:changed', {}, { mode: 'dark', ink: 'warm' });
  unsubscribe();
  events.emit('appearance:changed', {}, { mode: 'light', ink: 'green' });
  assert.deepEqual(changes, [{ mode: 'dark', ink: 'warm' }]);
});
