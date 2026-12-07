'use strict';
const STUDIO = 'http://127.0.0.1:8765/';
const el = id => document.getElementById(id);
let capture, pending, busy = false;

async function invoke(target, func, ...args) {
  const [reply] = await chrome.scripting.executeScript({target, func, args});
  if (!reply || reply.error || reply.result == null) throw new Error('Page unavailable. Reopen the extension on the intended tab.');
  return reply;
}
async function active() {
  const [tab] = await chrome.tabs.query({active:true, currentWindow:true});
  if (!tab?.id || !tab.url?.startsWith('https://')) throw new Error('Open the public HTTPS posting or application, then click the extension icon.');
  return tab;
}
async function studio() {
  const tabs = (await chrome.tabs.query({url:'http://127.0.0.1/*'})).filter(tab => tab.url === STUDIO);
  if (tabs.length !== 1) throw new Error('Keep exactly one local Studio tab open at 127.0.0.1:8765 and unlock it.');
  return tabs[0];
}
async function digest(text) {
  const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text.trim()));
  return Array.from(new Uint8Array(hash), n => n.toString(16).padStart(2,'0')).join('');
}
function clearPreview() {
  pending = null;
  el('preview').hidden = true;
  el('fields').replaceChildren();
  el('text').textContent = el('artifact').textContent = '';
  el('attach').checked = false;
}
function action(id, callback) {
  el(id).addEventListener('click', async () => {
    if (busy) return;
    busy = true; el(id).disabled = true; el('status').textContent = 'Working…';
    try { await callback(); } catch (error) { clearPreview(); el('status').textContent = error.message || 'Action failed.'; }
    finally { busy = false; el(id).disabled = false; }
  });
}
function showPosting(job) { el('posting').textContent = job ? `Selected posting: ${job.title} — ${job.url}` : 'Scan and send a job first.'; }
chrome.storage.session.get('job').then(({job}) => showPosting(job));

action('scan', async () => {
  clearPreview(); capture = null; el('capture').hidden = true;
  const tab = await active();
  const reply = await invoke({tabId:tab.id}, scanPosting);
  if (reply.result.url !== tab.url) throw new Error('Posting changed. Scan it again.');
  capture = reply.result; el('jd').value = capture.description; el('capture').hidden = false;
  el('status').textContent = 'Review the JD before sending it to Studio.';
});
action('send', async () => {
  const description = el('jd').value.trim();
  if (!capture || description.length < 40 || description.length > 100000) throw new Error('Use a JD between 40 and 100,000 characters.');
  const tab = await studio();
  const reply = await invoke({tabId:tab.id}, importPosting, description, true);
  if (reply.result !== true) throw new Error('Studio did not accept the JD.');
  const job = {url:capture.url,title:capture.title,jdHash:await digest(description),studioTab:tab.id};
  await chrome.storage.session.set({job}); showPosting(job);
  await chrome.tabs.update(tab.id,{active:true});
  el('status').textContent = 'Upload your source resume and generate in Studio.';
});
function suggestions(text) {
  const [name='',contact=''] = text.trim().split(/\r?\n/).filter(s=>s.trim());
  const values = {name:name.replace(/^#\s+/, '').trim()};
  for (const part of contact.split('|').map(s=>s.trim())) {
    if (/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(part)) values.email = part;
    if (/^\+?[\d ()-]{7,25}$/.test(part)) values.phone = part;
    if (/^https:\/\/(?:www\.)?linkedin\.com\/in\//i.test(part)) values.linkedin = part;
  }
  return values;
}
action('inspect', async () => {
  clearPreview();
  const {job} = await chrome.storage.session.get('job');
  if (!job) throw new Error('Scan a posting and use it in Studio first.');
  const tab = await active(), local = await studio();
  if (local.id !== job.studioTab) throw new Error('The Studio tab changed. Import the posting again.');
  const resumeReply = await invoke({tabId:local.id}, collectResume);
  const resume = resumeReply.result;
  if (!resume.jdHash || resume.jdHash !== job.jdHash) throw new Error('Generate a resume in Studio for this exact imported JD first.');
  const inspected = await invoke({tabId:tab.id}, applicationForm, 'inspect', {});
  const snapshot = inspected.result;
  if (snapshot.url !== tab.url || !inspected.documentId || !snapshot.fields.length) throw new Error('No supported empty fields, or the application changed. Fill manually.');
  const values = suggestions(resume.text), controls = [], file = snapshot.fields.find(f=>f.kind==='resume');
  for (const field of snapshot.fields.filter(f=>f.kind!=='resume')) {
    const row=document.createElement('label'), select=document.createElement('input'), input=document.createElement('input');
    select.type='checkbox'; input.value=values[field.kind] || ''; input.setAttribute('aria-label',field.label);
    row.append(select,document.createTextNode(` ${field.label}`)); el('fields').append(row,input);
    controls.push({id:field.id, select,input});
  }
  el('text').textContent=resume.text; el('file-row').hidden=!file;
  el('artifact').textContent=file ? `${resume.name} · SHA-256 ${resume.sha256}` : 'No supported resume upload here. Attach the Studio PDF manually if needed.';
  el('destination').textContent=`Application destination: ${tab.url}`;
  pending={job,tabId:tab.id,doc:inspected.documentId,studioDoc:resumeReply.documentId,snapshot,resume,controls,file};
  el('preview').hidden=false; el('status').textContent='Check the posting, destination, values and file. Select only what you want to share.';
});
action('approve', async () => {
  const p=pending;
  if (!p) throw new Error('Preview this application again.');
  const values=Object.fromEntries(p.controls.filter(c=>c.select.checked && c.input.value.trim()).map(c=>[c.id,c.input.value]));
  const attach=!!p.file && el('attach').checked;
  if (!attach && !Object.keys(values).length) { el('status').textContent='Select a field or the PDF first.';return; }
  clearPreview();
  const tab=await active(), {job}=await chrome.storage.session.get('job');
  if (tab.id!==p.tabId || tab.url!==p.snapshot.url || job?.jdHash!==p.job.jdHash || job.url!==p.job.url) throw new Error('Job or application changed. Preview again.');
  const current=await invoke({tabId:p.job.studioTab,documentIds:[p.studioDoc]},studioResultId);
  if(current.result!==p.resume.resultId) throw new Error('Generated resume changed. Preview again.');
  const {base64,name,sha256}=p.resume;
  const reply=await invoke({tabId:p.tabId,documentIds:[p.doc]},applicationForm,'fill',{
    url:p.snapshot.url,nonce:p.snapshot.nonce,values,file:attach?{base64,name,sha256}:null,fileFieldId:attach?p.file.id:null
  });
  el('status').textContent=`Filled ${reply.result.filled} field(s). Check the form; submit it yourself.`;
});
action('forget',async()=>{clearPreview();capture=null;el('jd').value='';el('capture').hidden=true;await chrome.storage.session.remove('job');showPosting(null);el('status').textContent='Selection cleared.';});
