'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createProtectionController } = require('../protection');
const { windowOptionsFor } = require('../window-options');

function fakeWindow() {
  let protectedState = false;
  return {
    setContentProtection(value) { protectedState = value; },
    isContentProtected() { return protectedState; },
  };
}

test('Windows protection can be enabled and disabled', () => {
  const controller = createProtectionController(fakeWindow(), 'win32');
  assert.deepEqual(controller.getStatus(), { platform: 'win32', supported: true, enabled: false });
  assert.deepEqual(controller.setProtection(true), { platform: 'win32', supported: true, enabled: true });
  assert.deepEqual(controller.setProtection(false), { platform: 'win32', supported: true, enabled: false });
});

test('macOS reports the setting through the same API', () => {
  const controller = createProtectionController(fakeWindow(), 'darwin');
  assert.equal(controller.setProtection(true).enabled, true);
});

test('unsupported platforms cannot request protection', () => {
  const controller = createProtectionController(fakeWindow(), 'linux');
  assert.deepEqual(controller.getStatus(), { platform: 'linux', supported: false, enabled: false });
  assert.throws(() => controller.setProtection(true), /supported only/);
});

test('non-boolean settings are rejected', () => {
  const controller = createProtectionController(fakeWindow(), 'win32');
  assert.throws(() => controller.setProtection('true'), TypeError);
});

test('reported state comes from the window, not the requested value', () => {
  const controller = createProtectionController({
    setContentProtection() {},
    isContentProtected() { return false; },
  }, 'win32');
  assert.equal(controller.setProtection(true).enabled, false);
});

test('Windows uses a layered window for capture protection', () => {
  assert.deepEqual(windowOptionsFor('win32'), { skipTaskbar: true, minimizable: false, opacity: 1 });
});

test('other platforms keep their normal window controls', () => {
  assert.deepEqual(windowOptionsFor('darwin'), {});
  assert.deepEqual(windowOptionsFor('linux'), {});
});
