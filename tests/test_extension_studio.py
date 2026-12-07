import base64
import hashlib
import json
from pathlib import Path

import pytest
from playwright.sync_api import Error, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / 'extension' / 'studio.js').read_text(encoding='utf-8')
DASHBOARD = (ROOT / 'src' / 'job_apply' / 'dashboard.html').read_text(encoding='utf-8')
STUDIO = 'http://127.0.0.1:8765/'
URL = 'https://jobs.example.com/jobs/1'


@pytest.fixture(scope='module')
def browser():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='msedge')
        yield browser
        browser.close()


@pytest.fixture
def page(browser):
    page = browser.new_page()
    yield page
    page.close()


def load(page, url, html):
    page.route(url, lambda r: r.fulfill(content_type='text/html; charset=utf-8', body=html))
    page.goto(url)
    page.add_script_tag(content=SCRIPT)


def test_scan_prefers_safe_selection_then_single_matching_job(page):
    jobs = [{'@type': 'JobPosting', 'url': URL + '2', 'description': 'Other'},
            {'@type': ['JobPosting'], 'url': URL, 'title': 'Writer',
             'description': '<p>Write &amp; edit</p><script>wrong</script><textarea>secret</textarea>'}]
    schema = json.dumps({'@graph': jobs}).replace('</script', '<\\/script')
    load(page, URL, '<p>Chosen passage</p><form><span>Private form response</span></form>'
         f'<script type="application/ld+json">{schema}</script>')
    assert page.evaluate('scanPosting()') == {'url': URL, 'title': 'Writer', 'description': 'Write & edit'}
    page.evaluate('getSelection().selectAllChildren(document.querySelector("p"))')
    assert page.evaluate('scanPosting().description') == 'Chosen passage'
    page.evaluate('getSelection().selectAllChildren(document.querySelector("form"))')
    with pytest.raises(Error, match='Select the job description'):
        page.evaluate('scanPosting()')
    page.evaluate('''() => {getSelection().removeAllRanges(); document.querySelector('script[type="application/ld+json"]').textContent =
        JSON.stringify([{\"@type\":\"JobPosting\",\"description\":\"a\"},{\"@type\":\"JobPosting\",\"description\":\"b\"}]);}''')
    with pytest.raises(Error, match='Select the job description'):
        page.evaluate('scanPosting()')


def test_provider_scan_is_visible_scoped_and_bounded(page):
    load(page, 'https://jobs.lever.co/company/1', '<div data-qa="posting-description">Required skills</div>'
         '<div class="posting-requirements" hidden>Private</div><form>Private</form><article>Other</article>')
    assert page.evaluate('scanPosting().description') == 'Required skills'
    page.evaluate('document.querySelector("[data-qa]").textContent = "X".repeat(100001)')
    with pytest.raises(Error, match='too long'):
        page.evaluate('scanPosting()')
    load(page, 'https://127.0.0.1/', '<p>Local</p>')
    with pytest.raises(Error, match='public HTTPS'):
        page.evaluate('scanPosting()')


