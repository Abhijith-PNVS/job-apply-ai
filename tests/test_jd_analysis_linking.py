import asyncio

from langchain_core.messages import AIMessage, HumanMessage

from job_apply.foundry_workflow import (
    EvidenceLinkResult,
    HostedMatch,
    MatcherResult,
    HostedResult,
    HostedReview,
    build_hosted_graph,
)
from job_apply.models import (
    EvidenceState,
    JDAnalysis,
    JDRequirementLabel,
    RequirementCategory,
    RequirementLabel,
    RoleIdentity,
    RoleTrack,
    Seniority,
    SourceCitation,
)


class _StructuredRunner:
    def __init__(self, owner: "_FakeModel", schema: type) -> None:
        self.owner = owner
        self.schema = schema

    async def ainvoke(self, messages):
        prompt = messages[-1].content
        self.owner.structured_inputs[self.schema] = prompt
        if self.schema is JDAnalysis:
            assert "Managed collaboration with engineering managers" not in prompt
            assert "LangGraph" not in prompt
            return JDAnalysis(
                target_role="Engineering Manager, LangChain",
                role_identity=RoleIdentity(
                    track=RoleTrack.MANAGER,
                    seniority=Seniority.SENIOR,
                    domains=["AI agents"],
                    client_facing=False,
                ),
                requirements=[
                    JDRequirementLabel(
                        id="req-management",
                        text="Directly manage engineers",
                        priority="P0",
                        category="role_identity",
                        citation=SourceCitation(
                            source="job_description",
                            locator="Responsibilities, bullet 1",
                            quote="Directly manage a team of engineers",
                        ),
                        intended_placements=["summary", "experience"],
                    ),
                    JDRequirementLabel(
                        id="req-langchain",
                        text="LangChain",
                        priority="P1",
                        category="exact_tool_framework",
                        citation=SourceCitation(
                            source="job_description",
                            locator="Qualifications, bullet 2",
                            quote="Production LangChain experience",
                        ),
                        intended_placements=["technical_skills", "experience"],
                    ),
                ],
            )
        if self.schema is EvidenceLinkResult:
            assert "Directly manage engineers" in prompt
            assert "LangChain" in prompt
            assert "Managed collaboration with engineering managers" in prompt
            assert "LangGraph" in prompt
            return EvidenceLinkResult(
                requirements=[
                    RequirementLabel(
                        id="req-management",
                        text="Directly manage engineers",
                        priority="P0",
                        category="role_identity",
                        evidence_state="unsupported",
                        citations=[
                            SourceCitation(
                                source="job_description",
                                locator="Responsibilities, bullet 1",
                                quote="Directly manage a team of engineers",
                            ),
                        ],
                        intended_placements=["summary", "experience"],
                        rationale="Management collaboration does not prove direct reports.",
                    ),
                    RequirementLabel(
                        id="req-langchain",
                        text="LangChain",
                        priority="P1",
                        category=RequirementCategory.EXACT_TOOL_FRAMEWORK,
                        evidence_state=EvidenceState.TRANSFERABLE,
                        citations=[
                            SourceCitation(
                                source="job_description",
                                locator="Qualifications, bullet 2",
                                quote="Production LangChain experience",
                            ),
                            SourceCitation(
                                source="resume",
                                locator="Skills",
                                quote="LangGraph",
                            ),
                        ],
                        intended_placements=["technical_skills", "experience"],
                        rationale="LangGraph is related but is not exact LangChain evidence.",
                    ),
                ]
            )
        if self.schema is MatcherResult:
            return MatcherResult(
                target_role="Engineering Manager, LangChain",
                required_coverage=0,
                preferred_coverage=0,
                strengths=["AI agent orchestration"],
                gaps=["No direct-management or exact LangChain evidence"],
                strategy=["Position related experience as transferable"],
            )
        self.owner.review_calls += 1
        self.owner.reviewer_prompt = prompt
        return HostedReview(
            verdict="pass", score=90, findings=[], revision_instructions=[]
        )


class _EYLikeStructuredRunner(_StructuredRunner):
    async def ainvoke(self, messages):
        if self.schema is JDAnalysis:
            return JDAnalysis(
                target_role="AI Engineering Manager",
                role_identity=RoleIdentity(
                    track=RoleTrack.MANAGER,
                    seniority=Seniority.SENIOR,
                    domains=["AI transformation"],
                    client_facing=True,
                ),
                requirements=[
                    JDRequirementLabel(
                        id="req-manager",
                        text="Directly manage and develop engineering teams",
                        priority="P0",
                        category="role_identity",
                        citation=SourceCitation(
                            source="job_description",
                            locator="Responsibilities",
                            quote="Manage, coach, and develop a team of engineers",
                        ),
                        intended_placements=["summary", "experience"],
                    ),
                    *[
                        JDRequirementLabel(
                            id=f"req-tech-{index}",
                            text=tool,
                            priority="P3",
                            category="exact_tool_framework",
                            citation=SourceCitation(
                                source="job_description",
                                locator="Qualifications",
                                quote=tool,
                            ),
                            intended_placements=["technical_skills"],
                        )
                        for index, tool in enumerate(
                            ["Python", "Azure", "LangGraph", "OpenAI", "Kubernetes"],
                            start=1,
                        )
                    ],
                ],
            )
        if self.schema is EvidenceLinkResult:
            analysis = JDAnalysis.model_validate_json(
                messages[-1].content.split("JD ANALYSIS:\n", 1)[1].split("\n\nSOURCE RESUME:", 1)[0]
            )
            requirements = []
            for label in analysis.requirements:
                is_manager = label.id == "req-manager"
                citations = [label.citation]
                if not is_manager:
                    citations.append(
                        SourceCitation(
                            source="resume", locator="Skills", quote=label.text
                        )
                    )
                requirements.append(
                    RequirementLabel(
                        **label.model_dump(exclude={"citation"}),
                        evidence_state="unsupported" if is_manager else "exact",
                        citations=citations,
                    )
                )
            return EvidenceLinkResult(requirements=requirements)
        return await super().ainvoke(messages)


