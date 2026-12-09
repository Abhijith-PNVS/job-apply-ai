'use strict';

function moveVisibleWindow(mainWindow, bubbleWindow, screen, dx, dy) {
  const bubbleVisible = bubbleWindow && !bubbleWindow.isDestroyed() && bubbleWindow.isVisible();
  const target = bubbleVisible ? bubbleWindow : mainWindow;
  if (!target || target.isDestroyed() || !target.isVisible()) return;
  const bounds = target.getBounds();
  const area = screen.getDisplayMatching(bounds).workArea;
  target.setPosition(
    Math.min(Math.max(bounds.x + dx, area.x), area.x + Math.max(0, area.width - bounds.width)),
    Math.min(Math.max(bounds.y + dy, area.y), area.y + Math.max(0, area.height - bounds.height)));
}

module.exports = { moveVisibleWindow };
