from datetime import UTC, date, datetime
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest

from job_apply.browser import (
    BrowserAutofillService,
    FieldKind,
    FillApprovalAuthority,
    FillPlan,
    FormField,
)
from job_apply.dashboard import _download_stem, _requested_download_stem, create_app, main
from job_apply.foundry_workflow import (
    HostedMatch,
    HostedMatchAnalysis,
    HostedRequirementAnalysis,
    HostedResult,
    HostedReview,
    ReviewRoutingStatus,
)
from job_apply.jd_resume import JDResumeResult, JDReview
from job_apply.models import (
    CoverageSummary,
    ResumeVerificationFinding,
    ResumeVerificationResult,
    EvidenceState,
    RequirementLabel,
    RequirementTailoringContract,
    RoleIdentity,
    SourceCitation,
)
from job_apply.storage import ApprovalRecord, SQLiteApplicationStore, export_approved_markdown


def _studio_client(app):
    origin = "http://127.0.0.1:8765"
    return TestClient(app, base_url=origin, headers={"Origin": origin})


class FakeResumeGenerator:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def generate(self, resume_text: str, job_text: str) -> HostedResult:
        self.calls.append((resume_text, job_text))
        citation = SourceCitation(
            source="job_description", locator="Requirements", quote="Use LangGraph <script>"
        )
        source = SourceCitation(
            source="resume", locator="Projects", quote="Built LangGraph & evaluation workflows"
        )
        requirement = RequirementLabel(
            id="req-tool",
            text="LangGraph <script>",
            priority="P0",
            category="exact_tool_framework",
            evidence_state=EvidenceState.EXACT,
            citations=[citation, source],
            intended_placements=["technical_skills"],
        )
        contract = RequirementTailoringContract(
            target_role="Senior AI Engineering Manager",
            role_identity=RoleIdentity(
                track="manager", seniority="senior", domains=["AI <platforms>"]
            ),
            requirements=[requirement],
            coverage=CoverageSummary.from_requirements([requirement]),
        )
        requirement_analysis = HostedRequirementAnalysis(
            id=requirement.id,
            text=requirement.text,
            priority=requirement.priority,
            category=requirement.category,
            evidence_state=requirement.evidence_state,
            source_evidence=[source],
            placements=["technical_skills"],
        )
        verification = ResumeVerificationResult.from_findings(
            [
                ResumeVerificationFinding(
                    code="missing_placement",
                    message="Restore <exact> evidence.",
                    requirement_id="req-tool",
                    revision_instruction="Restore the cited evidence.",
                )
            ]
        )
        return HostedResult(
            status="revision_limit_reached",
            match=HostedMatch(
                target_role=contract.target_role,
                required_coverage=100,
                preferred_coverage=0,
                strengths=["Python"],
                gaps=["Azure depth"],
                strategy=["Lead with grounded automation work"],
                requirement_contract=contract,
            ),
            resume_markdown="# Tailored Resume\n\nGrounded content.",
            verification=verification,
            review=HostedReview(
                verdict="revise",
                score=82,
                findings=["Restore exact evidence."],
                revision_instructions=["Restore the cited evidence."],
            ),
            routing=ReviewRoutingStatus(
                decision="revise",
                model_review_passed=False,
                deterministic_verifier_passed=False,
                fixable_violations=["Restore exact evidence."],
            ),
            match_analysis=HostedMatchAnalysis(
                target_role=contract.target_role,
                role_identity=contract.role_identity,
                coverage=contract.coverage,
                requirements=[requirement_analysis],
                exact_tools=[requirement_analysis],
            ),
            revision_count=2,
        )


class FakeBrowser:
    def __init__(self) -> None:
        self.actions: list[tuple[str, str, str]] = []

    def open(self, url: str) -> None:
        self.actions.append(("open", url, ""))

    def fill_text(self, selector: str, value: str) -> None:
        self.actions.append(("text", selector, value))

    def select(self, selector: str, value: str) -> None:
        self.actions.append(("select", selector, value))

    def upload(self, selector: str, path: Path) -> None:
        self.actions.append(("file", selector, str(path)))

    def screenshot(self) -> bytes:
        return b"screenshot"


