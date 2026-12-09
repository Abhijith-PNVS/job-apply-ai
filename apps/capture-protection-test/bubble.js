'use strict';

const restoreButton = document.getElementById('restore-button');
let drag = null;
let suppressClick = false;

restoreButton.addEventListener('pointerdown', (event) => {
  if (event.button !== 0) return;
  suppressClick = false;
  drag = { id: event.pointerId, x: event.screenX, y: event.screenY, moved: false };
  restoreButton.setPointerCapture(event.pointerId);
});

restoreButton.addEventListener('pointermove', (event) => {
  if (!drag || event.pointerId !== drag.id) return;
  const dx = event.screenX - drag.x;
  const dy = event.screenY - drag.y;
  if (!drag.moved && Math.hypot(dx, dy) < 6) return;
  drag.moved = true;
  drag.x = event.screenX;
  drag.y = event.screenY;
  if (dx || dy) window.captureProtection.moveBubble(dx, dy).catch(() => {});
});

function finishDrag(event) {
  if (!drag || event.pointerId !== drag.id) return;
  suppressClick = drag.moved;
  drag = null;
}

restoreButton.addEventListener('pointerup', finishDrag);
restoreButton.addEventListener('pointercancel', finishDrag);
restoreButton.addEventListener('click', (event) => {
  if (suppressClick && event.detail !== 0) {
    suppressClick = false;
    return;
  }
  suppressClick = false;
  window.captureProtection.expand();
});

function renderAppearance({ mode, ink }) {
  document.documentElement.dataset.mode = mode;
  document.documentElement.dataset.ink = ink;
}

window.captureProtection.onAppearanceChanged(renderAppearance);
window.captureProtection.getAppearance().then(renderAppearance).catch(() => {});
