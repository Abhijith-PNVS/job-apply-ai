import asyncio
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from job_apply import dashboard
from job_apply.jd_resume import JDResumeResult, JDReview, RequirementCheck
from job_apply.openai_model import build_openai_chat_model
from job_apply.storage import SQLiteApplicationStore


def _sample_result() -> JDResumeResult:
    return JDResumeResult(
        target_role="Python Developer",
        resume_markdown="# Test Candidate\n\n## SKILLS\n\n- Python",
        review=JDReview(
            verdict="pass",
            score=90,
            revision_instructions=[],
            requirements=[
                RequirementCheck(
                    requirement="Python",
                    priority="required",
                    coverage="covered",
                    reason="Python is present.",
                )
            ],
            off_target_passages=[],
        ),
        job_match_percent=100,
        core_stack_gaps=[],
    )


def test_direct_openai_binding_uses_local_key_and_official_endpoint(monkeypatch) -> None:
    monkeypatch.setattr("job_apply.openai_model.find_dotenv", lambda **_: ".env")
    monkeypatch.setattr(
        "job_apply.openai_model.dotenv_values",
        lambda _: {"OPENAI_API_KEY": "synthetic-test-key", "OPENAI_MODEL": "gpt-4o-mini"},
    )
    monkeypatch.setenv("OPENAI_API_KEY", "stale-machine-key")
    monkeypatch.setenv("OPENAI_MODEL", "stale-machine-model")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://untrusted.example/v1")

    with patch("job_apply.openai_model.ChatOpenAI") as chat_model:
        build_openai_chat_model()

    chat_model.assert_called_once_with(
        model="gpt-4o-mini",
        api_key="synthetic-test-key",
        base_url="https://api.openai.com/v1",
        store=False,
        max_retries=0,
    )


@pytest.mark.parametrize("missing", ["OPENAI_API_KEY", "OPENAI_MODEL"])
def test_direct_openai_binding_requires_explicit_configuration(monkeypatch, missing) -> None:
    monkeypatch.setattr("job_apply.openai_model.find_dotenv", lambda **_: "")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-key")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4o-mini")
    monkeypatch.delenv(missing)

    with patch("job_apply.openai_model.ChatOpenAI") as chat_model:
        with pytest.raises(ValueError, match=missing):
            build_openai_chat_model()

    chat_model.assert_not_called()


def test_direct_openai_binding_rejects_example_model_placeholder(monkeypatch) -> None:
    monkeypatch.setattr("job_apply.openai_model.find_dotenv", lambda **_: ".env")
    monkeypatch.setattr(
        "job_apply.openai_model.dotenv_values",
        lambda _: {
            "OPENAI_API_KEY": "synthetic-test-key",
            "OPENAI_MODEL": "your_accessible_openai_model_here",
        },
    )

    with pytest.raises(ValueError, match="OPENAI_MODEL"):
        build_openai_chat_model()


def test_openai_generator_reuses_the_jd_graph_without_foundry(monkeypatch) -> None:
    model = object()
    result = _sample_result()
    builds = []

    class FakeGraph:
        async def ainvoke(self, state):
            assert state["diagnostics_enabled"] is False
            assert "RESUME:\nSynthetic resume" in state["messages"][0]["content"]
            return {"messages": [SimpleNamespace(content=result.model_dump_json())]}

    def build_graph(candidate):
        builds.append(candidate)
        return FakeGraph()

    monkeypatch.setattr(dashboard, "build_openai_chat_model", lambda: model)
    monkeypatch.setattr(
        dashboard, "build_foundry_chat_model", lambda: pytest.fail("Foundry was called")
    )
    monkeypatch.setattr(dashboard, "build_jd_resume_graph", build_graph)

    generator = dashboard.OpenAIResumeGenerator()
    assert asyncio.run(generator.generate("Synthetic resume", "Synthetic job")) == result
    assert asyncio.run(generator.generate("Synthetic resume", "Synthetic job")) == result
    assert builds == [model]


def test_dashboard_defaults_to_openai_source(tmp_path, monkeypatch) -> None:
    result = _sample_result()

    async def generate(self, resume_text, job_text, *, diagnostics=False):
        assert len(resume_text) >= 40 and len(job_text) >= 40
        assert not diagnostics
        return result

    monkeypatch.setattr(dashboard.OpenAIResumeGenerator, "generate", generate)
    store = SQLiteApplicationStore(tmp_path / "studio.db")
    app = dashboard.create_app(store)
    origin = "http://127.0.0.1:8765"
    with TestClient(app, base_url=origin, headers={"Origin": origin}) as client:
        session = client.get("/session")
        assert session.status_code == 200
        client.headers["X-CSRF-Token"] = session.json()["csrf_token"]
        response = client.post(
            "/api/generate",
            data={"resume_text": "r" * 40, "job_description": "j" * 40},
        )

    assert response.status_code == 200
    assert response.json()["source"] == "openai"
    assert response.json()["result"]["target_role"] == "Python Developer"
    store.close()
