'use strict';

function windowOptionsFor(platform) {
  // Electron uses opacity: 1 to enable WS_EX_LAYERED for Windows capture exclusion.
  return platform === 'win32'
    ? { skipTaskbar: true, minimizable: false, opacity: 1 }
    : {};
}

module.exports = { windowOptionsFor };
