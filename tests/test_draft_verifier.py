from job_apply.draft_verifier import verify_draft
from job_apply.models import CoveragePlacement, CoveragePlacementPlan, SourceCitation


SOURCE = """# Ada Candidate
Seattle, WA | ada@example.com
## PROFESSIONAL SUMMARY
Engineering leader.
## TECHNICAL SKILLS
- Languages: Python, LangGraph
## PROFESSIONAL EXPERIENCE
### New Corp | 2022 - Present
*Engineering Lead | Seattle, WA*
- Led five engineers and built LangGraph services.
### Old Corp | 2019 - 2022
*Software Engineer | Portland, OR*
- Built Python APIs.
## EDUCATION
### Example University | 2019
*B.S., Computer Science*
"""


def placement(
    requirement_id: str,
    label: str,
    *,
    priority: str = "P0",
    category: str = "core_responsibility",
    evidence_state: str = "exact",
    treatment: str = "exact",
    section: str = "professional_experience",
    quote: str | None = None,
) -> CoveragePlacement:
    section = "experience" if section == "professional_experience" else section
    return CoveragePlacement(
        requirement_id=requirement_id,
        label=label,
        priority=priority,
        category=category,
        evidence_state=evidence_state,
        treatment=treatment,
        section=section,
        jd_citation=SourceCitation(
            source="job_description", locator="JD", quote=label
        ),
        source_evidence=(
            [SourceCitation(source="resume", locator="Resume", quote=quote or label)]
            if treatment != "gap_only"
            else []
        ),
        writing_instruction="Use cited evidence." if treatment != "gap_only" else "Omit.",
    )


def codes(result):
    return {finding.code.value for finding in result.findings}


def test_verifier_accepts_supported_placements_and_preserved_structure() -> None:
    plan = CoveragePlacementPlan(placements=[
        placement("req-management", "Led five engineers", quote="Led five engineers"),
        placement(
            "req-python", "Python", category="exact_tool_framework",
            section="technical_skills", quote="Python",
        ),
    ])

    result = verify_draft(SOURCE, SOURCE, plan)

    assert result.passed
    assert result.findings == []


def test_verifier_reports_missing_management_and_dropped_p0() -> None:
    plan = CoveragePlacementPlan(placements=[
        placement("req-management", "Led five engineers", quote="Led five engineers")
    ])
    draft = SOURCE.replace("Led five engineers and ", "")

    result = verify_draft(draft, SOURCE, plan)

    assert {"missing_placement", "dropped_priority_label"} <= codes(result)
    assert any(finding.requirement_id == "req-management" for finding in result.findings)


def test_verifier_rejects_tool_substitution_and_gap_claim() -> None:
    plan = CoveragePlacementPlan(placements=[
        placement(
            "req-langchain", "LangChain", priority="P1",
            category="exact_tool_framework", evidence_state="transferable",
            treatment="transferable", section="technical_skills", quote="LangGraph",
        ),
        placement(
            "req-kubernetes", "Kubernetes", priority="P1",
            category="exact_tool_framework", evidence_state="unsupported",
            treatment="gap_only", section="omit",
        ),
    ])
    draft = SOURCE.replace("Python, LangGraph", "Python, LangGraph, LangChain, Kubernetes")

    result = verify_draft(draft, SOURCE, plan)

    assert "unbacked_exact_tool" in codes(result)
    assert "gap_label_claimed" in codes(result)


def test_verifier_detects_altered_employer_date_and_chronology() -> None:
    draft = SOURCE.replace("New Corp | 2022 - Present", "Renamed Corp | 2018 - 2020")

    result = verify_draft(draft, SOURCE, CoveragePlacementPlan())

    assert "immutable_identity_changed" in codes(result)
    assert "experience_chronology" in codes(result)


def test_verifier_detects_malformed_experience_and_template() -> None:
    draft = SOURCE.replace("## PROFESSIONAL EXPERIENCE", "## WORK HISTORY").replace(
        "### New Corp | 2022 - Present", "#### New Corp — Present"
    )

    result = verify_draft(draft, SOURCE, CoveragePlacementPlan())

    assert "template_structure" in codes(result)
    assert "experience_structure" in codes(result)
