'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { moveBubble } = require('../bubble-position');

function fixture(bounds = { x: 100, y: 100, width: 68, height: 68 },
  workArea = { x: 0, y: 0, width: 300, height: 200 }) {
  const sender = {};
  const bubble = {
    webContents: sender,
    getBounds: () => ({ ...bounds }),
    setPosition(x, y) { bounds.x = x; bounds.y = y; },
  };
  const screen = { getDisplayMatching: () => ({ workArea }) };
  return { bubble, screen, bounds, event: { sender } };
}

test('only the restore icon may move its window, using finite numeric deltas', () => {
  const { bubble, screen, bounds, event } = fixture();
  assert.throws(() => moveBubble({ sender: {} }, bubble, screen, 5, 5), /restore icon/);
  assert.throws(() => moveBubble(event, null, screen, 5, 5), /restore icon/);
  for (const invalid of [NaN, Infinity, -Infinity, '5', null, undefined]) {
    assert.throws(() => moveBubble(event, bubble, screen, invalid, 0), /finite numeric/);
    assert.throws(() => moveBubble(event, bubble, screen, 0, invalid), /finite numeric/);
  }
  assert.deepEqual(bounds, { x: 100, y: 100, width: 68, height: 68 });
});

test('movement stays inside the matched display work area', () => {
  const { bubble, screen, bounds, event } = fixture();
  moveBubble(event, bubble, screen, 45, -125);
  assert.deepEqual([bounds.x, bounds.y], [145, 0]);
  moveBubble(event, bubble, screen, 10000, 10000);
  assert.deepEqual([bounds.x, bounds.y], [232, 132]);
  moveBubble(event, bubble, screen, -10000, -10000);
  assert.deepEqual([bounds.x, bounds.y], [0, 0]);

  const secondary = fixture({ x: -100, y: -100, width: 68, height: 68 },
    { x: -500, y: -300, width: 500, height: 300 });
  moveBubble(secondary.event, secondary.bubble, secondary.screen, -1000, -1000);
  assert.deepEqual([secondary.bounds.x, secondary.bounds.y], [-500, -300]);
});

test('preload exposes bubble movement through IPC', async () => {
  const calls = [];
  let api;
  const source = fs.readFileSync(path.join(__dirname, '..', 'preload.js'), 'utf8');
  vm.runInNewContext(source, { require: () => ({
    ipcRenderer: { invoke: (...args) => { calls.push(args); return Promise.resolve(); } },
    contextBridge: { exposeInMainWorld: (_name, exposed) => { api = exposed; } },
  }) });
  await api.moveBubble(5, -3);
  assert.deepEqual(calls, [['capture-protection:bubble:move', 5, -3]]);
});
