'use strict';

const fs = require('node:fs');
const path = require('node:path');

const DEFAULT_APPEARANCE = Object.freeze({ mode: 'dark', ink: 'neutral' });
const MODES = new Set(['dark', 'light']);
const INKS = new Set(['neutral', 'blue', 'green', 'warm']);

function validateAppearance(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value) ||
      Object.keys(value).sort().join(',') !== 'ink,mode' ||
      !MODES.has(value.mode) || !INKS.has(value.ink)) {
    throw new Error('Choose a valid appearance mode and text color.');
  }
  return { mode: value.mode, ink: value.ink };
}

function loadAppearance(settingsPath) {
  try {
    return validateAppearance(JSON.parse(fs.readFileSync(settingsPath, 'utf8')));
  } catch {
    return { ...DEFAULT_APPEARANCE };
  }
}

function saveAppearance(settingsPath, appearance) {
  fs.mkdirSync(path.dirname(settingsPath), { recursive: true });
  const temporaryPath = `${settingsPath}.${process.pid}.tmp`;
  try {
    fs.writeFileSync(temporaryPath, JSON.stringify(appearance), 'utf8');
    fs.renameSync(temporaryPath, settingsPath);
  } finally {
    if (fs.existsSync(temporaryPath)) fs.unlinkSync(temporaryPath);
  }
}

function createAppearanceController(settingsPath, onChange) {
  let appearance = loadAppearance(settingsPath);

  function getAppearance() {
    return { ...appearance };
  }

  function setAppearance(value) {
    const next = validateAppearance(value);
    if (next.mode === appearance.mode && next.ink === appearance.ink) return getAppearance();
    saveAppearance(settingsPath, next);
    appearance = next;
    onChange(getAppearance());
    return getAppearance();
  }

  return { getAppearance, setAppearance };
}

module.exports = { createAppearanceController, validateAppearance };
