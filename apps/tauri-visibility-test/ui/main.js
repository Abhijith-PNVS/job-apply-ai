const { invoke } = window.__TAURI__.core;
const windowHandle = window.__TAURI__.window.getCurrentWindow();
const buttons = [...document.querySelectorAll('button')];
const status = document.getElementById('status');
const history = document.getElementById('history');

function describe(affinity) {
  return affinity === 0x11 ? 'Windows reports capture exclusion (0x11)'
    : affinity === 0x1 ? 'Windows reports monitor-only (0x1)'
    : affinity === 0 ? 'capturable (0x0)'
    : `unknown affinity (0x${affinity.toString(16)})`;
}

async function run(action) {
  buttons.forEach(button => { button.disabled = true; });
  try {
    await action();
  } catch (error) {
    status.textContent = `Test failed: ${error}`;
  } finally {
    buttons.forEach(button => { button.disabled = false; });
  }
}

document.getElementById('protect').addEventListener('click', () => run(async () => {
  await windowHandle.setContentProtected(true);
  status.textContent = `Protection on: ${describe(await invoke('get_affinity'))}`;
}));

document.getElementById('unprotect').addEventListener('click', () => run(async () => {
  await windowHandle.setContentProtected(false);
  status.textContent = `Protection off: ${describe(await invoke('get_affinity'))}`;
}));

document.getElementById('cycle').addEventListener('click', () => run(async () => {
  const before = await invoke('get_affinity');
  status.textContent = 'Window hidden; restoring in one second…';
  const after = await invoke('hide_then_show');
  status.textContent = `After hide/show: ${describe(after)}`;
  history.textContent = `Before: ${describe(before)} → after: ${describe(after)}. ${before === after ? 'Affinity unchanged.' : 'Affinity changed.'} Check the actual screen share for a black rectangle.`;
}));

document.getElementById('park').addEventListener('click', () => run(async () => {
  const before = await invoke('get_affinity');
  status.textContent = 'Window moved off-screen; restoring in one second…';
  const positions = await invoke('park_then_restore');
  const after = await invoke('get_affinity');
  status.textContent = `After off-screen park: ${describe(after)}`;
  history.textContent = `${positions}. Before: ${describe(before)} → after: ${describe(after)}. Check the actual screen share for a black rectangle.`;
}));

invoke('get_affinity').then(
  affinity => { status.textContent = `Initial state: ${describe(affinity)}`; },
  error => { status.textContent = `Affinity read failed: ${error}`; },
);
