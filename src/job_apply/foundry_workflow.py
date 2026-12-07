"""Foundry-hosted, side-effect-free career workflow over Responses protocol."""

from __future__ import annotations

import re
from typing import Annotated, Literal

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field
from typing_extensions import NotRequired, TypedDict

from job_apply.resume_verifier import verify_resume
from job_apply.foundry_model import build_foundry_chat_model
from job_apply.models import (
    CoveragePlacementPlan,
    CoverageSummary,
    ResumeVerificationResult,
    EvidenceState,
    JDAnalysis,
    JDRequirementLabel,
    RequirementCategory,
    RequirementLabel,
    RequirementPriority,
    RequirementTailoringContract,
    RoleIdentity,
    RoleTrack,
    SourceCitation,
    VerificationCode,
    exact_tool_mentioned,
)


class HostedMatch(BaseModel):
    target_role: str
    required_coverage: int = Field(ge=0, le=100)
    preferred_coverage: int = Field(ge=0, le=100)
    strengths: list[str]
    gaps: list[str]
    strategy: list[str]
    requirement_contract: RequirementTailoringContract | None = None


class MatcherResult(BaseModel):
    target_role: str
    required_coverage: int = Field(ge=0, le=100)
    preferred_coverage: int = Field(ge=0, le=100)
    strengths: list[str]
    gaps: list[str]
    strategy: list[str]


class EvidenceLinkResult(BaseModel):
    requirements: list[RequirementLabel]


class HostedReview(BaseModel):
    verdict: Literal["pass", "revise"]
    score: int = Field(ge=0, le=100)
    findings: list[str]
    revision_instructions: list[str]
    # Defaults preserve compatibility with previously serialized reviewer output.
    fixable_violations: list[str] = Field(default_factory=list)
    source_gaps: list[str] = Field(default_factory=list)


class ReviewRoutingStatus(BaseModel):
    decision: Literal["ready", "revise", "unresolvable_source_gap"]
    model_review_passed: bool
    deterministic_verifier_passed: bool
    fixable_violations: list[str] = Field(default_factory=list)
    source_gaps: list[str] = Field(default_factory=list)


class HostedRequirementAnalysis(BaseModel):
    id: str
    text: str
    priority: RequirementPriority
    category: RequirementCategory
    evidence_state: EvidenceState
    source_evidence: list[SourceCitation] = Field(default_factory=list)
    placements: list[str] = Field(default_factory=list)


class HostedMatchAnalysis(BaseModel):
    target_role: str
    role_identity: RoleIdentity
    coverage: CoverageSummary
    requirements: list[HostedRequirementAnalysis] = Field(default_factory=list)
    exact_tools: list[HostedRequirementAnalysis] = Field(default_factory=list)
    unsupported_gaps: list[HostedRequirementAnalysis] = Field(default_factory=list)


class HostedResult(BaseModel):
    status: Literal[
        "ready_for_local_review",
        "revision_limit_reached",
        "unresolvable_source_gap",
    ]
    match: HostedMatch
    resume_markdown: str
    verification: ResumeVerificationResult
    review: HostedReview
    revision_count: int
    routing: ReviewRoutingStatus | None = None
    match_analysis: HostedMatchAnalysis | None = None
    requires_local_approval: bool = True
    automatic_submission_permitted: bool = False


class HostedState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    source_resume: NotRequired[str]
    job_description: NotRequired[str]
    jd_analysis: NotRequired[dict[str, object]]
    requirement_contract: NotRequired[dict[str, object]]
    coverage_placement_plan: NotRequired[dict[str, object]]
    match: NotRequired[dict[str, object]]
    resume: NotRequired[str]
    verification: NotRequired[dict[str, object]]
    review: NotRequired[dict[str, object]]
    revision_count: NotRequired[int]


_JD_ANALYZER_PROMPT = """You are the JD-only Requirements Analyzer. You receive
only a job description and must not receive, request, infer, or discuss resume evidence.
Extract the complete role identity and every meaningful JD label: explicit and implied
mandatory qualifications, role identity, core responsibilities, every exact named tool
or framework, preferred qualifications, and supporting domain signals. Keep atomic
requirements separate. For an exact named tool or framework, set the label text to the
canonical tool name only (for example `Python`, `LangChain`, or `Azure DevOps`), not a
sentence such as `Demonstrate experience with Python`. Assign stable req-* IDs,
priority, category, intended resume placements, and an exact job-description citation
with a useful locator and verbatim quote. This stage classifies the job, not the
candidate."""

