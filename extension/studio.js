// Chrome serializes each injected function separately; keep its dependencies inside it.
function scanPosting() {
  const page = new URL(location.href);
  const host = page.hostname.toLowerCase().replace(/\.$/, '');
  if (page.protocol !== 'https:' || page.username || page.password || !host.includes('.') ||
      /^\d+\.\d+\.\d+\.\d+$/.test(host) || host.includes(':') ||
      /\.(?:localhost|local|internal|lan|home|test|invalid)$/.test(host) || host.endsWith('.home.arpa')) {
    throw new Error('Open a public HTTPS job posting first.');
  }
  const controls = 'form,input,textarea,select,button,[contenteditable]:not([contenteditable="false"]),[role="textbox"]';
  function result(text, title) {
    const description = text.replace(/\r\n?/g, '\n').trim();
    if (description.length > 100000) throw new Error('Description is too long. Select a shorter passage.');
    if (description) return {url: page.href, title: (title || document.title).trim().slice(0, 300), description};
  }
  const selectError = 'Select the job description text on the posting and try again.';
  const selection = window.getSelection();
  if (selection && !selection.isCollapsed && selection.rangeCount) {
    if (document.activeElement?.closest(controls)) throw new Error(selectError);
    for (let i = 0; i < selection.rangeCount; ++i) {
      const range = selection.getRangeAt(i);
      const node = range.commonAncestorContainer;
      const root = node.nodeType === 1 ? node : node.parentElement;
      if (!root || root.closest(controls) || [...root.querySelectorAll(controls)].some(el => range.intersectsNode(el))) {
        throw new Error(selectError);
      }
    }
    const selected = result(selection.toString());
    if (selected) return selected;
  }

  const jobs = [];
  for (const script of document.querySelectorAll('script[type="application/ld+json"]')) {
    const json = script.textContent;
    if (json.length > 1000000) throw new Error(selectError);
    let data;
    try { data = JSON.parse(json); } catch { continue; }
    const nodes = [data];
    while (nodes.length) {
      const node = nodes.pop();
      if (!node || typeof node !== 'object') continue;
      const types = [].concat(node['@type'] || []);
      if (types.some(t => t === 'JobPosting' || /^https?:\/\/schema\.org\/JobPosting$/.test(String(t)))) jobs.push(node);
      else for (const child of Object.values(node)) if (child && typeof child === 'object') nodes.push(child);
    }
  }
  function matchesPage(value) {
    try {
      if (!value.trim()) return false;
      const url = new URL(value, page);
      function identity(u) {
        const params = new URLSearchParams(u.search);
        for (const key of [...params.keys()]) if (/^(?:utm_.*|gh_src|lever-source)$/i.test(key)) params.delete(key);
        params.sort();
        return `${u.origin}${u.pathname.replace(/\/$/, '')}?${params}`;
      }
      return identity(url) === identity(page);
    } catch { return false; }
  }
  const matching = jobs.filter(job => typeof job.url === 'string' && matchesPage(job.url));
  const job = matching.length === 1 ? matching[0] : jobs.length === 1 && !jobs[0].url ? jobs[0] : null;
  if (jobs.length && !job) throw new Error(selectError);
  if (job && typeof job.description === 'string') {
    // A template's contents are inert, including images and embedded documents.
    const template = document.createElement('template');
    template.innerHTML = job.description;
    template.content.querySelectorAll(`${controls},script,style,iframe,object,template,[hidden]`).forEach(el => el.remove());
    template.content.querySelectorAll('br,p,div,li,h1,h2,h3,h4,section').forEach(el => el.append('\n'));
    const structured = result(template.content.textContent, typeof job.title === 'string' ? job.title : '');
    if (structured) return structured;
  }

  const selectors = {
    'boards.greenhouse.io': '#content,.job__description',
    'job-boards.greenhouse.io': '#content,.job__description',
    'jobs.lever.co': '[data-qa="posting-description"],.posting-requirements,[data-qa="posting-closing"]',
    'jobs.eu.lever.co': '[data-qa="posting-description"],.posting-requirements,[data-qa="posting-closing"]',
    'jobs.ashbyhq.com': '.ashby-job-posting-description',
  };
  const selector = selectors[host] || (host.endsWith('.myworkdayjobs.com') && '[data-automation-id="jobPostingDescription"]');
  if (selector) {
    const parts = [];
    for (const el of document.querySelectorAll(selector)) {
      if (el.closest(controls) || el.querySelector(controls) || !el.checkVisibility({visibilityProperty: true, opacityProperty: true})) continue;
      parts.push(el.innerText);
    }
    const visible = result(parts.join('\n'));
    if (visible) return visible;
  }
  throw new Error(selectError);
}

