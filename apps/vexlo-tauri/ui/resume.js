'use strict';

function validLength(value) {
  return value.trim().length >= 40 && value.trim().length <= 100000;
}

function canEdit(state) {
  return !['running', 'uncertain', 'saving'].includes(state);
}

function stopReason(value) {
  return ({
    score_threshold_reached: 'Review threshold reached.',
    revision_limit_reached: 'Revision limit reached.',
    review_stalled: 'Review stopped after no further improvement.',
  })[value] || value || '';
}

if (typeof module !== 'undefined') module.exports = { validLength, canEdit, stopReason };

if (typeof document !== 'undefined') {
  const invoke = window.vexloInvoke;
  const el = (id) => document.getElementById(id);
  let sourceMode = 'file';
  let sourceFile = null;
  let studioReady = false;
  let connecting = false;
  let initialized = false;
  let pending = false;
  let saving = false;
  let invalidating = false;
  let invalidationFailed = false;
  let statusPoll = null;
  let closePromptActive = false;
  let run = { state: 'editing' };

  function errorText(error) {
    return error && typeof error.message === 'string' ? error.message : String(error);
  }

  function status(node, text, failed = false) {
    node.textContent = text;
    node.dataset.error = String(failed);
  }

  function source(method) {
    sourceMode = method;
    el('source-file-mode').setAttribute('aria-pressed', String(method === 'file'));
    el('source-text-mode').setAttribute('aria-pressed', String(method === 'text'));
    el('source-file-area').hidden = method !== 'file';
    el('source-text-area').hidden = method !== 'text';
    el('source-error').textContent = '';
  }

  function refreshFile() {
    el('source-pick').hidden = Boolean(sourceFile);
    el('source-file-row').hidden = !sourceFile;
    if (!sourceFile) return;
    el('source-file-name').textContent = sourceFile.basename;
    el('source-file-size').textContent = `${Math.max(1, Math.round(sourceFile.size / 1024))} KB`;
  }

  function clearResult() {
    el('result-view').hidden = true;
    el('empty-preview').hidden = false;
    el('target-role').textContent = '';
    el('resume-preview').textContent = '';
    el('review-list').replaceChildren();
    el('review-details').open = false;
    el('save-status').textContent = '';
  }

  function appendList(title, values) {
    if (!values.length) return;
    const heading = document.createElement('h4');
    heading.textContent = title;
    const list = document.createElement('ul');
    for (const value of values) {
      const item = document.createElement('li');
      item.textContent = value;
      list.append(item);
    }
    el('review-list').append(heading, list);
  }

  function renderReview(view) {
    const review = view.review || {};
    el('review-score').textContent = Number.isFinite(review.score) ? `Technical score: ${review.score}/100` : 'Technical score: not supplied';
    el('review-coverage').textContent = Number.isFinite(view.coverage) ? `JD coverage: ${view.coverage}%` : 'JD coverage: not supplied';
    el('review-verdict').textContent = review.verdict ? `Verdict: ${review.verdict}` : 'Verdict: not supplied';
    el('review-revisions').textContent = Number.isInteger(view.revisions) ? `Revisions: ${view.revisions}` : '';
    el('review-stop').textContent = stopReason(view.stop_reason);
    el('review-list').replaceChildren();
    appendList('Findings', Array.isArray(review.findings) ? review.findings.filter((value) => typeof value === 'string') : []);
    appendList('Requirements', Array.isArray(review.requirements) ? review.requirements
      .filter((item) => item && typeof item.text === 'string')
      .map((item) => [item.text, item.coverage, item.reason].filter(Boolean).join(' - ')) : []);
    appendList('Core gaps', Array.isArray(view.gaps) ? view.gaps.filter((value) => typeof value === 'string') : []);
    el('review-details').hidden = !el('review-list').childElementCount;
  }

  function renderRun(view, announcement = '') {
    run = view || { state: 'editing' };
    const state = run.state || 'editing';
    const editable = canEdit(state) && !pending && !saving && !invalidating;
    for (const id of ['source-file-mode', 'source-text-mode', 'source-pick', 'source-replace', 'resume-text', 'job-description']) el(id).disabled = !editable;
    el('generate-button').disabled = !editable || !studioReady || state === 'ready' || invalidationFailed;
    el('clear-draft').disabled = !editable;
    el('recovery-actions').hidden = state !== 'uncertain';
    el('recover-run').disabled = state !== 'uncertain' || !run.can_recover;
    if (state === 'ready' && typeof run.result_id === 'string' && typeof run.plain_text === 'string') {
      el('empty-preview').hidden = true;
      el('result-view').hidden = false;
      el('target-role').textContent = run.target_role || '';
      el('resume-preview').textContent = run.plain_text;
      renderReview(run);
    } else clearResult();
    el('save-result').disabled = state !== 'ready' || !run.result_id || saving;
    el('save-format').disabled = state !== 'ready' || saving;
    const label = announcement || run.message || ({
      editing: '',
      running: 'Generating resumeâ€¦',
      uncertain: 'The response was lost. Choose recovery or discard; no automatic retry was made.',
      stopped: 'This attempt stopped. Correct the issue and choose Generate to try again.',
      saving: 'Saving resultâ€¦',
      ready: 'Draft ready. Review it before saving.',
    })[state] || '';
    el('run-status').dataset.state = state;
    status(el('run-status'), label, state === 'stopped' || state === 'uncertain');
    if (statusPoll) clearTimeout(statusPoll);
    statusPoll = state === 'running' && !pending ? setTimeout(async () => {
      statusPoll = null;
      try { renderRun(await invoke('run_status')); }
      catch (error) { status(el('run-status'), `Unable to read run state: ${errorText(error)}`, true); }
    }, 1000) : null;
  }

  async function markEdited() {
    if (!['ready', 'stopped'].includes(run.state) || invalidating) return;
    clearResult();
    run = { state: 'editing' };
    invalidating = true;
    renderRun(run, 'Inputs changed; the previous result is no longer available for saving.');
    try {
      renderRun(await invoke('invalidate_result'), 'Inputs changed. Generate a new draft when ready.');
      invalidationFailed = false;
    } catch (error) {
      invalidationFailed = true;
      status(el('run-status'), `Unable to clear the previous result: ${errorText(error)}. Clear draft to continue.`, true);
    } finally {
      invalidating = false;
      renderRun(run, el('run-status').textContent);
    }
  }

  async function pickFile() {
    try {
      const picked = await invoke('pick_source');
      if (picked.cancelled) return;
      sourceFile = picked;
      source('file');
      refreshFile();
      markEdited();
      status(el('run-status'), `Selected ${picked.basename}.`);
    } catch (error) { status(el('source-error'), `Unable to choose file: ${errorText(error)}`, true); }
  }

  el('source-file-mode').addEventListener('click', () => {
    if (sourceMode === 'file') return;
    source('file');
    markEdited();
  });
  el('source-text-mode').addEventListener('click', () => {
    if (sourceMode === 'text') return;
    source('text');
    markEdited();
  });
  el('source-pick').addEventListener('click', pickFile);
  el('source-replace').addEventListener('click', pickFile);
  el('resume-text').addEventListener('input', () => { el('source-error').textContent = ''; markEdited(); });
  el('job-description').addEventListener('input', () => { el('job-error').textContent = ''; markEdited(); });

  async function connect() {
    if (connecting) return;
    connecting = true;
    el('studio-connect').disabled = true;
    status(el('studio-status'), 'Checking local Resume Studioâ€¦');
    try {
      const connection = await invoke('connect_studio');
      studioReady = connection.status === 'ready';
      status(el('studio-status'), studioReady ? 'Local Resume Studio is ready.'
        : connection.message || 'Start local Resume Studio, then choose Connect.', !studioReady);
    } catch (error) {
      studioReady = false;
      status(el('studio-status'), `Studio unavailable: ${errorText(error)}`, true);
    } finally {
      connecting = false;
      el('studio-connect').disabled = false;
      renderRun(run, el('run-status').textContent);
    }
  }

  el('studio-connect').addEventListener('click', connect);

  el('resume-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    if (pending || !studioReady || !canEdit(run.state) || run.state === 'ready' || invalidating || invalidationFailed) return;
    el('source-error').textContent = '';
    el('job-error').textContent = '';
    const jobDescription = el('job-description').value.trim();
    const resumeText = el('resume-text').value.trim();
    if (!validLength(jobDescription)) el('job-error').textContent = 'Enter a job description of 40â€“100,000 characters.';
    if (sourceMode === 'file' && !sourceFile) el('source-error').textContent = 'Choose a resume file.';
    if (sourceMode === 'text' && !validLength(resumeText)) el('source-error').textContent = 'Enter resume text of 40â€“100,000 characters.';
    if (el('job-error').textContent || el('source-error').textContent) return;
    pending = true;
    renderRun({ state: 'running' });
    try {
      const selected = sourceMode === 'file' ? { file_id: sourceFile.file_id } : { text: resumeText };
      renderRun(await invoke('generate_resume', { source: selected, job_description: jobDescription }));
    } catch (error) {
      try { renderRun(await invoke('run_status'), `Generation failed: ${errorText(error)}`); }
      catch { renderRun({ state: 'stopped', message: `Generation failed: ${errorText(error)}` }); }
    } finally {
      pending = false;
      renderRun(run, el('run-status').textContent);
    }
  });

  el('recover-run').addEventListener('click', async () => {
    if (run.state !== 'uncertain' || !run.can_recover || pending) return;
    if (!window.confirm('Recovery reuses the same operation ID, but a Studio restart may run and bill again. Recover?')) return;
    pending = true;
    renderRun({ state: 'running' });
    try { renderRun(await invoke('recover_run')); }
    catch (error) { renderRun({ state: 'uncertain', can_recover: true, message: `Recovery failed: ${errorText(error)}` }); }
    finally { pending = false; renderRun(run, el('run-status').textContent); }
  });

  el('discard-run').addEventListener('click', async () => {
    if (run.state !== 'uncertain') return;
    if (!window.confirm('The original run may have completed and may have been billed. Discard its recovery state?')) return;
    try { renderRun(await invoke('discard_run', { confirm: true }), 'Uncertain run discarded. Inputs are still here.'); }
    catch (error) { status(el('run-status'), `Unable to discard: ${errorText(error)}`, true); }
  });

  el('clear-draft').addEventListener('click', async () => {
    if (!canEdit(run.state) || pending || saving) return;
    if ((sourceFile || el('resume-text').value || el('job-description').value || run.state === 'ready') &&
        !window.confirm('Clear the source, job description and current result from this desktop session?')) return;
    try {
      renderRun(await invoke('clear_draft'));
      sourceFile = null;
      el('resume-text').value = '';
      el('job-description').value = '';
      el('source-error').textContent = '';
      el('job-error').textContent = '';
      source('file');
      refreshFile();
      invalidationFailed = false;
    } catch (error) { status(el('run-status'), `Unable to clear draft: ${errorText(error)}`, true); }
  });

  el('save-format').addEventListener('change', () => { el('save-result').textContent = `Save ${el('save-format').value.toUpperCase()}`; });
  el('save-result').addEventListener('click', async () => {
    if (run.state !== 'ready' || !run.result_id || saving) return;
    const resultId = run.result_id;
    const format = el('save-format').value;
    saving = true;
    renderRun(run);
    status(el('save-status'), 'Saving resultâ€¦');
    try {
      const saved = await invoke('save_result', { result_id: resultId, format });
      status(el('save-status'), saved.status === 'saved' ? 'Saved.' : 'Save cancelled.');
    } catch (error) { status(el('save-status'), `Unable to save: ${errorText(error)}`, true); }
    finally {
      saving = false;
      try { renderRun(await invoke('run_status')); }
      catch { renderRun(run); }
    }
  });

  document.addEventListener('vexlo:tab', async (event) => {
    if (event.detail.name !== 'resume' || initialized) return;
    initialized = true;
    try { renderRun(await invoke('run_status')); }
    catch (error) { status(el('run-status'), `Unable to restore run state: ${errorText(error)}`, true); }
    await connect();
  });

  if (window.__TAURI__.event?.listen) {
    window.__TAURI__.event.listen('close-confirmation-requested', async (event) => {
      if (closePromptActive) return;
      closePromptActive = true;
      try {
        const state = event.payload?.state;
        const warning = state === 'running'
          ? 'Generation may continue and may be billed after closing. Closing loses desktop recovery state. Close VEXLO?'
          : 'The run may have completed and may have been billed. Closing loses desktop recovery state. Close VEXLO?';
        if (window.confirm(warning)) await invoke('confirm_close');
      } catch (error) {
        status(el('run-status'), `Unable to close: ${errorText(error)}`, true);
      } finally { closePromptActive = false; }
    });
  }

  source('file');
  refreshFile();
  renderRun(run);
}