_EVIDENCE_LINKER_PROMPT = """You are the Resume Evidence Linker. Compare every
provided JD label against the complete source resume. Preserve each label's ID, text,
priority, category, job citation, and intended placements. Classify evidence as exact,
transferable, unsupported, or contradictory and cite verbatim source resume evidence
for exact, transferable, and contradictory classifications. Unsupported labels retain
only their JD citation. Exact means the source directly proves the same claim at the
required scope. Related experience is transferable at most. Collaboration with,
support of, or influence on managers does not prove direct people management. Exact
named tools and frameworks require explicit evidence of that exact name: LangGraph is
not LangChain, and neither is exact evidence for the other. Never manufacture evidence.
Return every input label exactly once."""

_MATCHER_PROMPT = """You are the Resume Matcher. Analyze the supplied source resume,
job description, and evidence-linked requirement contract. Coverage is calculated by
application code; do not calculate, estimate, or override any percentage. Cite only
strengths explicitly supported by the supplied resume, identify gaps, and propose an
interview-focused positioning strategy. Treat gaps as blockers to solve through truthful
transferable evidence and requirement-aligned wording, not as reasons to preserve
unrelated source content. Do not infer missing experience or treat related technologies
as exact equivalents."""

_WRITER_PROMPT = """You are the Resume Writer. Produce an ATS-safe Markdown
resume tailored to the target job using only facts explicitly present in the supplied
source resume. Start with the original as the baseline: keep strong accomplishments,
metrics and relevant skills; edit or reorder only to make the hiring evidence clearer.
The placement contract binds what you may claim, not where or how often to say it.
Show directly supported P0/P1 qualifications once where the evidence reads naturally.
Lower priorities and transferable evidence are optional. Keep gap analysis out of the
resume: no explanations of equivalence, missing tools, or why the candidate fits.
Keep skills concise and do not expand the resume just to echo keywords. A gap-only unsupported or
contradictory label is context for omission and must never appear as a candidate claim.

Treat candidate identity and history as immutable source data. Copy the candidate's
name and contact details, employer names, historical job titles, employment dates, and
education facts without alteration, substitution, inference, or JD-keyword rewriting.
Retain every source role as one contiguous block and preserve reverse chronology and the
required template. You may truthfully reword, combine, select, and reorder supported
accomplishments within a role to maximize JD alignment, but may not move evidence to a
different employer or role. Credentials, tools, and results remain evidence-bound.
An exact named tool may appear as candidate experience or skill only when the contract
marks that exact tool/framework placement as `exact` and supplies source evidence that
names it exactly. Similar, related, or transferable tools do not authorize the JD tool
name as a candidate claim.

Never add placeholders, planned certifications, technologies, responsibilities,
metrics, or claims that are absent from the source. Omit optional sections whose facts
are unavailable; do not add a project or section merely to repeat existing evidence.
Every role bullet should be a concise STAR-derived statement only when the source
contains enough context, action, and result evidence; otherwise retain a conservative
factual statement. Optimize the resume for the target job, not for preservation of the
source document. Select, reorder, combine, or omit bullets based on the target's
required and preferred qualifications, but keep each employer and role as one contiguous
block. Render Professional Experience exactly once and order its role blocks in reverse chronological order
by employment dates; never reorder employers by relevance or move a
role into another section. Within each role, order bullets by target relevance. For each
important requirement or blocker, search the source for direct or transferable evidence
and express the strongest truthful alignment using the job's terminology;
never convert transferable experience into a claim of exact experience. Keep named skills only when
they improve target fit
and remain defensible from the source. Prefer a focused, requirement-aligned resume
over retaining every distinct responsibility. Apply the matcher strategy and review
feedback only when doing so remains supported by source evidence.

Follow this exact Markdown structure so local DOCX/PDF renderers can reproduce the
provided ATS template:
# CANDIDATE NAME
Contact line using ` | ` separators
## PROFESSIONAL SUMMARY
One compact paragraph
## TECHNICAL SKILLS
- Category: comma-separated skills
## PROFESSIONAL EXPERIENCE
### EMPLOYER | START DATE - END DATE
*JOB TITLE | LOCATION*
- Achievement bullets
## PROJECTS (only when materially useful)
### PROJECT NAME
- Achievement bullets
## EDUCATION
### INSTITUTION | GRADUATION DATE
*Credential, field*
Use only these headings and markers. Do not emit tables, HTML, horizontal rules, nested
lists, blockquotes, code fences, or extra heading levels."""

