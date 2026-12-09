'use strict';

const invoke = (command, args) => window.__TAURI__.core.invoke(command, args);
const restore = document.getElementById('restore');
let drag = null;
let suppressClick = false;
let queuedX = 0;
let queuedY = 0;
let moving = false;

async function moveQueued() {
  if (moving) return;
  moving = true;
  try {
    while (queuedX || queuedY) {
      const dx = queuedX;
      const dy = queuedY;
      queuedX = 0;
      queuedY = 0;
      await invoke('move_bubble', { dx, dy });
    }
  } catch {
    queuedX = 0;
    queuedY = 0;
  } finally { moving = false; }
}

restore.addEventListener('pointerdown', (event) => {
  if (event.button !== 0) return;
  drag = { id: event.pointerId, x: event.screenX, y: event.screenY, moved: false };
  suppressClick = false;
  restore.setPointerCapture(event.pointerId);
});
restore.addEventListener('pointermove', (event) => {
  if (!drag || event.pointerId !== drag.id) return;
  const dx = event.screenX - drag.x;
  const dy = event.screenY - drag.y;
  if (!drag.moved && Math.hypot(dx, dy) < 6) return;
  drag.moved = true;
  drag.x = event.screenX;
  drag.y = event.screenY;
  queuedX += dx;
  queuedY += dy;
  moveQueued();
});
function endDrag(event) {
  if (!drag || event.pointerId !== drag.id) return;
  suppressClick = drag.moved;
  drag = null;
}
restore.addEventListener('pointerup', endDrag);
restore.addEventListener('pointercancel', endDrag);
restore.addEventListener('click', async (event) => {
  if (suppressClick && event.detail !== 0) { suppressClick = false; return; }
  suppressClick = false;
  try { await invoke('expand'); }
  catch (error) { restore.title = `Unable to restore: ${error?.message || error}`; }
});

function appearance(value) {
  if (value && ['dark', 'light'].includes(value.mode) && ['neutral', 'blue', 'green', 'warm'].includes(value.ink)) {
    document.documentElement.dataset.mode = value.mode;
    document.documentElement.dataset.ink = value.ink;
  }
}
invoke('get_appearance').then(appearance).catch(() => {});
window.addEventListener('focus', () => invoke('get_appearance').then(appearance).catch(() => {}));
if (window.__TAURI__.event?.listen) window.__TAURI__.event.listen('appearance-changed', (event) => appearance(event.payload));
