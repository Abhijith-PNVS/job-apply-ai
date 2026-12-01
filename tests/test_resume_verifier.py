from job_apply.resume_verifier import verify_resume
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

    result = verify_resume(SOURCE, SOURCE, plan)

    assert result.passed
    assert result.findings == []


def test_strong_source_does_not_need_repeated_keywords_or_transfer_explanations() -> None:
    plan = CoveragePlacementPlan(placements=[
        placement("req-team", "Technical team leadership", section="summary", quote="Led five engineers"),
        placement("req-python", "Python", category="exact_tool_framework", section="projects"),
        placement("req-secondary", "API implementation details", priority="P3", quote="Built Python APIs"),
        placement("req-adjacent", "LangChain", category="exact_tool_framework", section="projects",
                  evidence_state="transferable", treatment="transferable", quote="LangGraph services"),
    ])
    assert verify_resume(SOURCE, SOURCE, plan).passed


def test_verifier_reports_missing_management_and_dropped_p0() -> None:
    plan = CoveragePlacementPlan(placements=[
        placement("req-management", "Led five engineers", quote="Led five engineers")
    ])
    resume = SOURCE.replace("Led five engineers and ", "")

    result = verify_resume(resume, SOURCE, plan)

    assert "dropped_priority_label" in codes(result)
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
    resume = SOURCE.replace("Python, LangGraph", "Python, LangGraph, LangChain, Kubernetes")

    result = verify_resume(resume, SOURCE, plan)

    assert "unbacked_exact_tool" in codes(result)
    assert "gap_label_claimed" in codes(result)


def test_tool_keyword_inside_another_name_is_not_coverage() -> None:
    plan = CoveragePlacementPlan(placements=[placement(
        "req-java", "Java", category="exact_tool_framework", section="technical_skills",
    )])
    source = SOURCE.replace("Python, LangGraph", "Python, Java, JavaScript, LangGraph")
    resume = source.replace("Java, JavaScript", "JavaScript")
    assert "dropped_priority_label" in codes(verify_resume(resume, source, plan))


def test_verifier_detects_altered_employer_date_and_chronology() -> None:
    resume = SOURCE.replace("New Corp | 2022 - Present", "Renamed Corp | 2018 - 2020")

    result = verify_resume(resume, SOURCE, CoveragePlacementPlan())

    assert "immutable_identity_changed" in codes(result)
    assert "experience_chronology" in codes(result)


def test_verifier_detects_malformed_experience_and_template() -> None:
    resume = SOURCE.replace("## PROFESSIONAL EXPERIENCE", "## WORK HISTORY").replace(
        "### New Corp | 2022 - Present", "#### New Corp — Present"
    )

    result = verify_resume(resume, SOURCE, CoveragePlacementPlan())

    assert "template_structure" in codes(result)
    assert "experience_structure" in codes(result)