def test_browser_fill_requires_approval_for_exact_plan(tmp_path) -> None:
    browser = FakeBrowser()
    authority = FillApprovalAuthority(b"0123456789abcdef0123456789abcdef")
    service = BrowserAutofillService(browser, authority)
    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"pdf")
    plan = FillPlan(
        url="https://jobs.example.com/apply",
        resume_hash="resume-1",
        fields=[
            FormField(selector="#name", value="Ada"),
            FormField(selector="#country", value="US", kind=FieldKind.SELECT),
            FormField(selector="#resume", value=str(resume), kind=FieldKind.FILE),
        ],
    )
    approval = authority.issue(plan)

    screenshot = service.fill(plan, approval)

    assert screenshot == b"screenshot"
    assert [action[0] for action in browser.actions] == ["open", "text", "select", "file"]

    changed = plan.model_copy(deep=True)
    changed.fields[0].value = "Different"
    try:
        service.fill(changed, approval)
    except ValueError as error:
        assert "changed" in str(error)
    else:
        raise AssertionError("A changed fill plan must invalidate approval.")


def test_dashboard_needs_no_studio_token(tmp_path) -> None:
    store = SQLiteApplicationStore(tmp_path / "local.db")
    client = _studio_client(create_app(store))
    assert client.get('/api/metrics').status_code == 200
    assert client.get('/session').status_code == 404
    assert 'set-cookie' not in client.get('/').headers
    store.close()


def test_access_code_cli_flag_is_rejected(monkeypatch) -> None:
    monkeypatch.setattr(sys, 'argv', ['job-apply-dashboard', '--require-access-code'])
    with pytest.raises(SystemExit) as stopped:
        main()
    assert stopped.value.code == 2


def test_dashboard_reports_only_confirmed_submissions(tmp_path) -> None:
    store = SQLiteApplicationStore(tmp_path / "state.db")
    content = "resume"
    resume_hash = sha256(content.encode()).hexdigest()
    application = export_approved_markdown(
        output_directory=tmp_path / "output",
        application_operation_id="prepare-dashboard",
        artifact_operation_id="artifact-dashboard",
        job_key="role",
        content=content,
        resume_hash=resume_hash,
        approval=ApprovalRecord(
            resume_hash=resume_hash,
            approved=True,
            approved_at=datetime.now(UTC),
        ),
        store=store,
    )
    client = _studio_client(create_app(store))

    before = client.get("/api/metrics").json()
    store.confirm_submitted(application.id)
    after = client.get("/api/metrics").json()

    assert before["submitted"] == 0
    assert after["submitted"] == 1
    response = client.get("/")
    assert response.status_code == 200
    assert '<h1>Resume Studio</h1>' in response.text
    photo = client.get('/assets/notebook.webp')
    assert photo.headers['content-type'] == 'image/webp'
    assert photo.content[8:12] == b'WEBP'
    assert 'data-format="txt"' in response.text
    assert 'name="resume_file"' in response.text
    assert 'name="resume_text"' not in response.text
    assert 'Application tracker' not in response.text
    for endpoint in ('/api/metrics', '/api/applications', '/api/profile'):
        assert endpoint not in response.text
    assert 'data-format="docx"' in response.text
    assert 'data-format="pdf"' in response.text
    assert 'id="target-role" hidden' in response.text
    assert 'result.target_role || result.match?.target_role' in response.text
    assert 'data-format="odt"' not in response.text
    assert 'id="match-analysis"' in response.text
    assert 'id="analysis-role"' in response.text
    assert 'id="analysis-identity"' in response.text
    assert 'id="coverage-summary"' in response.text
    assert 'id="requirement-rows"' in response.text
    assert 'id="exact-tools"' in response.text
    assert 'id="unsupported-gaps"' in response.text
    assert 'id="verifier-failures"' in response.text
    assert "renderMatchAnalysis(result)" in response.text
    assert "analysis.role_identity" in response.text
    assert "analysis.coverage?.overall" in response.text
    assert "analysis.exact_tools" in response.text
    assert "analysis.unsupported_gaps" in response.text
    assert "source_evidence" in response.text
    assert "escapeHtml(source.quote)" in response.text
    assert "error.classList.add(\"visible\")" in response.text
    assert "automatic submission" not in response.text.casefold()
    store.close()


