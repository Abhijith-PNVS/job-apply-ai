'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { validLength, canEdit, stopReason } = require('../resume.js');

const ui = path.resolve(__dirname, '..');

test('resume text validation uses the Studio length boundary', () => {
  assert.equal(validLength(' '.repeat(5) + 'x'.repeat(39)), false);
  assert.equal(validLength(' '.repeat(5) + 'x'.repeat(40)), true);
  assert.equal(validLength('x'.repeat(100001)), false);
});

test('running, uncertain and saving states keep inputs locked', () => {
  for (const state of ['running', 'uncertain', 'saving']) assert.equal(canEdit(state), false);
  for (const state of ['editing', 'stopped', 'ready']) assert.equal(canEdit(state), true);
});

test('review stop reasons are not converted into a pass', () => {
  assert.equal(stopReason('revision_limit_reached'), 'Revision limit reached.');
  assert.equal(stopReason('review_stalled'), 'Review stopped after no further improvement.');
  assert.equal(stopReason('unknown_reason'), 'unknown_reason');
});

test('Interview is empty and renderer never fetches candidate data directly', () => {
  const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8');
  const resume = fs.readFileSync(path.join(ui, 'resume.js'), 'utf8');
  assert.match(html, /<main id="panel-interview"[^>]*><\/main>/);
  assert.doesNotMatch(resume, /\b(fetch|XMLHttpRequest|innerHTML)\b/);
  assert.ok(resume.indexOf("addEventListener('submit'") < resume.indexOf("invoke('generate_resume'"));
});

test('switching away from Settings waits for a pending shortcut start', () => {
  const main = fs.readFileSync(path.join(ui, 'main.js'), 'utf8');
  assert.match(main, /let recordingStart = null/);
  assert.match(main, /recordingStart = start\.then/);
  assert.ok(main.indexOf('await recordingStart') < main.indexOf("if (activeTab === 'settings' && recording)"));
});
