import pytest
from pydantic import ValidationError

from job_apply.models import (
    CoveragePlacement,
    CoveragePlacementPlan,
    CoverageSummary,
    EvidenceState,
    RequirementCategory,
    RequirementLabel,
    RequirementPriority,
    RequirementTailoringContract,
    ResumePlacement,
    RoleIdentity,
    RoleTrack,
    Seniority,
    SourceCitation,
    exact_tool_mentioned,
)


def _requirement(
    *,
    requirement_id: str,
    priority: RequirementPriority,
    category: RequirementCategory,
    evidence_state: EvidenceState,
) -> RequirementLabel:
    citations = [
        SourceCitation(
            source="job_description",
            locator="Requirements, bullet 1",
            quote="Lead client-facing platform delivery.",
        )
    ]
    if evidence_state is not EvidenceState.UNSUPPORTED:
        citations.append(
            SourceCitation(
                source="resume",
                locator="Experience / Example Corp / bullet 2",
                quote=(
                    "Led customer platform delivery."
                    if evidence_state is not EvidenceState.CONTRADICTORY
                    else "Worked only on internal delivery."
                ),
            )
        )
    return RequirementLabel(
        id=requirement_id,
        text="Lead client-facing platform delivery",
        priority=priority,
        category=category,
        evidence_state=evidence_state,
        citations=citations,
        intended_placements=[ResumePlacement.SUMMARY, ResumePlacement.EXPERIENCE],
    )


def test_requirement_contract_captures_role_identity_and_deterministic_coverage() -> None:
    requirements = [
        _requirement(
            requirement_id="req-1",
            priority=RequirementPriority.P0,
            category=RequirementCategory.ROLE_IDENTITY,
            evidence_state=EvidenceState.EXACT,
        ),
        _requirement(
            requirement_id="req-2",
            priority=RequirementPriority.P1,
            category=RequirementCategory.EXACT_TOOL_FRAMEWORK,
            evidence_state=EvidenceState.TRANSFERABLE,
        ),
        _requirement(
            requirement_id="req-3",
            priority=RequirementPriority.P2,
            category=RequirementCategory.PREFERRED,
            evidence_state=EvidenceState.UNSUPPORTED,
        ),
        _requirement(
            requirement_id="req-4",
            priority=RequirementPriority.P3,
            category=RequirementCategory.SUPPORTING,
            evidence_state=EvidenceState.CONTRADICTORY,
        ),
    ]

    contract = RequirementTailoringContract(
        target_role="Senior Client Platform Manager",
        role_identity=RoleIdentity(
            track=RoleTrack.MANAGER,
            seniority=Seniority.SENIOR,
            domains=["platform engineering"],
            client_facing=True,
        ),
        requirements=requirements,
        coverage=CoverageSummary.from_requirements(requirements),
    )

    assert contract.role_identity.track is RoleTrack.MANAGER
    assert contract.coverage.overall.model_dump() == {
        "total": 4,
        "exact": 1,
        "transferable": 1,
        "unsupported": 1,
        "contradictory": 1,
        "coverage": 67,
    }
    assert list(contract.coverage.by_priority) == list(RequirementPriority)
    assert list(contract.coverage.by_category) == list(RequirementCategory)
    assert contract.model_dump(mode="json")["coverage"]["by_priority"]["P0"]["exact"] == 1
    assert contract.coverage.by_priority[RequirementPriority.P1].coverage == 50
    assert contract.coverage.by_category[RequirementCategory.PREFERRED].coverage == 0


def test_priority_weighting_prevents_low_priority_exact_matches_hiding_p0_gap() -> None:
    requirements = [
        _requirement(
            requirement_id="req-manager",
            priority=RequirementPriority.P0,
            category=RequirementCategory.ROLE_IDENTITY,
            evidence_state=EvidenceState.UNSUPPORTED,
        ),
        *[
            _requirement(
                requirement_id=f"req-technical-{index}",
                priority=RequirementPriority.P3,
                category=RequirementCategory.EXACT_TOOL_FRAMEWORK,
                evidence_state=EvidenceState.EXACT,
            )
            for index in range(1, 6)
        ],
    ]

    coverage = CoverageSummary.from_requirements(requirements)

    assert coverage.overall.coverage == 38
    assert coverage.by_priority[RequirementPriority.P0].coverage == 0
    assert coverage.by_category[RequirementCategory.ROLE_IDENTITY].coverage == 0
    assert coverage.by_category[RequirementCategory.EXACT_TOOL_FRAMEWORK].coverage == 100


def test_transferable_receives_half_credit_and_contradictory_receives_none() -> None:
    requirements = [
        _requirement(
            requirement_id="req-transferable",
            priority=RequirementPriority.P1,
            category=RequirementCategory.CORE_RESPONSIBILITY,
            evidence_state=EvidenceState.TRANSFERABLE,
        ),
        _requirement(
            requirement_id="req-contradictory",
            priority=RequirementPriority.P1,
            category=RequirementCategory.CORE_RESPONSIBILITY,
            evidence_state=EvidenceState.CONTRADICTORY,
        ),
    ]

    assert CoverageSummary.from_requirements(requirements).overall.coverage == 25


