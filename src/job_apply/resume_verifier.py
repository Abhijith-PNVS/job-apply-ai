"""Deterministic verification for generated ATS Markdown resumes."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from job_apply.models import (
    CoveragePlacement,
    CoveragePlacementPlan,
    ResumeVerificationFinding,
    ResumeVerificationResult,
    PlacementTreatment,
    RequirementCategory,
    RequirementPriority,
    VerificationCode,
    exact_tool_mentioned,
)

_TEMPLATE_HEADINGS = (
    "PROFESSIONAL SUMMARY",
    "TECHNICAL SKILLS",
    "PROFESSIONAL EXPERIENCE",
    "PROJECTS",
    "EDUCATION",
)
_REQUIRED_HEADINGS = (
    "PROFESSIONAL SUMMARY",
    "TECHNICAL SKILLS",
    "PROFESSIONAL EXPERIENCE",
    "EDUCATION",
)
_STOPWORDS = {
    "a", "an", "and", "as", "at", "be", "by", "for", "from", "in", "of",
    "on", "or", "the", "to", "using", "with", "experience", "knowledge",
}
_DATE_RE = re.compile(
    r"^(?:present|current|(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|"
    r"jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|"
    r"dec(?:ember)?)\s+\d{4}|\d{4})$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class MarkdownSection:
    heading: str
    content: str
    start: int
    end: int


@dataclass(frozen=True)
class ExperienceBlock:
    employer: str
    dates: str
    title: str
    content: str
    start: int


def normalize_text(text: str) -> str:
    text = re.sub(r"\[([^]]+)]\([^)]+\)", r"\1", text)
    text = re.sub(r"[`*_~]", "", text)
    text = text.casefold().replace("–", "-").replace("—", "-")
    return " ".join(re.findall(r"[a-z0-9+#.]+", text))


def _tokens(text: str) -> set[str]:
    return {
        token for token in normalize_text(text).split()
        if token not in _STOPWORDS and len(token) > 1
    }


def _label_present(label: str, content: str) -> bool:
    label_norm = normalize_text(label)
    content_norm = normalize_text(content)
    if label_norm and label_norm in content_norm:
        return True
    label_tokens = _tokens(label)
    if not label_tokens:
        return False
    content_tokens = _tokens(content)
    threshold = 1.0 if len(label_tokens) <= 2 else 0.75
    return len(label_tokens & content_tokens) / len(label_tokens) >= threshold


def _placement_named(placement: CoveragePlacement, content: str) -> bool:
    if placement.category is RequirementCategory.EXACT_TOOL_FRAMEWORK:
        return exact_tool_mentioned(placement.label, content)
    return _label_present(placement.label, content)


def _evidence_present(placement: CoveragePlacement, content: str) -> bool:
    return any(
        _label_present(citation.quote, content)
        for citation in placement.source_evidence
    )


def _parse_sections(markdown: str) -> tuple[list[str], dict[str, MarkdownSection]]:
    matches = list(re.finditer(r"(?m)^##\s+(.+?)\s*$", markdown))
    headings = [match.group(1).strip().upper() for match in matches]
    sections: dict[str, MarkdownSection] = {}
    for index, match in enumerate(matches):
        heading = headings[index]
        end = matches[index + 1].start() if index + 1 < len(matches) else len(markdown)
        sections[heading] = MarkdownSection(
            heading=heading,
            content=markdown[match.end():end].strip(),
            start=match.start(),
            end=end,
        )
    return headings, sections


def _parse_experience(section: MarkdownSection | None) -> list[ExperienceBlock]:
    if section is None:
        return []
    matches = list(re.finditer(r"(?m)^###\s+(.+?)\s*\|\s*(.+?)\s*$", section.content))
    blocks: list[ExperienceBlock] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(section.content)
        content = section.content[match.end():end].strip()
        title_match = re.search(r"(?m)^\*([^*\n]+)\*\s*$", content)
        blocks.append(
            ExperienceBlock(
                employer=match.group(1).strip(),
                dates=match.group(2).strip(),
                title=title_match.group(1).strip() if title_match else "",
                content=content,
                start=match.start(),
            )
        )
    return blocks


def _source_experience(source: str) -> list[ExperienceBlock]:
    sections = _parse_sections(source)[1]
    for heading in ("PROFESSIONAL EXPERIENCE", "EXPERIENCE", "WORK EXPERIENCE", "EMPLOYMENT HISTORY"):
        if heading in sections:
            return _parse_experience(sections[heading])
    return []


def _role_record(block: ExperienceBlock) -> tuple[str, str, str]:
    return (
        normalize_text(block.employer),
        normalize_text(block.title),
        normalize_text(block.dates),
    )


def _contact_key(value: str) -> str:
    # Unlike normalize_text, this retains punctuation in email addresses and URLs.
    return " ".join(value.casefold().split())


def _split_period(period: str) -> tuple[str, str] | None:
    parts = re.split(r"\s+(?:-|–|—|to)\s+", period.strip(), maxsplit=1, flags=re.I)
    if len(parts) != 2 or not all(_DATE_RE.fullmatch(part.strip()) for part in parts):
        return None
    return parts[0].strip(), parts[1].strip()


def _date_key(value: str) -> tuple[int, int]:
    if value.casefold() in {"present", "current"}:
        return (9999, 12)
    year_match = re.search(r"\d{4}", value)
    year = int(year_match.group()) if year_match else 0
    month_names = [
        "jan", "feb", "mar", "apr", "may", "jun",
        "jul", "aug", "sep", "oct", "nov", "dec",
    ]
    month = next(
        (index + 1 for index, name in enumerate(month_names) if value.casefold().startswith(name)),
        12,
    )
    return year, month


def _identity_values(source: str) -> dict[str, list[str]]:
    source_sections = _parse_sections(source)[1]
    source_experience = _source_experience(source)
    values: dict[str, list[str]] = {
        "name": [],
        "contact": [],
        "employers": [block.employer for block in source_experience],
        "historical_titles": [block.title for block in source_experience if block.title],
        "employment_dates": [block.dates for block in source_experience],
        "education": [],
    }
    name_match = re.search(r"(?m)^#\s+(.+?)\s*$", source)
    if name_match:
        values["name"] = [name_match.group(1).strip()]
        remainder = source[name_match.end():].split("##", 1)[0]
        contact_match = re.search(r"(?m)^([^#\n][^\n]*\|[^\n]*)$", remainder)
        if contact_match:
            values["contact"] = [part.strip() for part in contact_match.group(1).split("|")]
    education = source_sections.get("EDUCATION")
    if education:
        values["education"] = [
            line.strip("#* -") for line in education.content.splitlines() if line.strip()
        ]
    return values


def _finding(
    code: VerificationCode,
    message: str,
    instruction: str,
    *,
    placement: CoveragePlacement | None = None,
    expected: str | None = None,
    observed: str | None = None,
) -> ResumeVerificationFinding:
    return ResumeVerificationFinding(
        code=code,
        message=message,
        requirement_id=placement.requirement_id if placement else None,
        section=placement.section if placement else None,
        expected=expected,
        observed=observed,
        revision_instruction=instruction,
    )


def verify_resume(
    markdown: str,
    source_resume: str,
    plan: CoveragePlacementPlan,
) -> ResumeVerificationResult:
    findings: list[ResumeVerificationFinding] = []
    headings, sections = _parse_sections(markdown)

    duplicates = {heading for heading in headings if headings.count(heading) > 1}
    unknown = [heading for heading in headings if heading not in _TEMPLATE_HEADINGS]
    ordered = [heading for heading in headings if heading in _TEMPLATE_HEADINGS]
    expected_order = sorted(ordered, key=_TEMPLATE_HEADINGS.index)
    missing_required = [heading for heading in _REQUIRED_HEADINGS if heading not in headings]
    if duplicates or unknown or ordered != expected_order or missing_required:
        findings.append(_finding(
            VerificationCode.TEMPLATE_STRUCTURE,
            "Markdown headings do not match the ATS template.",
            "Use each required template heading exactly once and in the prescribed order; "
            "include PROJECTS only in its prescribed position.",
            expected=", ".join(_REQUIRED_HEADINGS),
            observed=", ".join(headings),
        ))

    if re.search(r"(?m)^\s*(?:####|>|```|\|.+\|)", markdown):
        findings.append(_finding(
            VerificationCode.TEMPLATE_STRUCTURE,
            "Resume contains unsupported Markdown structure.",
            "Remove tables, code fences, blockquotes, and extra heading levels.",
        ))

    for placement in plan.placements:
        if placement.treatment is PlacementTreatment.GAP_ONLY:
            if _placement_named(placement, markdown):
                findings.append(_finding(
                    VerificationCode.GAP_LABEL_CLAIMED,
                    f"Gap-only label '{placement.label}' appears as a resume claim.",
                    f"Remove the unsupported or contradictory claim '{placement.label}'.",
                    placement=placement,
                    observed=placement.label,
                ))
            continue
        if placement.treatment is not PlacementTreatment.EXACT or placement.priority not in {
            RequirementPriority.P0, RequirementPriority.P1,
        }:
            continue
        present = any(
            _placement_named(placement, line) or (
                placement.category is not RequirementCategory.EXACT_TOOL_FRAMEWORK
                and _evidence_present(placement, line)
            )
            for section in sections.values() for line in section.content.splitlines()
        )
        if not present:
            findings.append(_finding(
                VerificationCode.DROPPED_PRIORITY_LABEL,
                f"Direct evidence for {placement.priority} requirement '{placement.label}' is missing.",
                "Restore the relevant source achievement once in the most natural section.",
                placement=placement,
            ))

    exact_tools = [
        placement for placement in plan.placements
        if placement.category is RequirementCategory.EXACT_TOOL_FRAMEWORK
        and placement.treatment is PlacementTreatment.EXACT
    ]
    all_named_tools = [
        placement for placement in plan.placements
        if placement.category is RequirementCategory.EXACT_TOOL_FRAMEWORK
    ]
    for placement in all_named_tools:
        if not _placement_named(placement, markdown):
            continue
        backed = next(
            (
                exact for exact in exact_tools
                if normalize_text(exact.label) == normalize_text(placement.label)
            ),
            None,
        )
        if backed is None:
            findings.append(_finding(
                VerificationCode.UNBACKED_EXACT_TOOL,
                f"Named tool '{placement.label}' appears without an exact backed placement.",
                f"Remove '{placement.label}' or use only the cited source tool without substitution.",
                placement=placement,
                observed=placement.label,
            ))

    source_values = _identity_values(source_resume)
    generated_values = _identity_values(markdown)
    resume_norm = normalize_text(markdown)
    for field in plan.immutable_source_fields:
        for value in source_values.get(field, []):
            if field == "contact":
                present = _contact_key(value) in {
                    _contact_key(item) for item in generated_values["contact"]
                }
            else:
                present = bool(normalize_text(value) and normalize_text(value) in resume_norm)
            if not present:
                findings.append(_finding(
                    VerificationCode.IMMUTABLE_IDENTITY_CHANGED,
                    f"Immutable {field} value '{value}' is missing or altered.",
                    f"Restore the exact source {field} value '{value}'.",
                    expected=value,
                ))

    experience = sections.get("PROFESSIONAL EXPERIENCE")
    blocks = _parse_experience(experience)
    source_blocks = _source_experience(source_resume)
    malformed = not blocks or any(not block.title or _split_period(block.dates) is None for block in blocks)
    if malformed:
        findings.append(_finding(
            VerificationCode.EXPERIENCE_STRUCTURE,
            "Professional Experience role blocks are malformed.",
            "Render each role as `### EMPLOYER | START DATE - END DATE`, followed by "
            "`*JOB TITLE | LOCATION*` and achievement bullets.",
        ))
    if blocks:
        end_dates = [_date_key(_split_period(block.dates)[1]) for block in blocks if _split_period(block.dates)]
        if len(end_dates) == len(blocks) and end_dates != sorted(end_dates, reverse=True):
            findings.append(_finding(
                VerificationCode.EXPERIENCE_CHRONOLOGY,
                "Professional Experience is not in reverse chronological order.",
                "Restore source roles in descending order by employment end date.",
                observed=", ".join(block.dates for block in blocks),
            ))
        # A genuine return to an employer can appear between roles at another
        # company in reverse chronological order. Chronology, not grouping,
        # defines the required layout.
    if source_blocks and len(blocks) != len(source_blocks):
        findings.append(_finding(
            VerificationCode.EXPERIENCE_STRUCTURE,
            "Resume does not retain every source role exactly once.",
            "Restore every source role as one Professional Experience block.",
            expected=str(len(source_blocks)),
            observed=str(len(blocks)),
        ))
    if source_blocks and Counter(map(_role_record, blocks)) != Counter(map(_role_record, source_blocks)):
        findings.append(_finding(
            VerificationCode.IMMUTABLE_IDENTITY_CHANGED,
            "An employment record has an altered employer, title, or period.",
            "Preserve each source employer, title, and employment period together as one role.",
        ))

    return ResumeVerificationResult.from_findings(findings)