function importPosting(description, overwriteConfirmed = false) {
  if (location.href !== 'http://127.0.0.1:8765/' || document.getElementById('login-form')?.hidden !== true ||
      document.getElementById('generate-form')?.inert !== false) throw new Error('Open and unlock local Studio first.');
  const jd = document.getElementById('job-description');
  const detach = document.getElementById('detach-job');
  if (!jd || !detach || typeof description !== 'string') throw new Error('Cannot import the job description.');
  const value = description.replace(/\r\n?/g, '\n').trim();
  if (!value || value.length > 100000) throw new Error('Invalid job description length.');
  if (jd.value && overwriteConfirmed !== true && !window.confirm('Replace the current job description with this posting?')) return false;
  detach.click();
  jd.value = value;
  jd.dispatchEvent(new Event('input', {bubbles: true}));
  return true;
}

function studioResultId() {
  if (location.href !== 'http://127.0.0.1:8765/' || document.getElementById('login-form')?.hidden !== true ||
      document.getElementById('generate-form')?.inert !== false) throw new Error('Open and unlock local Studio first.');
  return document.getElementById('resume-output')?.dataset.resultId || '';
}

async function collectResume() {
  function unlocked() {
    return location.href === 'http://127.0.0.1:8765/' && document.getElementById('login-form')?.hidden === true &&
      document.getElementById('generate-form')?.inert === false;
  }
  if (!unlocked()) throw new Error('Open and unlock local Studio first.');
  const output = document.getElementById('resume-output');
  const {markdown: text, jdHash, resultId, downloadStem} = output?.dataset || {};
  if (!text?.trim() || !/^[a-f0-9]{64}$/.test(jdHash) || !resultId) throw new Error('Generate a resume in Studio first.');
  const date = new Date();
  const day = [date.getFullYear(), String(date.getMonth() + 1).padStart(2, '0'), String(date.getDate()).padStart(2, '0')].join('-');
  const stem = typeof downloadStem === 'string' && /^[A-Za-z0-9][A-Za-z0-9_-]{0,119}$/.test(downloadStem)
    ? downloadStem : `Candidate_Resume_${day}`;
  const options = {credentials: 'same-origin', redirect: 'error', cache: 'no-store'};
  const session = await fetch('/session', options);
  if (!session.ok) throw new Error('Unlock local Studio first.');
  const {csrf_token: token} = await session.json();
  if (typeof token !== 'string' || !token) throw new Error('Unlock local Studio first.');
  const response = await fetch('/api/download/pdf', {...options, method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-CSRF-Token': token},
    body: JSON.stringify({markdown: text, download_stem: stem})});
  if (!response.ok || response.headers.get('content-type')?.split(';')[0].trim().toLowerCase() !== 'application/pdf' || !response.body) {
    throw new Error('Studio PDF export failed.');
  }
  const limit = 2 * 1024 * 1024;
  const reader = response.body.getReader();
  const chunks = [];
  let size = 0;
  if (Number(response.headers.get('content-length')) > limit) {
    await reader.cancel();
    throw new Error('Studio PDF exceeds 2 MiB.');
  }
  while (true) {
    const {value, done} = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > limit) { await reader.cancel(); throw new Error('Studio PDF exceeds 2 MiB.'); }
    chunks.push(value);
  }
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length; }
  if (String.fromCharCode(...bytes.subarray(0, 5)) !== '%PDF-') throw new Error('Invalid Studio PDF.');
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  const sha256 = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join('');
  let binary = '';
  for (let i = 0; i < size; i += 8192) binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
  if (!unlocked() || output.dataset.resultId !== resultId || output.dataset.downloadStem !== downloadStem) {
    throw new Error('Studio result changed. Review again.');
  }
  return {text, base64: btoa(binary), sha256, name: `${stem}.pdf`, jdHash, resultId};
}