_REVIEWER_PROMPT = """You are Tech God, an independent principal technical
reviewer. Review in hiring-decision order: (1) role identity and seniority, especially
manager identity, (2) mandatory qualifications, (3) core ownership and scope, (4) exact named tools/frameworks,
(5) preferred qualifications, (6) evidence integrity, and
(7) candidate identity and chronology. Stress-test technical accuracy, architecture,
production credibility, job alignment, and interview defensibility against the supplied
source and binding coverage placement contract.

Classify findings into two non-overlapping groups. `fixable_violations` are defects in
the generated resume that another evidence-bounded rewrite can correct. `source_gaps`
are requirements the source evidence cannot substantiate; they must remain visible and
must not produce a revision instruction that asks the writer to fabricate them. Direct
collaboration with managers is not management evidence. When the target role is a
manager role, missing direct-management evidence is a source gap and blocks readiness.
Unsupported P0 requirements are source gaps. If an unsupported P0 label appears in the
resume, that fabrication is also a fixable resume violation and must be removed.

Treat every unsupported addition—including placeholders, inferred skills, planned
credentials, tools, duties, or results—as a material finding. A resume is materially
weaker if it replaces relevant source accomplishments or metrics with generic JD wording,
adds length without new evidence, or explains skill gaps inside the resume. Compare the resume
to the original and request restoration of the specific stronger source evidence. Do not
request keyword repetition or a different section when the evidence is already clear.
A resume is invalid if it presents transferable evidence as exact, turns a gap-only label
into a candidate claim, or substitutes an exact named tool. An exact named tool is
permitted only by an exact placement with source evidence naming that tool.

Review target-job coverage before source preservation. Flag a material omission only
when omitted source evidence would strengthen a required or preferred qualification,
resolve an identified blocker, or substantiate a named skill kept in the resume. Do not
penalize removing irrelevant, duplicate, or lower-value content. Verify that name and
contact, employer names, historical titles, dates, and education match the source;
Professional Experience appears once; each source role is retained as one contiguous
block; and role blocks remain in reverse chronological order. Truthful rewording and
reordering within roles is allowed. Score 0-100. Pass only at 85+ with no material
unresolved finding. Return precise revision instructions only for fixable violations;
do not silently edit the resume."""


def _message_text(message: BaseMessage) -> str:
    if isinstance(message.content, str):
        return message.content
    text_blocks: list[str] = []
    for item in message.content:
        if isinstance(item, str):
            text_blocks.append(item)
        elif isinstance(item, dict) and isinstance(item.get("text"), str):
            text_blocks.append(item["text"])
    return "\n".join(text_blocks)


def _human_conversation_text(messages: list[BaseMessage]) -> str:
    return "\n".join(
        text
        for message in messages
        if isinstance(message, HumanMessage)
        if (text := _message_text(message).strip())
    )