def test_generate_api_returns_safe_match_analysis_contract(tmp_path) -> None:
    store = SQLiteApplicationStore(tmp_path / "state.db")
    generator = FakeResumeGenerator()
    client = _studio_client(create_app(store, resume_generator=generator))

    response = client.post(
        "/api/generate",
        data={"resume_text": "r" * 40, "job_description": "j" * 40},
    )

    assert response.status_code == 200
    assert response.json()["plain_text"] == 'Tailored Resume\n\nGrounded content.'
    assert response.json()["download_stem"] == (
        f"Candidate_Senior_AI_Engineering_Manager_{date.today().isoformat()}"
    )
    result = response.json()["result"]
    assert result["match_analysis"]["role_identity"]["track"] == "manager"
    assert result["match_analysis"]["coverage"]["overall"]["coverage"] == 100
    assert result["match_analysis"]["requirements"][0] == {
        "id": "req-tool",
        "text": "LangGraph <script>",
        "priority": "P0",
        "category": "exact_tool_framework",
        "evidence_state": "exact",
        "source_evidence": [
            {
                "source": "resume",
                "locator": "Projects",
                "quote": "Built LangGraph & evaluation workflows",
            }
        ],
        "placements": ["technical_skills"],
    }
    assert result["match_analysis"]["exact_tools"][0]["id"] == "req-tool"
    assert result["verification"]["findings"][0]["code"] == "missing_placement"
    assert result["routing"]["decision"] == "revise"
    assert "source_resume" not in result
    assert "r" * 40 not in response.text
    store.close()


def test_generate_api_uses_jd_result_role_and_candidate_h1_for_download_name(tmp_path) -> None:
    class SyntheticJDGenerator:
        async def generate(self, resume_text: str, job_text: str) -> JDResumeResult:
            return JDResumeResult(
                target_role='Python Developer',
                resume_markdown='# Ada Lovelace\n\n## Skills\nPython',
                review=JDReview(
                    verdict='pass', score=95, revision_instructions=[],
                    requirements=[], off_target_passages=[],
                ),
                job_match_percent=100,
                core_stack_gaps=[],
            )

    store = SQLiteApplicationStore(tmp_path / 'state.db')
    client = _studio_client(create_app(store, resume_generator=SyntheticJDGenerator()))
    response = client.post('/api/generate', data={'resume_text': 'r' * 40, 'job_description': 'j' * 40})
    assert response.status_code == 200
    assert response.json()['download_stem'] == f'Ada_Lovelace_Python_Developer_{date.today().isoformat()}'
    store.close()


def test_selected_posting_generation_replay_and_pdf(tmp_path, monkeypatch):
    from uuid import uuid4
    from job_apply import job_import

    async def synthetic_posting(ref):
        return 'Engineer', ref.board, 'Develop reliable services and review changes with the platform team.'

    monkeypatch.setattr(job_import, '_fetch', synthetic_posting)
    generator = FakeResumeGenerator()
    store = SQLiteApplicationStore(tmp_path / 'studio.db')
    client = _studio_client(create_app(store, resume_generator=generator))
    with client:
        selection = client.post('/api/jobs/import', json={'url': 'https://jobs.lever.co/acme/01234567-89ab-cdef-0123-456789abcdef'}).json()
        key = selection['job_id']
        edited = 'Design testable backends for the payments team and maintain secure APIs.'
        saved = client.put(f'/api/jobs/{key}', json={'description': edited, 'revision': 1})
        assert saved.json()['revision'] == 2
        form = {'job_id': key, 'revision': '2', 'operation_id': str(uuid4()), 'resume_text': 'a' * 45}
        assert client.post('/api/generate', data=dict(form, revision='1')).status_code == 409
        result = client.post('/api/generate', data=form)
        assert result.status_code == 200
        assert client.post('/api/generate', data=form).json() == result.json()
        with _studio_client(client.app) as other:
            assert other.post('/api/generate', data=form).json() == result.json()
        assert client.post('/api/generate', data=dict(form, resume_text='b' * 45)).status_code == 409
        assert generator.calls == [('a' * 45, edited)]
        pdf = client.post('/api/download/pdf', json={'markdown': result.json()['result']['resume_markdown']})
        assert pdf.content.startswith(b'%PDF') and not store.list_applications()
    store.close()


