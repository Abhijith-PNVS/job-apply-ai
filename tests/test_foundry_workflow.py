import asyncio

from langchain_core.messages import AIMessage, HumanMessage

from job_apply.foundry_workflow import (
    HostedMatch,
    HostedResult,
    HostedReview,
    build_hosted_graph,
    _message_text,
    _MATCHER_PROMPT,
    _REVIEWER_PROMPT,
    _WRITER_PROMPT,
)


class _StructuredRunner:
    def __init__(self, owner: "_FakeModel", schema: type) -> None:
        self.owner = owner
        self.schema = schema

    async def ainvoke(self, messages):
        if self.schema is HostedMatch:
            return HostedMatch(
                target_role="Applied AI Engineer",
                required_coverage=85,
                preferred_coverage=70,
                strengths=["Python", "LangGraph"],
                gaps=["No verified Kubernetes result"],
                strategy=["Lead with production agent orchestration"],
            )
        self.owner.review_calls += 1
        if self.owner.review_calls == 1:
            return HostedReview(
                verdict="revise",
                score=78,
                findings=["Result is not explicit."],
                revision_instructions=["Add a supported qualitative result."],
            )
        return HostedReview(
            verdict="pass",
            score=88,
            findings=[],
            revision_instructions=[],
        )


class _FakeModel:
    def __init__(self) -> None:
        self.writer_calls = 0
        self.review_calls = 0

    def with_structured_output(self, schema, **kwargs):
        return _StructuredRunner(self, schema)

    async def ainvoke(self, messages):
        self.writer_calls += 1
        return AIMessage(content=f"# Resume draft {self.writer_calls}")


def test_foundry_workflow_revises_and_returns_side_effect_free_result() -> None:
    model = _FakeModel()
    graph = build_hosted_graph(model)  # type: ignore[arg-type]

    state = asyncio.run(
        graph.ainvoke(
            {
                "messages": [
                    HumanMessage(
                        content="Resume: Python engineer. Job: Applied AI engineer."
                    )
                ]
            }
        )
    )
    result = HostedResult.model_validate_json(state["messages"][-1].content)

    assert model.writer_calls == 2
    assert model.review_calls == 2
    assert result.status == "ready_for_local_review"
    assert result.revision_count == 1
    assert result.requires_local_approval
    assert not result.automatic_submission_permitted


def test_responses_reasoning_blocks_do_not_leak_into_resume_text() -> None:
    message = AIMessage(
        content=[
            {"type": "reasoning", "encrypted_content": "secret-internal-state"},
            {"type": "text", "text": "# Clean resume"},
        ]
    )

    assert _message_text(message) == "# Clean resume"


def test_hosted_prompts_require_source_grounding_and_percentage_coverage() -> None:
    assert "integer percentages" in _MATCHER_PROMPT
    assert "Never add" in _WRITER_PROMPT
    assert "Omit sections" in _WRITER_PROMPT
    assert "Optimize the resume for the target job" in _WRITER_PROMPT
    assert "direct or transferable evidence" in _WRITER_PROMPT
    assert "never convert transferable experience" in _WRITER_PROMPT
    assert "reverse chronological order" in _WRITER_PROMPT
    assert "keep each employer and role as one contiguous" in _WRITER_PROMPT
    assert "unsupported addition" in _REVIEWER_PROMPT
    assert "Review target-job coverage before source preservation" in _REVIEWER_PROMPT
    assert "resolve an identified blocker" in _REVIEWER_PROMPT
    assert "each role is contiguous" in _REVIEWER_PROMPT