def _split_request(request: str) -> tuple[str, str]:
    match = re.fullmatch(
        r"\s*RESUME:\s*\n(?P<resume>.*?)\n\s*JOB DESCRIPTION:\s*\n(?P<job>.*)\s*",
        request,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if not match:
        raise ValueError("request must contain RESUME and JOB DESCRIPTION sections")
    resume = match.group("resume").strip()
    job = match.group("job").strip()
    if not resume or not job:
        raise ValueError("resume and job description must not be empty")
    return resume, job


_REQUIRED_CATEGORIES = {
    RequirementCategory.MANDATORY,
    RequirementCategory.ROLE_IDENTITY,
    RequirementCategory.CORE_RESPONSIBILITY,
    RequirementCategory.EXACT_TOOL_FRAMEWORK,
}
_PREFERRED_CATEGORIES = {
    RequirementCategory.PREFERRED,
    RequirementCategory.SUPPORTING,
}


def _coverage_for(requirements: list[RequirementLabel]) -> int:
    return CoverageSummary.from_requirements(requirements).overall.coverage


def _hosted_coverage(contract: RequirementTailoringContract) -> tuple[int, int]:
    required = [
        item
        for item in contract.requirements
        if item.priority in {RequirementPriority.P0, RequirementPriority.P1}
        or item.category in _REQUIRED_CATEGORIES
    ]
    preferred = [
        item
        for item in contract.requirements
        if item not in required and item.category in _PREFERRED_CATEGORIES
    ]
    return _coverage_for(required), _coverage_for(preferred)


def _hosted_match_analysis(
    contract: RequirementTailoringContract,
    plan: CoveragePlacementPlan,
) -> HostedMatchAnalysis:
    placements_by_id: dict[str, list[str]] = {}
    for placement in plan.placements:
        placements_by_id.setdefault(placement.requirement_id, []).append(
            placement.section.value
        )
    requirements = [
        HostedRequirementAnalysis(
            id=requirement.id,
            text=requirement.text,
            priority=requirement.priority,
            category=requirement.category,
            evidence_state=requirement.evidence_state,
            source_evidence=[
                citation
                for citation in requirement.citations
                if citation.source != "job_description"
            ],
            placements=placements_by_id.get(requirement.id, []),
        )
        for requirement in contract.requirements
    ]
    return HostedMatchAnalysis(
        target_role=contract.target_role,
        role_identity=contract.role_identity,
        coverage=contract.coverage,
        requirements=requirements,
        exact_tools=[
            item
            for item in requirements
            if item.category is RequirementCategory.EXACT_TOOL_FRAMEWORK
        ],
        unsupported_gaps=[
            item
            for item in requirements
            if item.evidence_state in {
                EvidenceState.UNSUPPORTED,
                EvidenceState.CONTRADICTORY,
            }
        ],
    )


def _hierarchical_source_gaps(
    contract: RequirementTailoringContract,
) -> list[str]:
    """Return readiness-blocking source gaps in hiring-decision order."""

    category_rank = {
        RequirementCategory.ROLE_IDENTITY: 0,
        RequirementCategory.MANDATORY: 1,
        RequirementCategory.CORE_RESPONSIBILITY: 2,
        RequirementCategory.EXACT_TOOL_FRAMEWORK: 3,
        RequirementCategory.PREFERRED: 4,
        RequirementCategory.SUPPORTING: 5,
    }
    gaps: list[tuple[int, int, str]] = []
    for index, requirement in enumerate(contract.requirements):
        unsupported = requirement.evidence_state in {
            EvidenceState.UNSUPPORTED,
            EvidenceState.CONTRADICTORY,
        }
        manager_identity_gap = (
            contract.role_identity.track is RoleTrack.MANAGER
            and requirement.category is RequirementCategory.ROLE_IDENTITY
            and requirement.evidence_state is not EvidenceState.EXACT
        )
        if not unsupported and not manager_identity_gap:
            continue
        if requirement.priority is not RequirementPriority.P0 and not manager_identity_gap:
            continue
        reason = "manager identity lacks direct-management evidence" if manager_identity_gap else "unsupported P0"
        gaps.append(
            (
                category_rank[requirement.category],
                index,
                f"{requirement.id}: {requirement.text} ({reason})",
            )
        )
    return [message for _, _, message in sorted(gaps)]


def _review_routing_status(
    contract: RequirementTailoringContract,
    review: HostedReview,
    verification: ResumeVerificationResult,
) -> ReviewRoutingStatus:
    source_gaps = list(dict.fromkeys([
        *_hierarchical_source_gaps(contract),
        *review.source_gaps,
    ]))
    gap_only_codes = {VerificationCode.GAP_LABEL_CLAIMED, VerificationCode.UNBACKED_EXACT_TOOL}
    verifier_fixable = [
        finding.message
        for finding in verification.findings
        if not source_gaps or finding.code in gap_only_codes
    ]
    fixable = list(dict.fromkeys([
        *verifier_fixable,
        *review.fixable_violations,
        *(review.findings if review.verdict == "revise" and not source_gaps else []),
    ]))
    model_passed = review.verdict == "pass" and review.score >= 85
    if fixable or not verification.passed or (not model_passed and not source_gaps):
        decision = "revise"
    elif source_gaps:
        decision = "unresolvable_source_gap"
    else:
        decision = "ready"
    return ReviewRoutingStatus(
        decision=decision,
        model_review_passed=model_passed,
        deterministic_verifier_passed=verification.passed,
        fixable_violations=fixable,
        source_gaps=source_gaps,
    )


_TOOL_CONTEXT_WORDS = {
    "a", "an", "and", "ability", "demonstrate", "developing", "development",
    "experience", "expertise", "familiarity", "framework", "in", "knowledge",
    "of", "or", "preferred", "production", "proficiency", "required", "skills",
    "strong", "the", "to", "tool", "using", "with", "working",
}


def _tool_name_tokens(value: str) -> list[str]:
    return [
        token
        for match in re.finditer(r"\.?\w[\w.+#/-]*", value)
        if (token := match.group().rstrip(".,;:"))
        and token.casefold() not in _TOOL_CONTEXT_WORDS
    ]


def _canonical_exact_tool_label(analyzed: JDRequirementLabel) -> str:
    """Extract one shared, explicit tool name from the JD label and its citation."""

    label, jd_quote = analyzed.text, analyzed.citation.quote
    label_tokens = _tool_name_tokens(label)
    quote_tokens = _tool_name_tokens(jd_quote)
    for size in range(min(len(label_tokens), len(quote_tokens)), 0, -1):
        candidates = {
            candidate
            for start in range(len(quote_tokens) - size + 1)
            if (
                candidate := " ".join(quote_tokens[start : start + size])
            )
            if any(
                [token.casefold() for token in label_tokens[offset : offset + size]]
                == [token.casefold() for token in quote_tokens[start : start + size]]
                for offset in range(len(label_tokens) - size + 1)
            )
            and exact_tool_mentioned(candidate, label)
            and exact_tool_mentioned(candidate, jd_quote)
        }
        if len(candidates) == 1:
            return candidates.pop()
        if candidates:
            raise ValueError("exact tool label must identify one canonical name")
    raise ValueError("exact tool label has no canonical name in its JD citation")


def _excerpt_in_source(quote: str, source: str) -> bool:
    """Allow formatting whitespace/case changes, but not invented evidence text."""

    excerpt = " ".join(quote.split()).casefold()
    return bool(excerpt) and exact_tool_mentioned(
        excerpt, " ".join(source.split()).casefold()
    )


def _requirement_contract(
    analysis: JDAnalysis, link_result: EvidenceLinkResult, source_resume: str
) -> RequirementTailoringContract:
    analyzer_ids = [item.id for item in analysis.requirements]
    if len(analyzer_ids) != len(set(analyzer_ids)):
        raise ValueError("JD analyzer must return unique requirement IDs")
    expected = set(analyzer_ids)
    actual = {item.id for item in link_result.requirements}
    if len(actual) != len(link_result.requirements) or actual != expected:
        raise ValueError("evidence linker must return every JD label exactly once")
    analyzed_by_id = {item.id: item for item in analysis.requirements}
    requirements: list[RequirementLabel] = []
    for linked in link_result.requirements:
        analyzed = analyzed_by_id[linked.id]
        if (
            linked.text != analyzed.text
            or linked.priority != analyzed.priority
            or linked.category != analyzed.category
            or linked.intended_placements != analyzed.intended_placements
            or analyzed.citation not in linked.citations
        ):
            raise ValueError("evidence linker changed a JD label")
        for citation in linked.citations:
            if citation.source == "resume" and not _excerpt_in_source(
                citation.quote, source_resume
            ):
                raise ValueError("resume citation is not present in source resume")
            if citation.source == "candidate_clarification":
                raise ValueError("candidate clarification is not supplied by this workflow")
        normalized = (
            linked.model_copy(update={"text": _canonical_exact_tool_label(analyzed)})
            if linked.category is RequirementCategory.EXACT_TOOL_FRAMEWORK
            else linked
        )
        if (
            normalized.category is RequirementCategory.EXACT_TOOL_FRAMEWORK
            and normalized.evidence_state is EvidenceState.EXACT
            and not any(
                exact_tool_mentioned(normalized.text, citation.quote)
                for citation in normalized.citations
                if citation.source == "resume"
            )
        ):
            raise ValueError("exact named tools require exact source evidence")
        requirements.append(normalized)
    return RequirementTailoringContract(
        target_role=analysis.target_role,
        role_identity=analysis.role_identity,
        requirements=requirements,
        coverage=CoverageSummary.from_requirements(requirements),
    )


def build_hosted_graph(model: ChatOpenAI):
    jd_analyzer_model = model.with_structured_output(
        JDAnalysis, method="json_schema", strict=True
    )
    evidence_linker_model = model.with_structured_output(
        EvidenceLinkResult, method="json_schema", strict=True
    )
    matcher_model = model.with_structured_output(MatcherResult, method="json_schema", strict=True)
    reviewer_model = model.with_structured_output(HostedReview, method="json_schema", strict=True)

    async def analyze_jd(state: HostedState) -> dict[str, object]:
        request = _human_conversation_text(state["messages"])
        resume, job = _split_request(request)
        result = await jd_analyzer_model.ainvoke(
            [
                SystemMessage(content=_JD_ANALYZER_PROMPT),
                HumanMessage(content=f"JOB DESCRIPTION:\n{job}"),
            ]
        )
        analysis = JDAnalysis.model_validate(result)
        return {
            "source_resume": resume,
            "job_description": job,
            "jd_analysis": analysis.model_dump(mode="json"),
        }

    async def link_evidence(state: HostedState) -> dict[str, object]:
        analysis = JDAnalysis.model_validate(state["jd_analysis"])
        prompt = (
            f"JD ANALYSIS:\n{analysis.model_dump_json()}\n\n"
            f"SOURCE RESUME:\n{state['source_resume']}"
        )
        result = await evidence_linker_model.ainvoke(
            [SystemMessage(content=_EVIDENCE_LINKER_PROMPT), HumanMessage(content=prompt)]
        )
        contract = _requirement_contract(
            analysis, EvidenceLinkResult.model_validate(result), state["source_resume"]
        )
        return {"requirement_contract": contract.model_dump(mode="json")}

    async def plan_coverage(state: HostedState) -> dict[str, object]:
        contract = RequirementTailoringContract.model_validate(
            state["requirement_contract"]
        )
        plan = CoveragePlacementPlan.from_contract(contract)
        return {"coverage_placement_plan": plan.model_dump(mode="json")}

    async def matcher(state: HostedState) -> dict[str, object]:
        contract = RequirementTailoringContract.model_validate(
            state["requirement_contract"]
        )
        prompt = (
            f"SOURCE RESUME:\n{state['source_resume']}\n\n"
            f"JOB DESCRIPTION:\n{state['job_description']}\n\n"
            f"REQUIREMENT CONTRACT:\n{contract.model_dump_json()}"
        )
        result = await matcher_model.ainvoke(
            [SystemMessage(content=_MATCHER_PROMPT), HumanMessage(content=prompt)]
        )
        model_match = MatcherResult.model_validate(result)
        required_coverage, preferred_coverage = _hosted_coverage(contract)
        match = HostedMatch(
            **model_match.model_dump(exclude={"required_coverage", "preferred_coverage"}),
            required_coverage=required_coverage,
            preferred_coverage=preferred_coverage,
            requirement_contract=contract,
        )
        return {"match": match.model_dump(mode="json"), "revision_count": 0}

    async def writer(state: HostedState) -> dict[str, object]:
        match = HostedMatch.model_validate(state["match"])
        plan = CoveragePlacementPlan.model_validate(state["coverage_placement_plan"])
        review = HostedReview.model_validate(state["review"]) if state.get("review") else None
        verification = (
            ResumeVerificationResult.model_validate(state["verification"])
            if state.get("verification")
            else None
        )
        prompt = (
            f"SOURCE RESUME (identity/history fields are immutable):\n"
            f"{state['source_resume']}\n\n"
            f"JOB DESCRIPTION (context only; never evidence of candidate experience):\n"
            f"{state['job_description']}\n\n"
            f"MATCH STRATEGY:\n{match.model_dump_json()}\n\n"
            f"BINDING COVERAGE PLACEMENT CONTRACT (claim boundaries; sections are suggestions):\n"
            f"{plan.model_dump_json()}\n\n"
            f"PREVIOUS RESUME:\n{state.get('resume', '(none)')}\n\n"
            f"DETERMINISTIC VERIFIER FAILURES (must be fixed):\n"
            f"{verification.model_dump_json() if verification else '(none)'}\n\n"
            f"REVIEW FEEDBACK:\n{review.model_dump_json() if review else '(none)'}"
        )
        result = await model.ainvoke(
            [SystemMessage(content=_WRITER_PROMPT), HumanMessage(content=prompt)]
        )
        return {
            "resume": _message_text(result),
            "revision_count": state.get("revision_count", 0) + (1 if "resume" in state else 0),
        }

    async def verifier(state: HostedState) -> dict[str, object]:
        plan = CoveragePlacementPlan.model_validate(state["coverage_placement_plan"])
        verification = verify_resume(state["resume"], state["source_resume"], plan)
        return {"verification": verification.model_dump(mode="json")}

    async def reviewer(state: HostedState) -> dict[str, object]:
        plan = CoveragePlacementPlan.model_validate(state["coverage_placement_plan"])
        verification = ResumeVerificationResult.model_validate(state["verification"])
        prompt = (
            f"SOURCE RESUME:\n{state['source_resume']}\n\n"
            f"JOB DESCRIPTION:\n{state['job_description']}\n\n"
            f"BINDING COVERAGE PLACEMENT CONTRACT:\n{plan.model_dump_json()}\n\n"
            f"DETERMINISTIC VERIFICATION:\n{verification.model_dump_json()}\n\n"
            f"RESUME:\n{state['resume']}"
        )
        result = await reviewer_model.ainvoke(
            [SystemMessage(content=_REVIEWER_PROMPT), HumanMessage(content=prompt)]
        )
        review = HostedReview.model_validate(result)
        if not verification.passed:
            verifier_findings = [finding.message for finding in verification.findings]
            verifier_instructions = [
                finding.revision_instruction for finding in verification.findings
            ]
            review.verdict = "revise"
            review.score = min(review.score, 84)
            review.findings = list(dict.fromkeys([*verifier_findings, *review.findings]))
            review.fixable_violations = list(
                dict.fromkeys([*verifier_findings, *review.fixable_violations])
            )
            review.revision_instructions = list(
                dict.fromkeys([*verifier_instructions, *review.revision_instructions])
            )
        return {"review": review.model_dump(mode="json")}

    def routing_for(state: HostedState) -> ReviewRoutingStatus:
        match = HostedMatch.model_validate(state["match"])
        if match.requirement_contract is None:
            raise ValueError("match must retain the requirement contract")
        return _review_routing_status(
            match.requirement_contract,
            HostedReview.model_validate(state["review"]),
            ResumeVerificationResult.model_validate(state["verification"]),
        )

    def route_after_review(state: HostedState) -> Literal["writer", "finalize"]:
        routing = routing_for(state)
        if routing.decision == "revise" and state.get("revision_count", 0) < 2:
            return "writer"
        return "finalize"

    async def finalize(state: HostedState) -> dict[str, object]:
        match = HostedMatch.model_validate(state["match"])
        review = HostedReview.model_validate(state["review"])
        verification = ResumeVerificationResult.model_validate(state["verification"])
        plan = CoveragePlacementPlan.model_validate(state["coverage_placement_plan"])
        routing = routing_for(state)
        status = {
            "ready": "ready_for_local_review",
            "revise": "revision_limit_reached",
            "unresolvable_source_gap": "unresolvable_source_gap",
        }[routing.decision]
        result = HostedResult(
            status=status,
            match=match,
            resume_markdown=state["resume"],
            verification=verification,
            review=review,
            routing=routing,
            match_analysis=(
                _hosted_match_analysis(match.requirement_contract, plan)
                if match.requirement_contract is not None
                else None
            ),
            revision_count=state.get("revision_count", 0),
        )
        return {"messages": [AIMessage(content=result.model_dump_json(indent=2))]}

    builder = StateGraph(HostedState)
    builder.add_node("analyze_jd", analyze_jd)
    builder.add_node("link_evidence", link_evidence)
    builder.add_node("plan_coverage", plan_coverage)
    builder.add_node("matcher", matcher)
    builder.add_node("writer", writer)
    builder.add_node("verifier", verifier)
    builder.add_node("reviewer", reviewer)
    builder.add_node("finalize", finalize)
    builder.add_edge(START, "analyze_jd")
    builder.add_edge("analyze_jd", "link_evidence")
    builder.add_edge("link_evidence", "plan_coverage")
    builder.add_edge("plan_coverage", "matcher")
    builder.add_edge("matcher", "writer")
    builder.add_edge("writer", "verifier")
    builder.add_edge("verifier", "reviewer")
    builder.add_conditional_edges("reviewer", route_after_review)
    builder.add_edge("finalize", END)
    return builder.compile()


def create_graph():
    """Factory loaded by the Foundry LangGraph Responses host."""

    from job_apply.jd_resume import build_jd_resume_graph

    return build_jd_resume_graph(build_foundry_chat_model())
