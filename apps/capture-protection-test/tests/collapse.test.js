'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createCollapseController } = require('../collapse');
const { createProtectionController } = require('../protection');

function harness() {
  const calls = [];
  let mainVisible = true;
  let bubbleVisible = false;
  let mainProtected = false;
  let bubbleProtected = false;
  let bubbleDestroyed = false;
  let bubbleAcceptsProtection = true;
  const mainWindow = {
    isDestroyed: () => false,
    isVisible: () => mainVisible,
    hide() { calls.push('main.hide'); mainVisible = false; },
    show() { calls.push('main.show'); mainVisible = true; },
    focus() { calls.push('main.focus'); },
    setContentProtection(value) { mainProtected = value; },
    isContentProtected: () => mainProtected,
  };
  const bubbleWindow = {
    isDestroyed: () => bubbleDestroyed,
    isVisible: () => bubbleVisible,
    hide() { calls.push('bubble.hide'); bubbleVisible = false; },
    show() { calls.push('bubble.show'); bubbleVisible = true; },
    focus() { calls.push('bubble.focus'); },
    setContentProtection(value) {
      calls.push(`bubble.protect:${value}`);
      if (bubbleAcceptsProtection) bubbleProtected = value;
    },
    isContentProtected: () => bubbleProtected,
  };
  const controller = createCollapseController(
    mainWindow, bubbleWindow, createProtectionController(mainWindow, 'win32'));
  return {
    calls, controller,
    get mainVisible() { return mainVisible; },
    get bubbleVisible() { return bubbleVisible; },
    get bubbleProtected() { return bubbleProtected; },
    destroyBubble() { bubbleDestroyed = true; },
    rejectProtection() { bubbleAcceptsProtection = false; bubbleProtected = false; },
  };
}

test('collapse protects the icon before showing it, then clicking it restores the main window', () => {
  const state = harness();
  state.controller.setProtection(true);
  state.calls.length = 0;
  state.controller.collapse();
  assert.deepEqual(state.calls.slice(0, 3), ['bubble.protect:true', 'main.hide', 'bubble.show']);
  assert.equal(state.mainVisible, false);
  assert.equal(state.bubbleVisible, true);
  assert.equal(state.bubbleProtected, true);
  state.controller.expand();
  assert.equal(state.mainVisible, true);
  assert.equal(state.bubbleVisible, false);
});

test('protection toggles stay synchronized while collapsed', () => {
  const state = harness();
  state.controller.collapse();
  assert.equal(state.bubbleProtected, false);
  state.controller.setProtection(true);
  assert.equal(state.bubbleProtected, true);
  state.controller.setProtection(false);
  assert.equal(state.bubbleProtected, false);
  assert.equal(state.bubbleVisible, true);
});

test('failed icon protection restores the main window instead of exposing an unprotected icon', () => {
  const state = harness();
  state.controller.collapse();
  state.rejectProtection();
  assert.throws(() => state.controller.setProtection(true), /did not accept/);
  assert.equal(state.bubbleVisible, false);
  assert.equal(state.mainVisible, true);
});

test('collapse failure and closed icon leave the main window recoverable', () => {
  const state = harness();
  state.controller.setProtection(true);
  state.rejectProtection();
  assert.throws(() => state.controller.collapse(), /did not accept/);
  assert.equal(state.mainVisible, true);
  assert.equal(state.bubbleVisible, false);
  const closed = harness();
  closed.controller.collapse();
  closed.destroyBubble();
  closed.controller.expand();
  assert.equal(closed.mainVisible, true);
});
