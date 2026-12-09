import base64
import hashlib
import json
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright


SOURCE = (Path(__file__).resolve().parents[1] / 'extension' / 'form.js').read_text(encoding='utf-8')
URL = 'https://apply.example.test/jobs/1'
HTML = '''<form action="/apply">
<label>Full name <input id="person" required></label>
<label>Email address <input id="mail" type="email"></label>
<label>Résumé <input id="cv" type="file" accept=".pdf"></label>
<label>Phone <input type="tel" value="already set"></label>
<label>Last name <input readonly></label><label hidden>First name <input></label>
<label>LinkedIn <select><option></option></select></label>
<label>Social security number <input></label>
<fieldset><legend>Emergency contact</legend><label>Name <input></label></fieldset>
<div aria-label="Emergency contact alternate"><label>Full name <input id="alternate-name"></label></div>
<button>Submit</button></form>'''


@pytest.fixture(scope='module')
def browser():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def target(browser):
    page = browser.new_page()
    page.route('**/*', lambda route: route.fulfill(content_type='text/html; charset=utf-8', body=HTML))
    page.goto(URL)
    cdp = page.context.new_cdp_session(page)

    def call(command, payload=None, frame=None):
        tree = cdp.send('Page.getFrameTree')['frameTree']
        frame = frame or tree['frame']['id']
        world = cdp.send('Page.createIsolatedWorld', {'frameId': frame, 'worldName': 'synthetic-extension'})
        result = cdp.send('Runtime.evaluate', {
            'contextId': world['executionContextId'], 'awaitPromise': True, 'returnByValue': True,
            'expression': f'({SOURCE})({json.dumps(command)},{json.dumps(payload)})',
        })
        if 'exceptionDetails' in result:
            raise ValueError(result['exceptionDetails']['exception']['description'])
        return result['result']['value']

    yield page, call, cdp
    page.close()


def prepared(call):
    plan = call('inspect')
    ids = {f['kind']: f['id'] for f in plan['fields']}
    return ids, {k: plan[k] for k in ('url', 'nonce')} | {
        'values': {ids['name']: 'Test Applicant', ids['email']: 'user@example.test'},
        'file': None, 'fileFieldId': None,
    }


def pdf(data):
    return {'name': 'synthetic.pdf', 'base64': base64.b64encode(data).decode(),
            'sha256': hashlib.sha256(data).hexdigest()}


def test_isolated_plan_fill_events_and_replay(target):
    page, call, _ = target
    ids, payload = prepared(call)
    assert set(ids) == {'name', 'email', 'resume'}
    assert page.evaluate("!window[Symbol.for('jobApply.applicationForm.plan')]")
    page.evaluate('''() => { window.events = [];
        for (const t of ['input','change','click','keydown','submit']) document.addEventListener(t,
          e => { window.events.push([e.target.id,t]); e.preventDefault() }); }''')
    payload.update(fileFieldId=ids['resume'], file=pdf(b'%PDF-1.4\n%synthetic\n%%EOF\n'))
    assert call('fill', payload) == {'filled': 3}
    assert page.evaluate('events') == [[i, e] for i in ['person', 'mail', 'cv'] for e in ['input', 'change']]
    assert page.locator('#cv').evaluate('e => e.files[0].name') == 'synthetic.pdf'
    assert page.locator('#mail').input_value() == 'user@example.test'
    assert page.locator('[type=tel]').input_value() == 'already set'
    with pytest.raises(ValueError, match='expired'):
        call('fill', payload)


@pytest.mark.parametrize('change', [
    "person.replaceWith(person.cloneNode())", "document.forms[0].action='/other'",
    "mail.value='manual@example.test'", "person.setAttribute('maxlength','2')",
    "history.replaceState(null,'','/other')", "document.querySelector('option').text='Changed'",
    "person.hidden=true; person.hidden=false",
])
def test_stale_plan_writes_nothing(target, change):
    page, call, _ = target
    _, payload = prepared(call)
    page.evaluate(change)
    with pytest.raises(ValueError, match='after 0'):
        call('fill', payload)
    assert page.locator('#person').input_value() == ''


@pytest.mark.parametrize('invalid', ['hash', 'magic', 'size', 'selector', 'email'])
def test_preflight_rejects_before_first_write(target, invalid):
    page, call, _ = target
    ids, payload = prepared(call)
    if invalid == 'selector':
        payload['values']['#person'] = 'wrong'
    elif invalid == 'email':
        payload['values'][ids['email']] = 'not an email'
    else:
        data = b'%PDF-1.4\n' + (b'x' * (2 * 1024 * 1024) if invalid == 'size' else b'') + b'\n%%EOF'
        attachment = pdf(b'not pdf' if invalid == 'magic' else data)
        if invalid == 'hash':
            attachment['sha256'] = '0' * 64
        payload.update(fileFieldId=ids['resume'], file=attachment)
    with pytest.raises(ValueError, match='after 0'):
        call('fill', payload)
    assert page.locator('#person').input_value() == ''
    with pytest.raises(ValueError, match='expired'):
        call('fill', payload)


def test_partial_failure_stops_after_page_listener(target):
    page, call, _ = target
    _, payload = prepared(call)
    page.evaluate("person.addEventListener('input', () => mail.hidden=true)")
    with pytest.raises(ValueError, match='after 1 field'):
        call('fill', payload)
    assert page.locator('#person').input_value() == 'Test Applicant'
    assert page.locator('#mail').input_value() == ''


@pytest.mark.parametrize('change', [
    "document.body.insertAdjacentHTML('beforeend','<form><label>Name<input></label></form>')",
    "person.parentElement.after(person.parentElement.cloneNode(true))",
    "document.forms[0].action='https://other.example.test/'",
    "mail.type='password'",
])
def test_unsafe_or_ambiguous_form(target, change):
    page, call, _ = target
    page.evaluate(change)
    with pytest.raises(ValueError):
        call('inspect')


def test_expired_plan_cannot_fill(target):
    page, call, cdp = target
    _, payload = prepared(call)
    page.evaluate('window.expiryBarrier = new Promise(resolve => setTimeout(resolve, 60500)); void 0')
    cdp.send('Emulation.setVirtualTimePolicy', {'policy': 'advance', 'budget': 61000})
    page.evaluate('window.expiryBarrier')
    with pytest.raises(ValueError, match='expired'):
        call('fill', payload)
    assert page.locator('#person').input_value() == ''


def test_insecure_and_frame_denied(target):
    page, call, cdp = target
    page.evaluate("document.body.appendChild(document.createElement('iframe')).src='/embedded'")
    page.frame_locator('iframe').locator('form').wait_for()
    child = cdp.send('Page.getFrameTree')['frameTree']['childFrames'][0]['frame']['id']
    with pytest.raises(ValueError, match='secure top-level'):
        call('inspect', frame=child)
    page.goto(URL.replace('https:', 'http:'))
    with pytest.raises(ValueError, match='secure top-level'):
        call('inspect')
