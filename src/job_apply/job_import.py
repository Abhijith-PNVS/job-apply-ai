"""Exact public ATS posting imports and process-local, revisioned JD drafts."""

import asyncio
import json
import re
import time
from collections import OrderedDict
from dataclasses import dataclass, replace
from html import unescape
from html.parser import HTMLParser
from threading import Lock
from typing import Literal
from uuid import uuid4

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

_MAX_TEXT = 100_000
_MAX_RESPONSE = 1_000_000
_BOARD = r"([a-zA-Z0-9][a-zA-Z0-9_-]{0,99})"
_UUID = r"([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})"
_TRACKING_PARAM = r"(?:gh_src|lever-source|lever-origin|utm_[a-z]+)=[a-zA-Z0-9._%+~-]*"
_TRACKING = rf"(?:\?{_TRACKING_PARAM}(?:&{_TRACKING_PARAM})*)?"


@dataclass(frozen=True)
class PostingRef:
    provider: Literal["greenhouse", "lever"]
    board: str
    posting_id: str
    url: str
    endpoint: str

    @classmethod
    def parse(cls, url: str) -> "PostingRef":
        gh = re.fullmatch(r"https://((?:boards|job-boards)\.greenhouse\.io)/" + _BOARD
                          + r"/jobs/([1-9][0-9]{0,19})/?" + _TRACKING, url)
        if gh:
            host, board, posting = gh.groups()
            return cls("greenhouse", board, posting, f"https://{host}/{board}/jobs/{posting}",
                       f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{posting}")
        lever = re.fullmatch(r"https://jobs(\.eu)?\.lever\.co/" + _BOARD + "/" + _UUID
                             + r"(?:/apply)?/?" + _TRACKING, url)
        if lever:
            region, board, posting = lever.groups()
            region = region or ""
            posting = posting.lower()
            return cls("lever", board, posting, f"https://jobs{region}.lever.co/{board}/{posting}",
                       f"https://api{region}.lever.co/v0/postings/{board}/{posting}?mode=json")
        raise HTTPException(422, "Enter an exact public Greenhouse or Lever posting URL.")


class _ReadableHTML(HTMLParser):
    blocks = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "section", "tr"}

    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        elif tag in self.blocks:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)
        elif tag in self.blocks:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _string(value):
    return value.strip() if isinstance(value, str) else ""


def _html(value):
    parser = _ReadableHTML()
    parser.feed(_string(value))
    parser.close()
    return "\n".join(line.strip() for line in "".join(parser.parts).splitlines() if line.strip())


def _extract(ref, item):
    if not isinstance(item, dict) or str(item.get("id")) != ref.posting_id:
        raise ValueError
    if ref.provider == "greenhouse":
        title = _string(item.get("title"))
        content = _string(item.get("content"))
        description = _html(unescape(content) if "&lt;" in content and "<" not in content else content)
    else:
        title = _string(item.get("text"))
        sections = [_string(item.get("descriptionPlain")) or _html(item.get("description"))]
        for section in item.get("lists", []):
            if not isinstance(section, dict):
                raise ValueError
            sections.extend([_string(section.get("text")), _html(section.get("content"))])
        sections.append(_string(item.get("additionalPlain")) or _html(item.get("additional")))
        description = "\n\n".join(filter(None, sections))
    company = _string(item.get("company_name")) or ref.board
    if not title or len(title) > 1000 or len(company) > 1000 or not 0 < len(description) <= _MAX_TEXT:
        raise ValueError
    return title, company, description


async def _fetch(ref):
    try:
        async with asyncio.timeout(12), httpx.AsyncClient(timeout=5, trust_env=False,
                                                          follow_redirects=False) as client:
            async with client.stream("GET", ref.endpoint, headers={"Accept": "application/json",
                                                                  "Accept-Encoding": "identity"}) as response:
                if response.status_code == 404:
                    raise HTTPException(404, "Posting not found.")
                response.raise_for_status()
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    raise ValueError
                data = bytearray()
                async for chunk in response.aiter_raw():
                    if len(data) + len(chunk) > _MAX_RESPONSE:
                        raise ValueError
                    data.extend(chunk)
        return _extract(ref, json.loads(data))
    except (httpx.HTTPError, TimeoutError, ValueError, TypeError, AssertionError, RecursionError):
        raise HTTPException(502, "Could not import this posting. Paste the job description instead.") from None


@dataclass(frozen=True)
class SelectedJob:
    job_id: str
    revision: int
    title: str
    company: str
    url: str
    description: str


class JobSelections:
    def __init__(self, *, max_entries=128, ttl_seconds=3600):
        if max_entries < 1 or ttl_seconds <= 0:
            raise ValueError("Selection limits must be positive.")
        self._limit = max_entries
        self._ttl = ttl_seconds
        self._entries: OrderedDict[tuple[str, str], tuple[float, SelectedJob]] = OrderedDict()
        self._lock = Lock()

    def _expire(self):
        now = time.monotonic()
        while self._entries and next(iter(self._entries.values()))[0] <= now:
            self._entries.popitem(last=False)

    def add(self, owner, title, company, url, description):
        with self._lock:
            self._expire()
            if len(self._entries) >= self._limit:
                self._entries.popitem(last=False)
            job = SelectedJob(uuid4().hex, 1, title, company, url, description)
            self._entries[owner, job.job_id] = time.monotonic() + self._ttl, job
            return job

    def _current(self, owner, job_id, revision):
        self._expire()
        entry = self._entries.get((owner, job_id))
        if entry is None:
            raise HTTPException(404, "Selection not found or expired.")
        if entry[1].revision != revision:
            raise HTTPException(409, "Selection revision is stale.")
        return entry[1]

    def resolve(self, owner, job_id, revision) -> SelectedJob:
        with self._lock:
            return self._current(owner, job_id, revision)

    def update(self, owner, job_id, revision, description):
        with self._lock:
            current = self._current(owner, job_id, revision)
            if not description.strip():
                raise HTTPException(422, "Description cannot be blank.")
            updated = replace(current, revision=revision + 1, description=description)
            key = owner, job_id
            self._entries[key] = time.monotonic() + self._ttl, updated
            self._entries.move_to_end(key)
            return updated


class _Import(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(max_length=2048)


class _Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(strict=True, ge=1)
    description: str = Field(max_length=_MAX_TEXT, min_length=1)


def _owner(request):
    owner = getattr(request.state, "session_id", None)
    if not isinstance(owner, str) or not owner:
        raise HTTPException(403, "Local Studio request required.")
    return owner


def create_import_router(store: JobSelections) -> APIRouter:
    router = APIRouter()

    @router.post("/api/jobs/import")
    async def import_job(request: Request, body: _Import) -> SelectedJob:
        owner = _owner(request)
        ref = PostingRef.parse(body.url)
        title, company, description = await _fetch(ref)
        return store.add(owner, title, company, ref.url, description)

    @router.put("/api/jobs/{job_id}")
    def edit_job(job_id: str, request: Request, body: _Edit) -> SelectedJob:
        return store.update(_owner(request), job_id, body.revision, body.description)

    return router
