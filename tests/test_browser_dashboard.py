from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from fastapi.testclient import TestClient

from job_apply.browser import (
    BrowserAutofillService,
    FieldKind,
    FillApprovalAuthority,
    FillPlan,
    FormField,
)
from job_apply.dashboard import create_app
from job_apply.foundry_workflow import HostedMatch, HostedResult, HostedReview
from job_apply.storage import ApprovalRecord, SQLiteApplicationStore, export_approved_markdown


class FakeResumeGenerator:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def generate(self, resume_text: str, job_text: str) -> HostedResult:
        self.calls.append((resume_text, job_text))
        return HostedResult(
            status="ready_for_local_review",
            match=HostedMatch(
                target_role="AI Engineer",
                required_coverage=80,
                preferred_coverage=60,
                strengths=["Python"],
                gaps=["Azure depth"],
                strategy=["Lead with grounded automation work"],
            ),
            resume_markdown="# Tailored Resume\n\nGrounded content.",
            review=HostedReview(
                verdict="pass",
                score=88,
                findings=[],
                revision_instructions=[],
            ),
            revision_count=0,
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
        draft_hash="draft-1",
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
    draft_hash = sha256(content.encode()).hexdigest()
    application = export_approved_markdown(
        output_directory=tmp_path / "output",
        application_operation_id="prepare-dashboard",
        artifact_operation_id="artifact-dashboard",
        job_key="role",
        content=content,
        draft_hash=draft_hash,
        approval=ApprovalRecord(
            draft_hash=draft_hash,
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
    assert 'data-format="odt"' not in response.text
    assert "automatic submission" not in response.text.casefold()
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