def test_generation_identity_import_and_pdf_export(page):
    markdown = '# Synthetic résumé\n\nOnly a fixture.'
    pdf = b'%PDF-1.4\n\xffsynthetic'
    calls = []
    stem = 'Candidate_Python_Developer_2026-12-03'
    generation = {'result': {'resume_markdown': markdown}, 'plain_text': 'Displayed plain text',
                  'download_stem': stem}
    page.route(STUDIO + 'session', lambda r: r.fulfill(json={'csrf_token': 'synthetic-token'}))
    page.route(STUDIO + 'api/generate', lambda r: r.fulfill(json=generation))
    page.route(STUDIO + 'assets/**', lambda r: r.fulfill(status=204))

    def export(route):
        calls.append((route.request.method, route.request.headers.get('x-csrf-token'), route.request.post_data_json))
        route.fulfill(content_type='application/pdf', body=pdf)

    page.route(STUDIO + 'api/download/pdf', export)
    load(page, STUDIO, DASHBOARD)
    page.wait_for_function('!document.querySelector("#generate-form").inert')
    assert page.evaluate('studioResultId()') == ''
    page.evaluate('''() => {setSelection({title:'Old',description:'Old'}); jd.value = 'Old';
        window.events = []; inputForm.addEventListener('input', () => events.push('input'));}''')
    assert not page.evaluate('importPosting("Replacement")')  # Playwright auto-dismisses confirm.
    assert page.locator('#job-description').input_value() == 'Old'
    assert not page.locator('#detach-job').is_hidden()
    page.once('dialog', lambda dialog: dialog.accept())
    jd = ' Synthetic rôle\r\n requires writing. '
    assert page.evaluate('d => importPosting(d)', jd)
    assert page.locator('#detach-job').is_hidden()
    assert page.evaluate('events') == ['input']
    assert page.evaluate('studioResultId()') == ''
    fingerprint = hashlib.sha256(jd.strip().replace('\r\n', '\n').encode()).hexdigest()
    submit = 'generateResume({preventDefault(){}, currentTarget: inputForm})'
    page.evaluate(submit)
    first = page.evaluate('studioResultId()')
    assert first
    assert page.locator('#resume-output').get_attribute('data-download-stem') == stem
    page.evaluate("jd.value = 'Changed after submission'")
    assert page.evaluate('collectResume()') == {'text': markdown, 'base64': base64.b64encode(pdf).decode(),
        'sha256': hashlib.sha256(pdf).hexdigest(), 'name': f'{stem}.pdf', 'jdHash': fingerprint,
        'resultId': first}
    assert calls == [('POST', 'synthetic-token', {'markdown': markdown, 'download_stem': stem})]
    with page.expect_download() as downloaded:
        page.locator('.download-resume[data-format="pdf"]').click()
    assert downloaded.value.suggested_filename == f'{stem}.pdf'
    assert calls[-1] == ('POST', 'synthetic-token', {'markdown': markdown, 'download_stem': stem})
    page.evaluate(submit)
    second = page.evaluate('studioResultId()')
    assert second and second != first
    page.route(STUDIO + 'api/generate', lambda r: r.fulfill(status=500, json={'detail': 'Synthetic failure'}))
    assert page.evaluate(f'() => {{window.pending = {submit}; return Object.keys(document.querySelector("#resume-output").dataset)}}') == []
    page.evaluate('pending')
    assert page.evaluate('studioResultId()') == ''
    with pytest.raises(Error, match='Generate a resume'):
        page.evaluate('collectResume()')
    assert len(calls) == 2


def test_studio_download_stem_rejects_unsafe_values(page):
    load(page, STUDIO, DASHBOARD)
    assert page.evaluate('safeDownloadStem("Jane_Engineer_2026-12-03")') == 'Jane_Engineer_2026-12-03'
    assert page.evaluate('safeDownloadStem("../unsafe.pdf")').startswith('Candidate_Resume_')
    assert not page.evaluate('safeDownloadStem("../unsafe.pdf")').endswith('.pdf')


@pytest.mark.parametrize('response,reason', [('oversize', 'exceeds 2 MiB'), ('invalid', 'Invalid Studio PDF'),
                                            ('denied', 'Unlock local Studio')])
def test_export_rejects_bad_or_oversize_stream_and_denied_session(page, response, reason):
    load(page, STUDIO, '<form id="login-form" hidden></form><form id="generate-form"></form>'
         f'<pre id="resume-output" data-result-id="id" data-jd-hash="{"a" * 64}" data-markdown="fixture"></pre>')
    page.evaluate('''mode => {window.fetch = async path => {if(path === '/session')
        return mode === 'denied' ? new Response('', {status:401}) : Response.json({csrf_token:'test'});
        return new Response(mode === 'oversize' ? new Uint8Array(2*1024*1024 + 1) : 'invalid',
            {headers:{'Content-Type':'application/pdf'}});};}''', response)
    with pytest.raises(Error, match=reason):
        page.evaluate('collectResume()')
    page.evaluate('document.querySelector("#login-form").hidden = false')
    for call in ['studioResultId()', 'collectResume()', 'importPosting("text")']:
        with pytest.raises(Error, match='unlock local Studio'):
            page.evaluate(call)
    page.evaluate('document.querySelector("#login-form").hidden = true; history.replaceState(null,"","/?other")')
    with pytest.raises(Error, match='unlock local Studio'):
        page.evaluate('studioResultId()')
