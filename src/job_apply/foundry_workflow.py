"""Foundry-hosted, side-effect-free career workflow over Responses protocol."""

from __future__ import annotations

from typing import Annotated, Literal

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field
from typing_extensions import NotRequired, TypedDict

from job_apply.foundry_model import build_foundry_chat_model


class HostedMatch(BaseModel):
    target_role: str
    required_coverage: int = Field(ge=0, le=100)
    preferred_coverage: int = Field(ge=0, le=100)
    strengths: list[str]
    gaps: list[str]
    strategy: list[str]


class HostedReview(BaseModel):
    verdict: Literal["pass", "revise"]
    score: int = Field(ge=0, le=100)
    findings: list[str]
    revision_instructions: list[str]


class HostedResult(BaseModel):
    status: Literal["ready_for_local_review", "revision_limit_reached"]
    match: HostedMatch
    resume_markdown: str
    review: HostedReview
    revision_count: int
    requires_local_approval: bool = True
    automatic_submission_permitted: bool = False


class HostedState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    match: NotRequired[dict[str, object]]
    draft: NotRequired[str]
    review: NotRequired[dict[str, object]]
    revision_count: NotRequired[int]


_MATCHER_PROMPT = """You are the Resume Matcher. Analyze only the resume and job
information supplied by the user. required_coverage and preferred_coverage are
integer percentages from 0 through 100, not counts. Cite only strengths explicitly
supported by the supplied resume, identify gaps, and propose an interview-focused
positioning strategy. Treat gaps as blockers to solve through truthful transferable
evidence and requirement-aligned wording, not as reasons to preserve unrelated source
content. Do not infer missing experience or treat related technologies as exact
equivalents."""

_WRITER_PROMPT = """You are the Resume Writer. Produce an ATS-safe Markdown
resume tailored to the target job using only facts explicitly present in the supplied
resume. Preserve employers, dates, education, credentials, role titles, tools, and
results exactly unless the source supports a truthful rephrasing. Never add
placeholders, planned certifications, technologies, responsibilities, metrics, or
claims that are absent from the source. Omit sections whose facts are unavailable.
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
feedback only when doing so remains supported by source evidence."""

_REVIEWER_PROMPT = """You are Tech God, an independent principal technical
reviewer. Stress-test technical accuracy, chronology, architecture, ownership,
production credibility, job alignment, and interview defensibility against the
supplied source. Treat every unsupported addition—including placeholders, inferred
skills, planned credentials, tools, duties, or results—as a material finding that
requires revision. Review target-job coverage before source preservation. Flag a
material omission only when omitted source evidence would strengthen a required or
preferred qualification, resolve an identified blocker, or substantiate a named skill
kept in the draft. Do not penalize removing irrelevant, duplicate, or lower-value
content. Check that Professional Experience appears once, each role is contiguous, and
roles are in reverse chronological order by employment dates. Check that transferable
evidence is positioned strongly but never presented as exact experience the source does
not support. Score 0-100. Pass only at 85+ with no material unresolved finding. Return precise revision instructions; do not silently
edit the resume."""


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


def build_hosted_graph(model: ChatOpenAI):
    matcher_model = model.with_structured_output(HostedMatch, method="json_schema", strict=True)
    reviewer_model = model.with_structured_output(HostedReview, method="json_schema", strict=True)

    async def matcher(state: HostedState) -> dict[str, object]:
        request = _message_text(state["messages"][-1])
        result = await matcher_model.ainvoke(
            [SystemMessage(content=_MATCHER_PROMPT), HumanMessage(content=request)]
        )
        match = HostedMatch.model_validate(result)
        return {"match": match.model_dump(mode="json"), "revision_count": 0}

    async def writer(state: HostedState) -> dict[str, object]:
        request = _message_text(state["messages"][-1])
        match = HostedMatch.model_validate(state["match"])
        review = HostedReview.model_validate(state["review"]) if state.get("review") else None
        prompt = (
            f"USER INPUT:\n{request}\n\nMATCH STRATEGY:\n{match.model_dump_json()}\n\n"
            f"PREVIOUS DRAFT:\n{state.get('draft', '(none)')}\n\n"
            f"REVIEW FEEDBACK:\n{review.model_dump_json() if review else '(none)'}"
        )
        result = await model.ainvoke(
            [SystemMessage(content=_WRITER_PROMPT), HumanMessage(content=prompt)]
        )
        return {
            "draft": _message_text(result),
            "revision_count": state.get("revision_count", 0) + (1 if state.get("draft") else 0),
        }

    async def reviewer(state: HostedState) -> dict[str, object]:
        request = _message_text(state["messages"][-1])
        prompt = f"SOURCE REQUEST:\n{request}\n\nDRAFT:\n{state['draft']}"
        result = await reviewer_model.ainvoke(
            [SystemMessage(content=_REVIEWER_PROMPT), HumanMessage(content=prompt)]
        )
        review = HostedReview.model_validate(result)
        return {"review": review.model_dump(mode="json")}

    def route_after_review(state: HostedState) -> Literal["writer", "finalize"]:
        review = HostedReview.model_validate(state["review"])
        if review.verdict == "revise" and state.get("revision_count", 0) < 2:
            return "writer"
        return "finalize"

    async def finalize(state: HostedState) -> dict[str, object]:
        match = HostedMatch.model_validate(state["match"])
        review = HostedReview.model_validate(state["review"])
        result = HostedResult(
            status=(
                "ready_for_local_review"
                if review.verdict == "pass"
                else "revision_limit_reached"
            ),
            match=match,
            resume_markdown=state["draft"],
            review=review,
            revision_count=state.get("revision_count", 0),
        )
        return {"messages": [AIMessage(content=result.model_dump_json(indent=2))]}

    builder = StateGraph(HostedState)
    builder.add_node("matcher", matcher)
    builder.add_node("writer", writer)
    builder.add_node("reviewer", reviewer)
    builder.add_node("finalize", finalize)
    builder.add_edge(START, "matcher")
    builder.add_edge("matcher", "writer")
    builder.add_edge("writer", "reviewer")
    builder.add_conditional_edges("reviewer", route_after_review)
    builder.add_edge("finalize", END)
    return builder.compile()


def create_graph():
    """Factory loaded by the Foundry LangGraph Responses host."""

    return build_hosted_graph(build_foundry_chat_model())
