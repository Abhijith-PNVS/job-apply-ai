"""Typed contracts shared by the spike agents and graph."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator
from typing_extensions import NotRequired, TypedDict


def exact_tool_mentioned(label: str, text: str) -> bool:
    """Match a whole tool name, allowing sentence punctuation after it."""

    term = label.strip()
    if not term:
        return False
    suffix = r"(?![\w+#]|\.(?=[\w+#]))"
    if term.casefold() in {"go", "c", "r"}:
        # Short language names otherwise match ordinary hyphenated phrases
        # such as "go-to-market" or "C-suite".
        suffix = r"(?![\w+#]|\.(?=[\w+#])|-[a-z])"
    pattern = rf"(?<![\w+#.]){re.escape(term)}{suffix}"
    return re.search(pattern, text, re.IGNORECASE) is not None


class RoleTrack(StrEnum):
    MANAGER = "manager"
    INDIVIDUAL_CONTRIBUTOR = "individual_contributor"
    HYBRID = "hybrid"
    UNSPECIFIED = "unspecified"


class Seniority(StrEnum):
    ENTRY = "entry"
    MID = "mid"
    SENIOR = "senior"
    STAFF = "staff"
    PRINCIPAL = "principal"
    DIRECTOR = "director"
    EXECUTIVE = "executive"
    UNSPECIFIED = "unspecified"


class RequirementPriority(StrEnum):
    P0 = "P0"
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"


class RequirementCategory(StrEnum):
    MANDATORY = "mandatory"
    ROLE_IDENTITY = "role_identity"
    CORE_RESPONSIBILITY = "core_responsibility"
    EXACT_TOOL_FRAMEWORK = "exact_tool_framework"
    PREFERRED = "preferred"
    SUPPORTING = "supporting"


class EvidenceState(StrEnum):
    EXACT = "exact"
    TRANSFERABLE = "transferable"
    UNSUPPORTED = "unsupported"
    CONTRADICTORY = "contradictory"


class ResumePlacement(StrEnum):
    SUMMARY = "summary"
    TECHNICAL_SKILLS = "technical_skills"
    EXPERIENCE = "experience"
    PROJECTS = "projects"
    EDUCATION = "education"
    OMIT = "omit"


class RoleIdentity(BaseModel):
    track: RoleTrack = RoleTrack.UNSPECIFIED
    seniority: Seniority = Seniority.UNSPECIFIED
    domains: list[str] = Field(default_factory=list)
    client_facing: bool | None = None


class SourceCitation(BaseModel):
    source: Literal["resume", "job_description", "candidate_clarification"]
    locator: str = Field(min_length=1)
    quote: str = Field(min_length=1)


class JDRequirementLabel(BaseModel):
    """A requirement extracted from the JD before candidate evidence is visible."""

    id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    priority: RequirementPriority
    category: RequirementCategory
    citation: SourceCitation
    intended_placements: list[ResumePlacement] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_job_citation(self) -> Self:
        if self.citation.source != "job_description":
            raise ValueError("JD labels must cite only the job description")
        return self


class JDAnalysis(BaseModel):
    target_role: str = Field(min_length=1)
    role_identity: RoleIdentity
    requirements: list[JDRequirementLabel] = Field(default_factory=list)


class RequirementLabel(BaseModel):
    id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    priority: RequirementPriority
    category: RequirementCategory
    evidence_state: EvidenceState
    citations: list[SourceCitation] = Field(default_factory=list)
    intended_placements: list[ResumePlacement] = Field(min_length=1)
    rationale: str = ""

    @model_validator(mode="after")
    def validate_evidence_citations(self) -> Self:
        job_citations = [
            citation for citation in self.citations if citation.source == "job_description"
        ]
        candidate_citations = [
            citation for citation in self.citations if citation.source != "job_description"
        ]
        if not job_citations:
            raise ValueError("every requirement requires a job description citation")
        if self.evidence_state is not EvidenceState.UNSUPPORTED and not candidate_citations:
            raise ValueError(
                "exact, transferable, or contradictory evidence requires a resume or "
                "candidate clarification citation"
            )
        if self.evidence_state is EvidenceState.UNSUPPORTED and candidate_citations:
            raise ValueError(
                "unsupported evidence cannot cite resume or candidate clarification evidence"
            )
        return self


class CoverageCount(BaseModel):
    total: int = Field(ge=0)
    exact: int = Field(ge=0)
    transferable: int = Field(ge=0)
    unsupported: int = Field(ge=0)
    contradictory: int = Field(ge=0)
    coverage: int = Field(ge=0, le=100)

    @model_validator(mode="after")
    def validate_total(self) -> Self:
        states = self.exact + self.transferable + self.unsupported + self.contradictory
        if states != self.total:
            raise ValueError("coverage state counts must sum to total")
        return self


class CoverageSummary(BaseModel):
    overall: CoverageCount
    by_priority: dict[RequirementPriority, CoverageCount]
    by_category: dict[RequirementCategory, CoverageCount]

    @classmethod
    def from_requirements(cls, requirements: list[RequirementLabel]) -> Self:
        priority_weights = {
            RequirementPriority.P0: 8,
            RequirementPriority.P1: 4,
            RequirementPriority.P2: 2,
            RequirementPriority.P3: 1,
        }
        evidence_values = {
            EvidenceState.EXACT: 1.0,
            EvidenceState.TRANSFERABLE: 0.5,
            EvidenceState.UNSUPPORTED: 0.0,
            EvidenceState.CONTRADICTORY: 0.0,
        }

        def count(items: list[RequirementLabel]) -> CoverageCount:
            possible = sum(priority_weights[item.priority] for item in items)
            earned = sum(
                priority_weights[item.priority] * evidence_values[item.evidence_state]
                for item in items
            )
            coverage = round(100 * earned / possible) if possible else 0
            return CoverageCount(
                total=len(items),
                exact=sum(item.evidence_state is EvidenceState.EXACT for item in items),
                transferable=sum(
                    item.evidence_state is EvidenceState.TRANSFERABLE for item in items
                ),
                unsupported=sum(
                    item.evidence_state is EvidenceState.UNSUPPORTED for item in items
                ),
                contradictory=sum(
                    item.evidence_state is EvidenceState.CONTRADICTORY for item in items
                ),
                coverage=coverage,
            )

        return cls(
            overall=count(requirements),
            by_priority={
                priority: count([item for item in requirements if item.priority is priority])
                for priority in RequirementPriority
            },
            by_category={
                category: count([item for item in requirements if item.category is category])
                for category in RequirementCategory
            },
        )


class RequirementTailoringContract(BaseModel):
    target_role: str = Field(min_length=1)
    role_identity: RoleIdentity
    requirements: list[RequirementLabel] = Field(default_factory=list)
    coverage: CoverageSummary

    @model_validator(mode="after")
    def validate_coverage(self) -> Self:
        expected = CoverageSummary.from_requirements(self.requirements)
        if self.coverage != expected:
            raise ValueError("coverage must be derived deterministically from requirements")
        return self


class PlacementTreatment(StrEnum):
    EXACT = "exact"
    TRANSFERABLE = "transferable"
    GAP_ONLY = "gap_only"


class CoveragePlacement(BaseModel):
    """A deterministic writing instruction for one evidence-linked JD label."""

    requirement_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    priority: RequirementPriority
    category: RequirementCategory
    evidence_state: EvidenceState
    treatment: PlacementTreatment
    section: ResumePlacement
    jd_citation: SourceCitation
    source_evidence: list[SourceCitation] = Field(default_factory=list)
    writing_instruction: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_placement(self) -> Self:
        if self.jd_citation.source != "job_description":
            raise ValueError("placement JD citation must cite the job description")
        if any(citation.source == "job_description" for citation in self.source_evidence):
            raise ValueError("placement source evidence must cite only candidate sources")

        supported = self.evidence_state in {EvidenceState.EXACT, EvidenceState.TRANSFERABLE}
        expected_treatment = (
            PlacementTreatment(self.evidence_state.value)
            if supported
            else PlacementTreatment.GAP_ONLY
        )
        if self.treatment is not expected_treatment:
            raise ValueError("placement treatment must match the linked evidence state")
        if supported:
            if self.section is ResumePlacement.OMIT:
                raise ValueError("supported labels must be assigned to a resume section")
            if not self.source_evidence:
                raise ValueError("supported placements require cited candidate evidence")
            if (
                self.category is RequirementCategory.EXACT_TOOL_FRAMEWORK
                and self.treatment is PlacementTreatment.EXACT
                and not any(
                    exact_tool_mentioned(self.label, citation.quote)
                    for citation in self.source_evidence
                )
            ):
                raise ValueError("exact tools may be placed only from exact source evidence")
        else:
            if self.section is not ResumePlacement.OMIT:
                raise ValueError("unsupported or contradictory labels must be gap-only")
        return self


_IMMUTABLE_RESUME_FIELDS = (
    "name",
    "contact",
    "employers",
    "historical_titles",
    "employment_dates",
    "education",
)


class CoveragePlacementPlan(BaseModel):
    """Complete, priority-ordered mapping from JD labels to truthful resume usage."""

    placements: list[CoveragePlacement] = Field(default_factory=list)
    immutable_source_fields: tuple[str, ...] = _IMMUTABLE_RESUME_FIELDS

    @model_validator(mode="after")
    def validate_plan(self) -> Self:
        ids = [item.requirement_id for item in self.placements]
        if len(ids) != len(set(ids)):
            raise ValueError("placement plan must contain each requirement at most once")
        if self.immutable_source_fields != _IMMUTABLE_RESUME_FIELDS:
            raise ValueError("immutable resume identity and history fields must be preserved")
        return self

    @classmethod
    def from_contract(cls, contract: RequirementTailoringContract) -> Self:
        priority_rank = {priority: index for index, priority in enumerate(RequirementPriority)}
        requirements = sorted(
            contract.requirements,
            key=lambda item: priority_rank[item.priority],
        )
        placements: list[CoveragePlacement] = []
        for requirement in requirements:
            jd_citation = next(
                citation
                for citation in requirement.citations
                if citation.source == "job_description"
            )
            source_evidence = [
                citation
                for citation in requirement.citations
                if citation.source != "job_description"
            ]
            supported = requirement.evidence_state in {
                EvidenceState.EXACT,
                EvidenceState.TRANSFERABLE,
            }
            section = ResumePlacement.OMIT
            if supported:
                section = next(
                    (
                        candidate
                        for candidate in requirement.intended_placements
                        if candidate is not ResumePlacement.OMIT
                    ),
                    ResumePlacement.EXPERIENCE,
                )
            if requirement.evidence_state is EvidenceState.EXACT:
                instruction = "Place only the exact claim proven by the cited source evidence."
            elif requirement.evidence_state is EvidenceState.TRANSFERABLE:
                instruction = (
                    "If useful, describe the cited accomplishment without explaining transferability; "
                    "do not claim the exact JD label unless the source says it."
                )
            else:
                instruction = (
                    "Gap only: do not place this label or turn it into a resume claim."
                )
            placements.append(
                CoveragePlacement(
                    requirement_id=requirement.id,
                    label=requirement.text,
                    priority=requirement.priority,
                    category=requirement.category,
                    evidence_state=requirement.evidence_state,
                    treatment=(
                        PlacementTreatment(requirement.evidence_state.value)
                        if supported
                        else PlacementTreatment.GAP_ONLY
                    ),
                    section=section,
                    jd_citation=jd_citation,
                    source_evidence=source_evidence,
                    writing_instruction=instruction,
                )
            )
        plan = cls(placements=placements)
        planned_ids = {item.requirement_id for item in plan.placements}
        expected_ids = {item.id for item in contract.requirements}
        if planned_ids != expected_ids or len(plan.placements) != len(contract.requirements):
            raise ValueError("placement plan must map every requirement exactly once")
        return plan


class VerificationSeverity(StrEnum):
    ERROR = "error"
    WARNING = "warning"


class VerificationCode(StrEnum):
    MISSING_PLACEMENT = "missing_placement"
    DROPPED_PRIORITY_LABEL = "dropped_priority_label"
    UNBACKED_EXACT_TOOL = "unbacked_exact_tool"
    GAP_LABEL_CLAIMED = "gap_label_claimed"
    IMMUTABLE_IDENTITY_CHANGED = "immutable_identity_changed"
    TEMPLATE_STRUCTURE = "template_structure"
    EXPERIENCE_STRUCTURE = "experience_structure"
    EXPERIENCE_CHRONOLOGY = "experience_chronology"
    EMPLOYER_NOT_CONTIGUOUS = "employer_not_contiguous"


class ResumeVerificationFinding(BaseModel):
    code: VerificationCode
    severity: VerificationSeverity = VerificationSeverity.ERROR
    message: str = Field(min_length=1)
    requirement_id: str | None = None
    section: ResumePlacement | None = None
    expected: str | None = None
    observed: str | None = None
    revision_instruction: str = Field(min_length=1)


class ResumeVerificationResult(BaseModel):
    passed: bool
    findings: list[ResumeVerificationFinding] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_passed(self) -> Self:
        expected = not any(
            finding.severity is VerificationSeverity.ERROR for finding in self.findings
        )
        if self.passed != expected:
            raise ValueError("passed must be derived from error findings")
        return self

    @classmethod
    def from_findings(
        cls, findings: list[ResumeVerificationFinding]
    ) -> Self:
        return cls(
            passed=not any(
                finding.severity is VerificationSeverity.ERROR for finding in findings
            ),
            findings=findings,
        )


class ReviewVerdict(StrEnum):
    PASS = "pass"
    REVISE = "revise"


class ResumeResult(BaseModel):
    content: str = Field(description="Complete resume in Markdown.")
    change_summary: list[str] = Field(default_factory=list)


class ReviewResult(BaseModel):
    verdict: ReviewVerdict
    score: int = Field(ge=0, le=100)
    findings: list[str] = Field(default_factory=list)
    revision_instructions: list[str] = Field(default_factory=list)


class HumanDecision(BaseModel):
    action: Literal["approve", "revise", "stop"]
    resume_hash: str
    note: str = ""
    additional_revisions: int = Field(default=0, ge=0, le=5)


class CandidateClarification(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict)
    stop: bool = False


class WorkflowState(TypedDict):
    resume_text: str
    job_text: str
    revision_number: int
    revision_limit: int
    status: str
    candidate_evidence: NotRequired[list[str]]
    asked_questions: NotRequired[list[str]]
    match_report: NotRequired[dict[str, object]]
    requirement_contract: NotRequired[dict[str, object]]
    coverage_placement_plan: NotRequired[dict[str, object]]
    resume: NotRequired[dict[str, object]]
    resume_hash: NotRequired[str]
    review: NotRequired[dict[str, object]]
    review_history: NotRequired[list[dict[str, object]]]
    revision_feedback: NotRequired[list[str]]
    human_decision: NotRequired[dict[str, object]]
