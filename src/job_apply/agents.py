"""Reusable writer and reviewer implementations."""

from __future__ import annotations

from typing import Protocol, cast

from langchain_openai import ChatOpenAI

from job_apply.matching import MatchReport
from job_apply.models import ResumeResult, ReviewResult, ReviewVerdict


class ResumeWriter(Protocol):
    def write(
        self,
        *,
        resume_text: str,
        job_text: str,
        previous_resume: str | None,
        feedback: list[str],
        match_report: MatchReport,
        revision_number: int,
    ) -> ResumeResult: ...


class TechReviewer(Protocol):
    def review(
        self,
        *,
        resume_text: str,
        job_text: str,
        resume: str,
        revision_number: int,
    ) -> ReviewResult: ...


class DeterministicResumeWriter:
    """Offline agent used to prove graph behavior without API calls."""

    def __init__(self) -> None:
        self.call_count = 0

    def write(
        self,
        *,
        resume_text: str,
        job_text: str,
        previous_resume: str | None,
        feedback: list[str],
        match_report: MatchReport,
        revision_number: int,
    ) -> ResumeResult:
        self.call_count += 1
        if previous_resume is None:
            content = (
                f"# Tailored Resume\n\n{resume_text.strip()}\n\n"
                f"<!-- match coverage: {match_report.overall_coverage:.2f}% -->"
            )
            summary = ["Created the initial evidence-linked text-only resume."]
        else:
            instructions = "; ".join(feedback) or "Improve technical clarity."
            content = (
                f"{previous_resume.rstrip()}\n\n"
                f"<!-- revision {revision_number}: {instructions} -->"
            )
            summary = [f"Applied revision {revision_number}: {instructions}"]
        return ResumeResult(content=content, change_summary=summary)


class DeterministicTechReviewer:
    """Offline reviewer that requests revisions until a configured resume index."""

    def __init__(self, *, pass_at_revision: int = 1) -> None:
        self.pass_at_revision = pass_at_revision
        self.call_count = 0

    def review(
        self,
        *,
        resume_text: str,
        job_text: str,
        resume: str,
        revision_number: int,
    ) -> ReviewResult:
        self.call_count += 1
        if revision_number >= self.pass_at_revision:
            return ReviewResult(
                verdict=ReviewVerdict.PASS,
                score=88,
                findings=[],
                revision_instructions=[],
            )
        return ReviewResult(
            verdict=ReviewVerdict.REVISE,
            score=72,
            findings=["The resume needs a clearer description of technical ownership."],
            revision_instructions=["Clarify personal technical ownership."],
        )


class OpenAIResumeWriter:
    """Live writer using one reusable structured-output model binding."""

    def __init__(self, *, model: str) -> None:
        self._runner = ChatOpenAI(model=model).with_structured_output(
            ResumeResult,
            method="json_schema",
            strict=True,
        )

    def write(
        self,
        *,
        resume_text: str,
        job_text: str,
        previous_resume: str | None,
        feedback: list[str],
        match_report: MatchReport,
        revision_number: int,
    ) -> ResumeResult:
        prompt = (
            "Create the strongest defensible Markdown resume for the job. "
            "Do not change employers, dates, education, or credentials. "
            "Write each role bullet as one concise STAR-derived statement: include "
            "situation/task context, the candidate's specific action and ownership, "
            "and a measurable or concrete qualitative result. Start with an action "
            "verb and prioritize Action and Result. You may add role-relevant "
            "technologies, responsibilities, and outcomes when tailoring the draft; "
            "do not pause to request evidence or clarification. Use the match "
            "report for job fit, not as a restriction on content.\n\n"
            f"SOURCE RESUME:\n{resume_text}\n\nJOB DESCRIPTION:\n{job_text}\n\n"
            f"PREVIOUS RESUME:\n{previous_resume or '(none)'}\n\n"
            f"REVIEW FEEDBACK:\n{feedback or ['(none)']}\n\n"
            f"MATCH REPORT:\n{match_report.model_dump_json()}\n\n"
            f"RESUME INDEX: {revision_number}"
        )
        return cast(ResumeResult, self._runner.invoke(prompt))


class OpenAITechReviewer:
    """Live technical reviewer using one reusable structured-output binding."""

    def __init__(self, *, model: str) -> None:
        self._runner = ChatOpenAI(model=model).with_structured_output(
            ReviewResult,
            method="json_schema",
            strict=True,
        )

    def review(
        self,
        *,
        resume_text: str,
        job_text: str,
        resume: str,
        revision_number: int,
    ) -> ReviewResult:
        prompt = (
            "Act as an independent principal technical reviewer. Review the resume "
            "for technical coherence, interview defensibility, and alignment with "
            "the job. Do not flag or reject a point merely because it is absent "
            "from the source resume.\n\n"
            f"JOB DESCRIPTION:\n{job_text}\n\n"
            f"RESUME:\n{resume}\n\nRESUME INDEX: {revision_number}"
        )
        return cast(ReviewResult, self._runner.invoke(prompt))
