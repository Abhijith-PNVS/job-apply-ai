from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess

from fastapi.testclient import TestClient
import pytest

from job_apply.browser import (
    BrowserAutofillService,
    FieldKind,
    FillApprovalAuthority,
    FillPlan,
    FormField,
)
from job_apply.dashboard import create_app
from job_apply.foundry_workflow import (
    HostedMatch,
    HostedMatchAnalysis,
    HostedRequirementAnalysis,
    HostedResult,
    HostedReview,
    ReviewRoutingStatus,
)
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
    client = TestClient(create_app(store))

    before = client.get("/api/metrics").json()
    store.confirm_submitted(application.id)
    after = client.get("/api/metrics").json()

    assert before["submitted"] == 0
    assert after["submitted"] == 1
    response = client.get("/")
    assert response.status_code == 200
    assert "Turn evidence into interviews." in response.text
    assert 'id="application-rows"' in response.text
    assert 'fetch("/api/metrics")' in response.text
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
    assert ".empty[hidden] { display: none; }" in response.text
    assert ".nav-actions .button span { display: none; }" in response.text
    assert "error.classList.add(\"visible\")" in response.text
    assert "automatic submission" not in response.text.casefold()
    store.close()


def test_generate_api_returns_safe_match_analysis_contract(tmp_path) -> None:
    store = SQLiteApplicationStore(tmp_path / "state.db")
    generator = FakeResumeGenerator()
    client = TestClient(create_app(store, resume_generator=generator))

    response = client.post(
        "/api/generate",
        data={"resume_text": "r" * 40, "job_description": "j" * 40},
    )

    assert response.status_code == 200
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


def test_dashboard_script_has_valid_javascript(tmp_path) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required to execute dashboard JavaScript")
    store = SQLiteApplicationStore(tmp_path / "state.db")
    html = TestClient(create_app(store)).get("/").text
    dashboard_script = html.split("<script>", 1)[1].split("</script>", 1)[0]
    subprocess.run([node, "--check"], input=dashboard_script, check=True, capture_output=True, text=True)
    assert r"JSON.stringify(record) + '\n'" in dashboard_script
    assert r"JSON.stringify(record) + '\\n'" not in dashboard_script
    assert 'id="confirmation-panel"' not in html
    store.close()


def test_dashboard_downloads_generated_markdown_in_supported_formats(tmp_path) -> None:
    store = SQLiteApplicationStore(tmp_path / "state.db")
    client = TestClient(create_app(store))
    markdown = "# Tailored Resume\n\n## Skills\n\n- Python"
    expected = {
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "pdf": "application/pdf",
    }

    for format, media_type in expected.items():
        response = client.post(f"/api/download/{format}", json={"markdown": markdown})
        assert response.status_code == 200
        assert response.headers["content-type"] == media_type
        assert response.headers["content-disposition"] == (
            f'attachment; filename="tailored-resume.{format}"'
        )
        assert response.content.startswith(b"%PDF" if format == "pdf" else b"PK")

    assert client.post("/api/download/docx", json={"markdown": "  "}).status_code == 422
    assert client.post("/api/download/odt", json={"markdown": markdown}).status_code == 404
    store.close()


def test_dashboard_rejects_oversized_pasted_model_inputs(tmp_path) -> None:
    store = SQLiteApplicationStore(tmp_path / "state.db")
    generator = FakeResumeGenerator()
    client = TestClient(create_app(store, resume_generator=generator))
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
