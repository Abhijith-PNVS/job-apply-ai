from job_apply.foundry_workflow import HostedReview, _review_routing_status
from job_apply.models import (
    CoverageSummary,
    ResumeVerificationFinding,
    ResumeVerificationResult,
    EvidenceState,
    RequirementLabel,
    RequirementTailoringContract,
    RoleIdentity,
    RoleTrack,
    SourceCitation,
    VerificationCode,
)


def contract(*, manager_state: EvidenceState = EvidenceState.EXACT) -> RequirementTailoringContract:
    requirement = RequirementLabel(
        id="req-manager",
        text="Directly manage and develop engineering teams",
        priority="P0",
        category="role_identity",
        evidence_state=manager_state,
        citations=[
            SourceCitation(
                source="job_description",
                locator="Responsibilities",
                quote="Manage, coach, and develop a team of engineers",
            ),
            *(
                [
                    SourceCitation(
                        source="resume",
                        locator="Experience",
                        quote=(
                            "Managed five engineers"
                            if manager_state is EvidenceState.EXACT
                            else "Partnered with engineering managers"
                        ),
                    )
                ]
                if manager_state is not EvidenceState.UNSUPPORTED
                else []
            ),
        ],
        intended_placements=["summary", "experience"],
    )
    requirements = [requirement]
    return RequirementTailoringContract(
        target_role="AI Engineering Manager",
        role_identity=RoleIdentity(track=RoleTrack.MANAGER, seniority="senior"),
        requirements=requirements,
        coverage=CoverageSummary.from_requirements(requirements),
    )


def passing_review() -> HostedReview:
    return HostedReview(
        verdict="pass", score=92, findings=[], revision_instructions=[]
    )


def test_routing_ready_only_when_model_and_verifier_pass() -> None:
    routing = _review_routing_status(
        contract(), passing_review(), ResumeVerificationResult.from_findings([])
    )

    assert routing.decision == "ready"
    assert routing.model_review_passed
    assert routing.deterministic_verifier_passed
    assert routing.fixable_violations == []
    assert routing.source_gaps == []


def test_routing_revises_fixable_resume_violation() -> None:
    verification = ResumeVerificationResult.from_findings(
        [
            ResumeVerificationFinding(
                code=VerificationCode.MISSING_PLACEMENT,
                message="Supported P0 management placement is absent.",
                requirement_id="req-manager",
                revision_instruction="Restore the cited management evidence.",
            )
        ]
    )

    routing = _review_routing_status(contract(), passing_review(), verification)

    assert routing.decision == "revise"
    assert routing.model_review_passed
    assert not routing.deterministic_verifier_passed
    assert routing.fixable_violations == [
        "Supported P0 management placement is absent."
    ]
    assert routing.source_gaps == []


def test_routing_stops_on_unresolvable_manager_identity_gap() -> None:
    routing = _review_routing_status(
        contract(manager_state=EvidenceState.UNSUPPORTED),
        passing_review(),
        ResumeVerificationResult.from_findings([]),
    )

    assert routing.decision == "unresolvable_source_gap"
    assert routing.fixable_violations == []
    assert routing.source_gaps == [
        "req-manager: Directly manage and develop engineering teams "
        "(manager identity lacks direct-management evidence)"
    ]
