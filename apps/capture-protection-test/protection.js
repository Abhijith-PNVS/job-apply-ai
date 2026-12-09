'use strict';

const SUPPORTED_PLATFORMS = new Set(['win32', 'darwin']);

function createProtectionController(window, platform = process.platform) {
  const supported = SUPPORTED_PLATFORMS.has(platform);

  function getStatus() {
    return {
      platform,
      supported,
      enabled: supported && window.isContentProtected(),
    };
  }

  function setProtection(enabled) {
    if (typeof enabled !== 'boolean') {
      throw new TypeError('Capture protection setting must be a boolean.');
    }
    if (!supported) {
      throw new Error('Capture protection is supported only on Windows and macOS.');
    }
    window.setContentProtection(enabled);
    return getStatus();
  }

  return { getStatus, setProtection };
}

module.exports = { createProtectionController };