def test_supported_requirement_requires_candidate_evidence_citation() -> None:
    with pytest.raises(ValidationError, match="requires a resume or candidate"):
        RequirementLabel(
            id="req-1",
            text="Manage platform engineers",
            priority="P0",
            category="mandatory",
            evidence_state="exact",
            citations=[
                SourceCitation(
                    source="job_description",
                    locator="Requirements",
                    quote="Manage platform engineers",
                )
            ],
            intended_placements=["summary"],
        )


def test_unsupported_requirement_rejects_resume_evidence() -> None:
    with pytest.raises(ValidationError, match="unsupported evidence cannot cite"):
        RequirementLabel(
            id="req-1",
            text="Kubernetes",
            priority="P1",
            category="exact_tool_framework",
            evidence_state="unsupported",
            citations=[
                SourceCitation(
                    source="job_description",
                    locator="Requirements",
                    quote="Kubernetes",
                ),
                SourceCitation(
                    source="resume",
                    locator="Skills",
                    quote="Kubernetes",
                ),
            ],
            intended_placements=["omit"],
        )


def test_placement_plan_assigns_all_supported_labels_and_prioritizes_p0_p1() -> None:
    requirements = [
        _requirement(
            requirement_id="req-low",
            priority=RequirementPriority.P3,
            category=RequirementCategory.SUPPORTING,
            evidence_state=EvidenceState.EXACT,
        ),
        _requirement(
            requirement_id="req-transferable",
            priority=RequirementPriority.P1,
            category=RequirementCategory.EXACT_TOOL_FRAMEWORK,
            evidence_state=EvidenceState.TRANSFERABLE,
        ),
        _requirement(
            requirement_id="req-top",
            priority=RequirementPriority.P0,
            category=RequirementCategory.MANDATORY,
            evidence_state=EvidenceState.EXACT,
        ),
    ]
    contract = RequirementTailoringContract(
        target_role="Platform Lead",
        role_identity=RoleIdentity(),
        requirements=requirements,
        coverage=CoverageSummary.from_requirements(requirements),
    )

    plan = CoveragePlacementPlan.from_contract(contract)

    assert [item.requirement_id for item in plan.placements] == [
        "req-top",
        "req-transferable",
        "req-low",
    ]
    assert all(item.section is not ResumePlacement.OMIT for item in plan.placements)
    assert all(item.source_evidence for item in plan.placements)
    transferable = plan.placements[1]
    assert transferable.treatment == "transferable"
    assert "do not claim the exact JD label" in transferable.writing_instruction


def test_exact_tool_placement_rejects_non_exact_source_evidence() -> None:
    with pytest.raises(ValidationError, match="exact source evidence"):
        CoveragePlacement(
            requirement_id="req-langchain",
            label="LangChain",
            priority="P1",
            category="exact_tool_framework",
            evidence_state="exact",
            treatment="exact",
            section="technical_skills",
            jd_citation=SourceCitation(
                source="job_description", locator="Qualifications", quote="LangChain"
            ),
            source_evidence=[
                SourceCitation(source="resume", locator="Skills", quote="LangGraph")
            ],
            writing_instruction="Place exact tool.",
        )


def test_unsupported_management_is_gap_only_and_cannot_be_placed() -> None:
    requirement = _requirement(
        requirement_id="req-management",
        priority=RequirementPriority.P0,
        category=RequirementCategory.ROLE_IDENTITY,
        evidence_state=EvidenceState.UNSUPPORTED,
    )
    contract = RequirementTailoringContract(
        target_role="Engineering Manager",
        role_identity=RoleIdentity(track=RoleTrack.MANAGER),
        requirements=[requirement],
        coverage=CoverageSummary.from_requirements([requirement]),
    )

    item = CoveragePlacementPlan.from_contract(contract).placements[0]
    assert item.treatment == "gap_only"
    assert item.section is ResumePlacement.OMIT
    assert item.source_evidence == []

    with pytest.raises(ValidationError, match="gap-only"):
        CoveragePlacement(
            **item.model_dump(exclude={"section"}),
            section=ResumePlacement.SUMMARY,
        )


def test_contract_rejects_non_deterministic_coverage() -> None:
    requirements = [
        _requirement(
            requirement_id="req-1",
            priority=RequirementPriority.P0,
            category=RequirementCategory.MANDATORY,
            evidence_state=EvidenceState.EXACT,
        )
    ]
    incorrect = CoverageSummary.from_requirements([])

    with pytest.raises(ValidationError, match="coverage must be derived deterministically"):
        RequirementTailoringContract(
            target_role="Platform Manager",
            role_identity=RoleIdentity(),
            requirements=requirements,
            coverage=incorrect,
        )


def test_exact_tool_match_accepts_sentence_period_but_not_longer_name() -> None:
    assert exact_tool_mentioned("Java", "Production Java. services")
    assert not exact_tool_mentioned("Java", "JavaScript services")
    assert not exact_tool_mentioned("Java", "Java.js services")
    assert exact_tool_mentioned("C++", "Built C++ APIs.")
    assert not exact_tool_mentioned("Go", "Led go-to-market delivery")
    assert not exact_tool_mentioned("C", "Advised C-suite leaders")
    assert exact_tool_mentioned("Go", "Shipped Go services")