class _FakeModel:
    def __init__(self) -> None:
        self.structured_inputs: dict[type, str] = {}
        self.review_calls = 0
        self.writer_prompt = ""
        self.writer_system_prompt = ""
        self.reviewer_prompt = ""

    def with_structured_output(self, schema, **kwargs):
        return _StructuredRunner(self, schema)

    async def ainvoke(self, messages):
        self.writer_system_prompt = messages[0].content
        self.writer_prompt = messages[-1].content
        return AIMessage(content="# Grounded resume")


class _EYLikeFakeModel(_FakeModel):
    def with_structured_output(self, schema, **kwargs):
        return _EYLikeStructuredRunner(self, schema)

    async def ainvoke(self, messages):
        self.writer_system_prompt = messages[0].content
        self.writer_prompt = messages[-1].content
        return AIMessage(content=(
            "# Ada Candidate\nada@example.com | Seattle, WA\n"
            "## PROFESSIONAL SUMMARY\nAI engineer.\n"
            "## TECHNICAL SKILLS\n- Tools: Python, Azure, LangGraph, OpenAI, Kubernetes\n"
            "## PROFESSIONAL EXPERIENCE\n"
            "### Example Corp | 2022 - Present\n"
            "*Engineer | Seattle, WA*\n- Built AI systems.\n"
            "## EDUCATION\n### Example University | 2022\n"
            "*B.S., Computer Science*"
        ))


def test_jd_analysis_is_isolated_and_linking_preserves_transferable_boundaries() -> None:
    model = _FakeModel()
    graph = build_hosted_graph(model)  # type: ignore[arg-type]

    state = asyncio.run(
        graph.ainvoke(
            {
                "messages": [
                    HumanMessage(
                        content=(
                            "RESUME:\nManaged collaboration with engineering managers. "
                            "Built agents with LangGraph.\n\n"
                            "JOB DESCRIPTION:\nDirectly manage a team of engineers. "
                            "Production LangChain experience."
                        )
                    )
                ]
            }
        )
    )
    result = HostedResult.model_validate_json(state["messages"][-1].content)
    contract = result.match.requirement_contract

    assert contract is not None
    states = {item.id: item.evidence_state for item in contract.requirements}
    assert states["req-management"] is EvidenceState.UNSUPPORTED
    assert states["req-langchain"] is EvidenceState.TRANSFERABLE
    assert contract.coverage.overall.unsupported == 1
    assert contract.coverage.overall.transferable == 1
    assert contract.coverage.overall.coverage == 17
    assert result.match.required_coverage == 17
    assert result.match.preferred_coverage == 0
    assert "BINDING COVERAGE PLACEMENT CONTRACT" in model.writer_prompt
    assert "SOURCE RESUME (identity/history fields are immutable)" in model.writer_prompt
    assert "JOB DESCRIPTION (context only; never evidence" in model.writer_prompt
    assert '"immutable_source_fields":["name","contact","employers","historical_titles","employment_dates","education"]' in model.writer_prompt
    assert '"requirement_id":"req-management"' in model.writer_prompt
    assert '"treatment":"gap_only"' in model.writer_prompt
    assert '"section":"omit"' in model.writer_prompt
    assert '"requirement_id":"req-langchain"' in model.writer_prompt
    assert '"treatment":"transferable"' in model.writer_prompt
    assert '"section":"technical_skills"' in model.writer_prompt
    assert "every supported P0/P1" in model.writer_system_prompt
    assert "every supported P2/P3" in model.writer_system_prompt
    assert "BINDING COVERAGE PLACEMENT CONTRACT" in model.reviewer_prompt


