function applicationForm(command, payload) {
  // executeScript serializes this function. Only its isolated world's global survives calls.
  const slot = Symbol.for('jobApply.applicationForm.plan');
  const fail = (message) => { throw new Error(message); };
  const secure = () => window === top && isSecureContext && location.protocol === 'https:' &&
    !new URL(location.href).username && !new URL(location.href).password;
  const key = (s) => s.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').trim().toLowerCase()
    .replace(/\s*\(required\)|\s*\(optional\)|[*:]/g, '').replace(/[\s/_-]+/g, ' ').trim();
  const names = new Map(Object.entries({
    'name': 'name', 'full name': 'name', 'first name': 'first_name', 'given name': 'first_name',
    'last name': 'last_name', 'family name': 'last_name', 'surname': 'last_name',
    'email': 'email', 'e mail': 'email', 'email address': 'email', 'e mail address': 'email',
    'phone': 'phone', 'phone number': 'phone', 'telephone': 'phone', 'mobile phone': 'phone',
    'linkedin': 'linkedin', 'linkedin profile': 'linkedin', 'linkedin url': 'linkedin',
    'linkedin profile url': 'linkedin', 'resume': 'resume', 'cv': 'resume', 'resume cv': 'resume',
    'upload resume': 'resume', 'upload your resume': 'resume', 'curriculum vitae': 'resume'
  }));
  const types = {name: ['text'], first_name: ['text'], last_name: ['text'], email: ['text', 'email'],
    phone: ['text', 'tel'], linkedin: ['text', 'url'], resume: ['file']};
  const autocomplete = {name: 'name', first_name: 'given-name', last_name: 'family-name',
    email: 'email', phone: 'tel', linkedin: 'url'};
  const sensitive = /password|passcode|social.?security|\bssn\b|credit.?card|card.?holder|bank|billing|one.?time|verification.?code|reference|emergency|current.?employer|supervisor|recruiter|login|log.?in|sign.?in/i;
  function visible(el) {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && !el.closest('[hidden],[inert],[aria-hidden="true" i],[aria-disabled="true" i]') &&
      el.checkVisibility({opacityProperty: true, visibilityProperty: true, contentVisibilityAuto: true});
  }
  function fields() {
    const found = [];
    for (const form of document.forms) {
      const entries = [];
      for (const el of form.elements) {
        if (!el.labels || !visible(el) || el.matches(':disabled') || el.readOnly || el.getAttribute('aria-readonly') === 'true') continue;
        const labels = Array.from(el.labels, l => l.innerText.trim());
        if (el.hasAttribute('aria-label')) labels.push(el.getAttribute('aria-label').trim());
        // Do not guess at precedence among conflicting accessible names.
        if (el.hasAttribute('aria-labelledby')) {
          labels.push(el.getAttribute('aria-labelledby').trim().split(/\s+/).map(id => document.getElementById(id)?.innerText || '').join(' ').trim());
        }
        const kind = names.get(key(labels[0] || ''));
        if (!kind || labels.some(l => names.get(key(l)) !== kind)) continue;
        const context = [el.name, el.id, el.title, el.getAttribute('placeholder'), form.name, form.id,
          form.getAttribute('aria-label'), form.action];
        for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
          if (p.localName === 'fieldset') context.push(p.querySelector(':scope > legend')?.textContent, p.getAttribute('aria-label'));
          if (p.hasAttribute('aria-label')) context.push(p.getAttribute('aria-label'));
          if (p.hasAttribute('aria-labelledby')) {
            context.push(p.getAttribute('aria-labelledby').trim().split(/\s+/).map(id => document.getElementById(id)?.innerText || '').join(' ').trim());
          }
        }
        if (context.some(s => s && sensitive.test(s))) continue;
        if (!(el instanceof HTMLInputElement) || el.hasAttribute('is') || el.hasAttribute('list') || el.multiple ||
            !types[kind].includes(el.getAttribute('type')?.toLowerCase() ?? 'text')) continue;
        const ac = el.getAttribute('autocomplete')?.trim().toLowerCase();
        if (ac && !['on', 'off', autocomplete[kind]].includes(ac)) continue;
        if (kind === 'resume' && el.accept && !el.accept.toLowerCase().split(',').some(t => ['application/pdf', '.pdf'].includes(t.trim()))) continue;
        entries.push({el, form, action: form.action, label: labels[0], kind});
      }
      if (entries.length) {
        const action = new URL(form.action, document.baseURI);
        if (action.origin !== location.origin || action.protocol !== 'https:' || action.username || action.password ||
            Array.from(form.elements).some(e => e.type === 'password')) fail('Unsafe form');
        found.push(entries);
      }
    }
    if (found.length !== 1) fail('Expected one unambiguous form');
    const entries = found[0];
    if (new Set(entries.map(e => e.kind)).size !== entries.length) fail('Ambiguous fields');
    return entries;
  }
  const empty = (el) => el.value === '' && (!el.files || el.files.length === 0);
  const old = globalThis[slot];
  if (command === 'inspect') {
    old?.dispose();
    if (!secure()) fail('Expected a secure top-level page');
    const entries = fields().filter(e => empty(e.el)).map(e => ({...e, id: crypto.randomUUID()}));
    if (!entries.length) fail('No empty supported fields');
    const url = location.href, nonce = crypto.randomUUID(), doc = document;
    const observer = new MutationObserver(() => { plan.changed = true; });
    const dispose = () => {
      observer.disconnect(); clearTimeout(timer); removeEventListener('pagehide', dispose);
      plan.changed = true;
      if (globalThis[slot] === plan) delete globalThis[slot];
    };
    const plan = {entries, url, nonce, doc, observer, dispose, expires: performance.now() + 60000, changed: false};
    const timer = setTimeout(dispose, 60000);
    observer.observe(doc, {subtree: true, childList: true, characterData: true, attributes: true});
    addEventListener('pagehide', dispose, {once: true});
    globalThis[slot] = plan;
    return {url, nonce, fields: entries.map(({id, label, kind}) => ({id, label, kind}))};
  }
  if (command !== 'fill') fail('Unknown form command');
  if (!old || old.used || !payload || old.nonce !== payload.nonce) fail('Invalid or expired form plan');
  old.used = true; // Consume before hashing, but let a new inspection revoke an in-flight fill.
  let filled = 0;
  return (async () => {
    try {
      const written = new Map();
      function validate() {
        if (!secure() || document !== old.doc || old.url !== location.href || payload.url !== old.url ||
            performance.now() >= old.expires || old.changed || old.observer.takeRecords().length) fail('Form plan changed or expired');
        const current = fields().filter(({el}) => written.has(el) || empty(el));
        if (current.length !== old.entries.length || current.some((e, i) => {
          const saved = old.entries[i];
          return e.el !== saved.el || e.form !== saved.form || e.action !== saved.action || e.kind !== saved.kind || e.label !== saved.label;
        })) fail('Form controls changed');
        for (const [el, v] of written) {
          if (typeof v === 'string' ? el.value !== v : el.files.length !== 1 || el.files[0] !== v) fail('Assigned value changed');
        }
      }
      validate();
      const {values, file, fileFieldId} = payload;
      if (!values || typeof values !== 'object' || Array.isArray(values) || (file === null) !== (fileFieldId === null)) fail('Invalid fill payload');
      const writes = [];
      for (const [id, value] of Object.entries(values)) {
        const entry = old.entries.find(e => e.id === id);
        if (!entry || entry.kind === 'resume' || typeof value !== 'string' || !value.trim() || /[\x00-\x1f\x7f]/.test(value)) fail('Invalid field value');
        const probe = entry.el.cloneNode(false);
        probe.value = value;
        if (probe.value !== value || !probe.validity.valid || entry.el.validity.customError ||
            (probe.maxLength >= 0 && value.length > probe.maxLength) || value.length < probe.minLength) fail('Value violates field constraints');
        writes.push([entry.el, value]);
      }
      if (file !== null) {
        const entry = old.entries.find(e => e.id === fileFieldId && e.kind === 'resume');
        const limit = 2 * 1024 * 1024;
        if (!entry || !file || typeof file.name !== 'string' || !/^[^\\/:*?"<>|\x00-\x1f\x7f]{1,240}\.pdf$/i.test(file.name) ||
            typeof file.sha256 !== 'string' || !/^[a-f\d]{64}$/i.test(file.sha256) || typeof file.base64 !== 'string' ||
            file.base64.length > 4 * Math.ceil(limit / 3)) fail('Invalid PDF metadata');
        const raw = atob(file.base64);
        if (raw.length > limit || btoa(raw) !== file.base64 || !raw.startsWith('%PDF-') || !/%%EOF[\x00\t\n\f\r ]*$/.test(raw.slice(-1024))) fail('Invalid PDF bytes');
        const bytes = Uint8Array.from(raw, ch => ch.charCodeAt(0));
        const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
        if (Array.from(digest, b => b.toString(16).padStart(2, '0')).join('') !== file.sha256.toLowerCase()) fail('PDF hash mismatch');
        const dt = new DataTransfer();
        dt.items.add(new File([bytes], file.name, {type: 'application/pdf'}));
        writes.push([entry.el, dt.files]);
      }
      for (const [el, value] of writes) {
        validate();
        if (typeof value === 'string') el.value = value;
        else el.files = value;
        filled++;
        written.set(el, typeof value === 'string' ? value : value[0]);
        for (const event of ['input', 'change']) {
          validate();
          el.dispatchEvent(new Event(event, {bubbles: true}));
        }
      }
      validate();
      return {filled};
    } catch (error) {
      throw new Error(`Fill stopped after ${filled} field(s): ${error.message}`);
    } finally { old.dispose(); }
  })();
}