def test_dashboard_script_has_valid_javascript(tmp_path) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required to execute dashboard JavaScript")
    store = SQLiteApplicationStore(tmp_path / "state.db")
    html = _studio_client(create_app(store)).get("/").text
    dashboard_script = html.split("<script>", 1)[1].split("</script>", 1)[0]
    subprocess.run([node, "--check"], input=dashboard_script, check=True, capture_output=True, text=True)
    assert r"JSON.stringify(record) + '\n'" in dashboard_script
    assert r"JSON.stringify(record) + '\\n'" not in dashboard_script
    assert 'id="confirmation-panel"' not in html
    store.close()


def test_dashboard_downloads_generated_markdown_in_supported_formats(tmp_path) -> None:
    store = SQLiteApplicationStore(tmp_path / "state.db")
    client = _studio_client(create_app(store))
    markdown = "# Tailored Resume\n\n## Skills\n\n- Python"
    expected = {
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "pdf": "application/pdf",
    }
    download_stem = "Ada_Lovelace_Python_Developer_2026-12-03"

    for format, media_type in expected.items():
        response = client.post(
            f"/api/download/{format}",
            json={"markdown": markdown, "download_stem": download_stem},
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == media_type
        assert response.headers["content-disposition"] == (
            f'attachment; filename="{download_stem}.{format}"'
        )
        assert response.content.startswith(b"%PDF" if format == "pdf" else b"PK")

    text = client.post(
        '/api/download/txt',
        json={'markdown': markdown.replace('Python', '**Python**'), 'download_stem': download_stem},
    )
    assert text.text == 'Tailored Resume\n\nSkills\n\n• Python'
    assert text.headers['content-disposition'] == f'attachment; filename="{download_stem}.txt"'
    assert text.headers['content-type'].startswith('text/plain')
    fallback = f"Candidate_Resume_{date.today().isoformat()}"
    for format in ('txt', 'docx', 'pdf'):
        response = client.post(f'/api/download/{format}', json={'markdown': markdown})
        assert response.headers['content-disposition'] == f'attachment; filename="{fallback}.{format}"'
    assert client.post("/api/download/docx", json={"markdown": "  "}).status_code == 422
    assert client.post("/api/download/odt", json={"markdown": markdown}).status_code == 404
    store.close()


def test_download_stem_uses_candidate_h1_role_and_date() -> None:
    markdown = '# **Ada Lovelace** | Relocation details\n\n## Summary\n\n# Wrong Name'
    assert _download_stem(markdown, 'Senior Python / API Developer', on_date=date(2026, 12, 3)) == (
        'Ada_Lovelace_Senior_Python_API_Developer_2026-12-03'
    )
    assert _download_stem('## Summary\nNo name', on_date=date(2026, 12, 3)) == (
        'Candidate_Resume_2026-12-03'
    )


def test_download_stem_sanitizes_untrusted_filename_input(tmp_path) -> None:
    store = SQLiteApplicationStore(tmp_path / 'state.db')
    client = _studio_client(create_app(store))
    malicious = '../Candidate\r\nX-Injected: yes\\resume.pdf'
    sanitized = _requested_download_stem(malicious)
    assert sanitized is not None
    assert '/' not in sanitized and '\\' not in sanitized and '\r' not in sanitized and '\n' not in sanitized
    assert len(_requested_download_stem('A' * 1_000)) <= 120
    for format in ('txt', 'docx', 'pdf'):
        response = client.post(
            f'/api/download/{format}',
            json={'markdown': '# Ada Lovelace\n\nContent', 'download_stem': malicious},
        )
        assert response.status_code == 200
        assert response.headers['content-disposition'] == f'attachment; filename="{sanitized}.{format}"'
        assert 'x-injected:' not in response.headers
    store.close()


def test_dashboard_rejects_oversized_pasted_model_inputs(tmp_path) -> None:
    store = SQLiteApplicationStore(tmp_path / "state.db")
    generator = FakeResumeGenerator()
    client = _studio_client(create_app(store, resume_generator=generator))
    oversized = "x" * 100_001

    resume_response = client.post(
        "/api/generate",
        data={"resume_text": oversized, "job_description": "j" * 40},
    )
    job_response = client.post(
        "/api/generate",
        data={"resume_text": "r" * 40, "job_description": oversized},
    )

    assert resume_response.status_code == 413
    assert job_response.status_code == 413
    assert generator.calls == []
    store.close()