def test_linker_rejects_missing_duplicate_or_mutated_jd_labels() -> None:
    from job_apply.foundry_workflow import _requirement_contract

    analysis = JDAnalysis(
        target_role="AI Engineer",
        role_identity=RoleIdentity(),
        requirements=[
            JDRequirementLabel(
                id="req-python",
                text="Python",
                priority="P0",
                category="exact_tool_framework",
                citation=SourceCitation(
                    source="job_description", locator="Qualifications", quote="Python"
                ),
                intended_placements=["technical_skills"],
            ),
            JDRequirementLabel(
                id="req-azure",
                text="Azure",
                priority="P1",
                category="exact_tool_framework",
                citation=SourceCitation(
                    source="job_description", locator="Qualifications", quote="Azure"
                ),
                intended_placements=["technical_skills"],
            ),
        ],
    )
    python = RequirementLabel(
        id="req-python",
        text="Python",
        priority="P0",
        category="exact_tool_framework",
        evidence_state="exact",
        citations=[
            analysis.requirements[0].citation,
            SourceCitation(source="resume", locator="Skills", quote="Python"),
        ],
        intended_placements=["technical_skills"],
    )

    for linked, message in [
        ([python], "every JD label exactly once"),
        ([python, python], "every JD label exactly once"),
        (
            [
                python,
                RequirementLabel(
                    id="req-azure",
                    text="Azure Cloud",
                    priority="P1",
                    category="exact_tool_framework",
                    evidence_state="exact",
                    citations=[
                        analysis.requirements[1].citation,
                        SourceCitation(source="resume", locator="Skills", quote="Azure Cloud"),
                    ],
                    intended_placements=["technical_skills"],
                ),
            ],
            "changed a JD label",
        ),
    ]:
        import pytest

        with pytest.raises(ValueError, match=message):
            _requirement_contract(analysis, EvidenceLinkResult(requirements=linked))


def test_exact_tool_validation_accepts_canonical_tool_from_jd_citation() -> None:
    from job_apply.foundry_workflow import _requirement_contract

    analysis = JDAnalysis(
        target_role="AI Engineer",
        role_identity=RoleIdentity(),
        requirements=[
            JDRequirementLabel(
                id="req-python",
                text="Demonstrate proficiency with Python.",
                priority="P0",
                category="exact_tool_framework",
                citation=SourceCitation(
                    source="job_description", locator="Qualifications", quote="Python"
                ),
                intended_placements=["technical_skills"],
            )
        ],
    )
    linked = RequirementLabel(
        id="req-python",
        text="Demonstrate proficiency with Python.",
        priority="P0",
        category="exact_tool_framework",
        evidence_state="exact",
        citations=[
            analysis.requirements[0].citation,
            SourceCitation(
                source="resume", locator="Experience", quote="Built production Python APIs."
            ),
        ],
        intended_placements=["technical_skills"],
    )

    contract = _requirement_contract(
        analysis, EvidenceLinkResult(requirements=[linked])
    )

    assert contract.requirements[0].evidence_state is EvidenceState.EXACT


def test_exact_tool_validation_rejects_related_but_different_tool() -> None:
    from job_apply.foundry_workflow import _requirement_contract

    analysis = JDAnalysis(
        target_role="AI Engineer",
        role_identity=RoleIdentity(),
        requirements=[
            JDRequirementLabel(
                id="req-langchain",
                text="LangChain",
                priority="P0",
                category="exact_tool_framework",
                citation=SourceCitation(
                    source="job_description", locator="Qualifications", quote="LangChain"
                ),
                intended_placements=["technical_skills"],
            )
        ],
    )
    linked = RequirementLabel(
        id="req-langchain",
        text="LangChain",
        priority="P0",
        category="exact_tool_framework",
        evidence_state="exact",
        citations=[
            analysis.requirements[0].citation,
            SourceCitation(
                source="resume", locator="Experience", quote="Built LangGraph workflows."
            ),
        ],
        intended_placements=["technical_skills"],
    )

    import pytest

    with pytest.raises(ValueError, match="exact named tools require exact source evidence"):
        _requirement_contract(analysis, EvidenceLinkResult(requirements=[linked]))


def test_ey_like_manager_gap_dominates_low_priority_technical_matches() -> None:
    model = _EYLikeFakeModel()
    state = asyncio.run(
        build_hosted_graph(model).ainvoke(  # type: ignore[arg-type]
            {
                "messages": [
                    HumanMessage(
                        content=(
                            "RESUME:\nPython, Azure, LangGraph, OpenAI, Kubernetes. "
                            "Partnered with engineering managers.\n\n"
                            "JOB DESCRIPTION:\nManage, coach, and develop a team of "
                            "engineers using Python, Azure, LangGraph, OpenAI, and Kubernetes."
                        )
                    )
                ]
            }
        )
    )
    result = HostedResult.model_validate_json(state["messages"][-1].content)
    contract = result.match.requirement_contract

    assert contract is not None
    assert contract.coverage.by_category[RequirementCategory.ROLE_IDENTITY].coverage == 0
    assert contract.coverage.by_category[RequirementCategory.EXACT_TOOL_FRAMEWORK].coverage == 100
    assert contract.coverage.overall.coverage == 38
    assert result.match.required_coverage == 38
    assert '"requirement_id":"req-manager"' in model.writer_prompt
    assert '"treatment":"gap_only"' in model.writer_prompt
    assert '"section":"omit"' in model.writer_prompt
    assert result.status == "unresolvable_source_gap"
    assert result.revision_count == 0
    assert result.routing is not None
    assert result.routing.decision == "unresolvable_source_gap"
    assert "manager identity lacks direct-management evidence" in result.routing.source_gaps[0]
