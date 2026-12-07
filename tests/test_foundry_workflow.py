import asyncio

from langchain_core.messages import AIMessage, HumanMessage

from job_apply.foundry_workflow import (
    EvidenceLinkResult,
    HostedMatch,
    MatcherResult,
    HostedResult,
    HostedReview,
    build_hosted_graph,
    _message_text,
    _MATCHER_PROMPT,
    _REVIEWER_PROMPT,
    _WRITER_PROMPT,
)
from job_apply.models import (
    JDAnalysis,
    JDRequirementLabel,
    RequirementLabel,
    RoleIdentity,
    SourceCitation,
)


class _StructuredRunner:
    def __init__(self, owner: "_FakeModel", schema: type) -> None:
        self.owner = owner
        self.schema = schema

    async def ainvoke(self, messages):
        if self.schema is JDAnalysis:
            return JDAnalysis(
                target_role="Applied AI Engineer",
                role_identity=RoleIdentity(),
                requirements=[
                    JDRequirementLabel(
                        id="req-1",
                        text="Python",
                        priority="P0",
                        category="exact_tool_framework",
                        citation=SourceCitation(
                            source="job_description", locator="Job", quote="Python"
                        ),
                        intended_placements=["technical_skills"],
                    )
                ],
            )
        if self.schema is EvidenceLinkResult:
            return EvidenceLinkResult(
                requirements=[
                    RequirementLabel(
                        id="req-1",
                        text="Python",
                        priority="P0",
                        category="exact_tool_framework",
                        evidence_state="exact",
                        citations=[
                            SourceCitation(
                                source="job_description", locator="Job", quote="Python"
                            ),
                            SourceCitation(
                                source="resume", locator="Resume", quote="Python engineer"
                            ),
                        ],
                        intended_placements=["technical_skills"],
                    )
                ]
            )
        if self.schema is MatcherResult:
            return MatcherResult(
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
        return AIMessage(content=(
            "# Ada Candidate\nada@example.com | Seattle, WA\n"
            "## PROFESSIONAL SUMMARY\nPython engineer.\n"
            "## TECHNICAL SKILLS\n- Languages: Python\n"
            "## PROFESSIONAL EXPERIENCE\n"
            "### Example Corp | 2022 - Present\n"
            "*Engineer | Seattle, WA*\n- Built Python services.\n"
            "## EDUCATION\n### Example University | 2022\n"
            "*B.S., Computer Science*"
        ))


class _LowScoreReviewRunner:
    def __init__(self, owner: "_LowScoreModel") -> None:
        self.owner = owner

    async def ainvoke(self, messages):
        self.owner.review_calls += 1
        return HostedReview(
            verdict="pass",
            score=70,
            findings=[],
            revision_instructions=[],
        )


class _LowScoreModel(_FakeModel):
    def with_structured_output(self, schema, **kwargs):
        if schema is HostedReview:
            return _LowScoreReviewRunner(self)
        return super().with_structured_output(schema, **kwargs)


class _EmptyWriterModel(_LowScoreModel):
    async def ainvoke(self, messages):
        self.writer_calls += 1
        return AIMessage(content="")


def test_foundry_workflow_revises_and_returns_side_effect_free_result() -> None:
    model = _FakeModel()
    graph = build_hosted_graph(model)  # type: ignore[arg-type]

    state = asyncio.run(
        graph.ainvoke(
            {
                "messages": [
                    HumanMessage(
                        content=(
                            "RESUME:\n# Ada Candidate\nada@example.com | Seattle, WA\n"
                            "## PROFESSIONAL SUMMARY\nPython engineer.\n"
                            "## TECHNICAL SKILLS\n- Languages: Python\n"
                            "## PROFESSIONAL EXPERIENCE\n"
                            "### Example Corp | 2022 - Present\n"
                            "*Engineer | Seattle, WA*\n- Built Python services.\n"
                            "## EDUCATION\n### Example University | 2022\n"
                            "*B.S., Computer Science*\n\n"
                            "JOB DESCRIPTION:\nApplied AI engineer using Python."
                        )
                    )
                ]
            }
        )
    )
    result = HostedResult.model_validate_json(state["messages"][-1].content)

    assert model.writer_calls == 2
    assert model.review_calls == 2
    assert result.status == "ready_for_local_review"
    assert result.routing is not None
    assert result.routing.decision == "ready"
    assert result.routing.model_review_passed
    assert result.routing.deterministic_verifier_passed
    assert result.revision_count == 1
    assert result.requires_local_approval
    assert not result.automatic_submission_permitted
    assert result.verification.passed
    assert result.match.required_coverage == 100
    assert result.match.preferred_coverage == 0


def test_responses_reasoning_blocks_do_not_leak_into_resume_text() -> None:
    message = AIMessage(
        content=[
            {"type": "reasoning", "encrypted_content": "secret-internal-state"},
            {"type": "text", "text": "# Clean resume"},
        ]
    )

    assert _message_text(message) == "# Clean resume"


def test_foundry_workflow_preserves_human_input_across_turns() -> None:
    model = _FakeModel()
    graph = build_hosted_graph(model)  # type: ignore[arg-type]

    state = asyncio.run(graph.ainvoke({"messages": [
        HumanMessage(content="RESUME:\nPython engineer."),
        AIMessage(content="Candidate has fabricated Kubernetes experience."),
        HumanMessage(content="JOB DESCRIPTION:\nApplied AI engineer using Python."),
    ]}))

    assert state["source_resume"] == "Python engineer."
    assert "fabricated" not in state["source_resume"]
    assert state["job_description"] == "Applied AI engineer using Python."


def test_foundry_workflow_rejects_pass_below_score_threshold() -> None:
    model = _LowScoreModel()
    graph = build_hosted_graph(model)  # type: ignore[arg-type]

    state = asyncio.run(graph.ainvoke({"messages": [HumanMessage(content=(
        "RESUME:\n# Ada Candidate\nPython engineer.\n\n"
        "JOB DESCRIPTION:\nApplied AI engineer using Python."
    ))]}))
    result = HostedResult.model_validate_json(state["messages"][-1].content)

    assert result.status == "revision_limit_reached"
    assert result.routing is not None
    assert result.routing.decision == "revise"
    assert not result.routing.model_review_passed
    assert model.review_calls == 3


def test_empty_writer_outputs_still_exhaust_revision_limit() -> None:
    model = _EmptyWriterModel()
    graph = build_hosted_graph(model)  # type: ignore[arg-type]

    state = asyncio.run(graph.ainvoke({"messages": [HumanMessage(content=(
        "RESUME:\n# Ada Candidate\nPython engineer.\n\n"
        "JOB DESCRIPTION:\nApplied AI engineer using Python."
    ))]}))
    result = HostedResult.model_validate_json(state["messages"][-1].content)

    assert model.writer_calls == 3
    assert result.revision_count == 2
    assert result.status == "revision_limit_reached"


def test_hosted_prompts_require_source_grounding_and_percentage_coverage() -> None:
    assert "Coverage is calculated by" in _MATCHER_PROMPT
    assert "do not calculate, estimate, or override" in _MATCHER_PROMPT
    assert "Start with the original as the baseline" in _WRITER_PROMPT
    assert "gap-only unsupported or" in _WRITER_PROMPT
    assert "must never appear as a candidate claim" in _WRITER_PROMPT
    assert "name and contact details, employer names, historical job titles" in _WRITER_PROMPT
    assert "Retain every source role" in _WRITER_PROMPT
    assert "reorder supported" in _WRITER_PROMPT
    assert "marks that exact tool/framework placement as `exact`" in _WRITER_PROMPT
    assert "Never add" in _WRITER_PROMPT
    assert "Optimize the resume for the target job" in _WRITER_PROMPT
    assert "direct or transferable evidence" in _WRITER_PROMPT
    assert "never convert transferable experience" in _WRITER_PROMPT
    assert "Follow this exact Markdown structure" in _WRITER_PROMPT
    assert "EMPLOYER | START DATE - END DATE" in _WRITER_PROMPT
    assert "Do not emit tables" in _WRITER_PROMPT
    assert "reverse chronological order" in _WRITER_PROMPT
    assert "keep each employer and role as one contiguous" in _WRITER_PROMPT
    assert "role identity and seniority" in _REVIEWER_PROMPT
    assert "mandatory qualifications" in _REVIEWER_PROMPT
    assert "core ownership and scope" in _REVIEWER_PROMPT
    assert "exact named tools/frameworks" in _REVIEWER_PROMPT
    assert "preferred qualifications" in _REVIEWER_PROMPT
    assert "evidence integrity" in _REVIEWER_PROMPT
    assert "candidate identity and chronology" in _REVIEWER_PROMPT
    assert "unsupported" in _REVIEWER_PROMPT
    assert "binding coverage placement contract" in _REVIEWER_PROMPT
    assert "Compare the resume" in _REVIEWER_PROMPT
    assert "gap-only label" in _REVIEWER_PROMPT
    assert "Review target-job coverage before source preservation" in _REVIEWER_PROMPT
    assert "resolve an identified blocker" in _REVIEWER_PROMPT
    assert "each source role is retained as one contiguous" in _REVIEWER_PROMPT
