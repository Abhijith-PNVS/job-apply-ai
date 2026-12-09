'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { moveVisibleWindow } = require('../window-position');

function windowAt(x, y, width, height, visible) {
  const bounds = { x, y, width, height };
  return {
    isDestroyed: () => false,
    isVisible: () => visible,
    getBounds: () => ({ ...bounds }),
    setPosition(nextX, nextY) { bounds.x = nextX; bounds.y = nextY; },
    bounds,
  };
}

test('arrow movement chooses the visible window and stays inside its display', () => {
  const main = windowAt(40, 40, 100, 100, true);
  const bubble = windowAt(150, 100, 40, 40, false);
  const screen = { getDisplayMatching: () => ({ workArea: { x: 0, y: 0, width: 200, height: 160 } }) };
  moveVisibleWindow(main, bubble, screen, 24, 0);
  assert.deepEqual([main.bounds.x, main.bounds.y], [64, 40]);
  moveVisibleWindow(main, bubble, screen, 1000, 1000);
  assert.deepEqual([main.bounds.x, main.bounds.y], [100, 60]);
  main.isVisible = () => false;
  bubble.isVisible = () => true;
  moveVisibleWindow(main, bubble, screen, 24, 24);
  assert.deepEqual([bubble.bounds.x, bubble.bounds.y], [160, 120]);
  moveVisibleWindow(main, bubble, screen, -1000, -1000);
  assert.deepEqual([bubble.bounds.x, bubble.bounds.y], [0, 0]);
  bubble.isVisible = () => false;
  moveVisibleWindow(main, bubble, screen, 24, 24);
  assert.deepEqual([main.bounds.x, main.bounds.y], [100, 60]);
});
