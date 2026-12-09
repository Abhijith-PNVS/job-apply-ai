'use strict';

function moveBubble(event, bubbleWindow, screen, dx, dy) {
  if (!bubbleWindow || event.sender !== bubbleWindow.webContents) {
    throw new Error('Request did not come from the restore icon.');
  }
  if (!Number.isFinite(dx) || !Number.isFinite(dy)) {
    throw new TypeError('Bubble movement must use finite numeric deltas.');
  }
  const bounds = bubbleWindow.getBounds();
  const area = screen.getDisplayMatching(bounds).workArea;
  const x = Math.min(Math.max(Math.round(bounds.x + dx), area.x), area.x + area.width - bounds.width);
  const y = Math.min(Math.max(Math.round(bounds.y + dy), area.y), area.y + area.height - bounds.height);
  bubbleWindow.setPosition(x, y);
}

module.exports = { moveBubble };
