"""Minimal localhost dashboard and JSON API."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import unicodedata
from collections import Counter
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Protocol
from uuid import UUID

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import BaseModel

from job_apply.candidate import CandidateProfileRepository
from job_apply.documents import (
    SUPPORTED_INPUTS,
    export_markdown_docx,
    export_markdown_pdf,
    read_resume,
    resume_plain_text,
)
from job_apply.foundry_model import build_foundry_chat_model
from job_apply.foundry_workflow import HostedResult
from job_apply.jd_resume import JDResumeResult, build_jd_resume_graph
from job_apply.openai_model import OpenAIModelConfigurationError, build_openai_chat_model
from job_apply.job_import import JobSelections, create_import_router
from job_apply.generation_ops import GenerationOperations
from job_apply.local_session import install_local_session
from job_apply.storage import ApplicationStatus, SQLiteApplicationStore


_MAX_INPUT_BYTES = 5_000_000
_MAX_TEXT_CHARACTERS = 100_000


class ResumeGenerator(Protocol):
    async def generate(self, resume_text: str, job_text: str) -> HostedResult | JDResumeResult: ...


class _JDResumeGenerator:
    source: str

    def __init__(self) -> None:
        self._graph = None

    def _build_model(self):
        raise NotImplementedError

    async def generate(self, resume_text: str, job_text: str, *, diagnostics: bool = False) -> JDResumeResult:
        if self._graph is None:
            self._graph = build_jd_resume_graph(self._build_model())
        state = await self._graph.ainvoke(
            {"messages": [{"role": "user", "content": f"RESUME:\n{resume_text}\n\nJOB DESCRIPTION:\n{job_text}"}],
             "diagnostics_enabled": diagnostics}
        )
        return JDResumeResult.model_validate_json(state["messages"][-1].content)


class FoundryResumeGenerator(_JDResumeGenerator):
    source = "foundry"

    def _build_model(self):
        return build_foundry_chat_model()


class OpenAIResumeGenerator(_JDResumeGenerator):
    source = "openai"

    def _build_model(self):
        return build_openai_chat_model()


class GenerationResponse(BaseModel):
    result: HostedResult | JDResumeResult
    source: str
    plain_text: str
    download_stem: str


class OdtDownloadRequest(BaseModel):
    markdown: str
    download_stem: str | None = None


def _filename_part(value: str, fallback: str) -> str:
    ascii_value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    part = re.sub(r"[^A-Za-z0-9]+", "_", ascii_value).strip("_")[:48].strip("_")
    return part or fallback


def _candidate_name(markdown: str) -> str:
    for line in markdown.splitlines():
        match = re.match(r"^#\s+(.+?)\s*$", line)
        if match:
            name = re.split(r"\s+(?:\||[\u2014\u2013-])\s+", match.group(1).strip(" #*"), maxsplit=1)[0]
            if name.casefold() in {"resume", "tailored resume", "curriculum vitae"}:
                return "Candidate"
            return name
    return "Candidate"


def _download_stem(markdown: str, target_role: str | None = None, *, on_date: date | None = None) -> str:
    name = _filename_part(_candidate_name(markdown), "Candidate")
    role = _filename_part(target_role or "", "Resume")
    return f"{name}_{role}_{(on_date or date.today()).isoformat()}"


def _requested_download_stem(value: str | None) -> str | None:
    if not value:
        return None
    ascii_value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", ascii_value[:240]).strip("_-")[:120].rstrip("_-")
    return stem if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,119}", stem) else None


def _dashboard_html() -> str:
    return Path(__file__).with_name('dashboard.html').read_text(encoding='utf-8')


async def _resume_input_text(resume_text: str, resume_file: UploadFile | None) -> str:
    pasted = resume_text.strip()
    if resume_file is None or not resume_file.filename:
        if not pasted:
            raise HTTPException(status_code=422, detail="Paste a resume or upload a resume file.")
        if len(pasted) > _MAX_TEXT_CHARACTERS:
            raise HTTPException(status_code=413, detail="Resume text is too large.")
        return pasted

    suffix = Path(resume_file.filename).suffix.casefold()
    if suffix not in SUPPORTED_INPUTS:
        raise HTTPException(
            status_code=422,
            detail="Resume must be a TXT, Markdown, DOCX, or PDF file.",
        )
    content = await resume_file.read(_MAX_INPUT_BYTES + 1)
    if len(content) > _MAX_INPUT_BYTES:
        raise HTTPException(status_code=413, detail="Resume file must be 5 MB or smaller.")
    temporary_path: Path | None = None
    try:
        with NamedTemporaryFile(delete=False, suffix=suffix) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(content)
        extracted = await asyncio.to_thread(read_resume, temporary_path)
    except Exception as error:
        raise HTTPException(status_code=422, detail="Could not read the uploaded resume.") from error
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    if not extracted.strip():
        raise HTTPException(status_code=422, detail="The uploaded resume did not contain readable text.")
    extracted = extracted.strip()
    if len(extracted) > _MAX_TEXT_CHARACTERS:
        raise HTTPException(status_code=413, detail="Extracted resume text is too large.")
    return extracted


def create_app(
    store: SQLiteApplicationStore,
    profile_repository: CandidateProfileRepository | None = None,
    resume_generator: ResumeGenerator | None = None,
    *, generation_timeout_seconds: float = 180, require_access_code: bool = False,
) -> FastAPI:
    app = FastAPI(title="Job Apply AI")
    app.state.local_session = install_local_session(app, require_access_code=require_access_code)
    selections = JobSelections()
    app.include_router(create_import_router(selections))
    generator = resume_generator or OpenAIResumeGenerator()
    operations = GenerationOperations(timeout_seconds=generation_timeout_seconds)

    @app.get("/", response_class=HTMLResponse)
    def home() -> str:
        return _dashboard_html()

    @app.get("/assets/notebook.webp", include_in_schema=False)
    def notebook_photo() -> FileResponse:
        return FileResponse(Path(__file__).with_name('notebook.webp'), media_type='image/webp')

    @app.get("/api/profile")
    def profile() -> dict[str, object]:
        if profile_repository is None or not profile_repository.path.exists():
            raise HTTPException(status_code=404, detail="Candidate profile not configured.")
        return profile_repository.export_dict()

    @app.get("/api/applications")
    def applications() -> list[dict[str, object]]:
        return [item.model_dump(mode="json") for item in store.list_applications()]

    @app.post("/api/generate", response_model=GenerationResponse)
    async def generate_resume(
        request: Request,
        resume_text: str = Form(default=""),
        job_description: str = Form(default=""),
        job_id: str | None = Form(default=None),
        revision: int | None = Form(default=None),
        operation_id: UUID | None = Form(default=None),
        resume_file: UploadFile | None = File(default=None),
        diagnostics: bool = Form(default=False),
    ) -> GenerationResponse:
        owner = request.state.session_id
        job_text = job_description.strip()
        if job_id is not None or revision is not None:
            if not job_id or revision is None or not operation_id or job_text:
                raise HTTPException(422, 'Supply a posting ID, revision and operation ID instead of pasted text.')
            job_text = selections.resolve(owner, job_id, revision).description
        if len(job_text) > _MAX_TEXT_CHARACTERS:
            raise HTTPException(status_code=413, detail="Job description is too large.")
        if len(job_text) < 40:
            raise HTTPException(
                status_code=422,
                detail="Add a job description with at least 40 characters.",
            )
        source_resume = await _resume_input_text(resume_text, resume_file)
        if len(source_resume) < 40:
            raise HTTPException(
                status_code=422,
                detail="Add a resume with at least 40 characters.",
            )
        if diagnostics and not isinstance(generator, _JDResumeGenerator):
            raise HTTPException(422, 'Diagnostics are unavailable for this generator.')

        source = getattr(generator, "source", "custom")

        async def generate() -> GenerationResponse:
            if diagnostics:
                result = await generator.generate(source_resume, job_text, diagnostics=True)
            else:
                result = await generator.generate(source_resume, job_text)
            target_role = getattr(result, "target_role", None) or getattr(getattr(result, "match", None), "target_role", None)
            return GenerationResponse(
                result=result,
                source=source,
                plain_text=resume_plain_text(result.resume_markdown),
                download_stem=_download_stem(result.resume_markdown, target_role),
            )

        if operation_id is not None:
            payload = json.dumps([job_id, revision, job_text, source_resume, diagnostics, source])
            fingerprint = hashlib.sha256(payload.encode()).hexdigest()
            return await operations.run(owner, str(operation_id), fingerprint, generate)
        try:
            return await generate()
        except HTTPException:
            raise
        except OpenAIModelConfigurationError as error:
            raise HTTPException(503, str(error)) from None
        except Exception:
            raise HTTPException(502, 'Resume generation failed. Check the local model configuration.') from None

    @app.post("/api/download/{format}")
    async def download_resume(format: str, request: OdtDownloadRequest) -> Response:
        exporters = {
            "docx": (export_markdown_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
            "pdf": (export_markdown_pdf, "application/pdf"),
        }
        if format not in exporters and format != "txt":
            raise HTTPException(status_code=404, detail="Unsupported download format.")
        markdown = request.markdown.strip()
        if not markdown:
            raise HTTPException(status_code=422, detail="Generate a resume before downloading it.")
        stem = _requested_download_stem(request.download_stem) or _download_stem(markdown)
        disposition = f'attachment; filename="{stem}.{format}"'
        if format == "txt":
            return Response(
                resume_plain_text(markdown),
                media_type="text/plain",
                headers={"Content-Disposition": disposition},
            )
        temporary_path: Path | None = None
        try:
            with NamedTemporaryFile(delete=False, suffix=f".{format}") as temporary:
                temporary_path = Path(temporary.name)
            exporter, media_type = exporters[format]
            await asyncio.to_thread(exporter, markdown, temporary_path)
            content = temporary_path.read_bytes()
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
        return Response(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": disposition},
        )

    @app.get("/api/metrics")
    def metrics() -> dict[str, object]:
        applications = store.list_applications()
        statuses = Counter(item.status.value for item in applications)
        submitted = store.count_submitted()
        interviewed = sum(
            item.status in {ApplicationStatus.INTERVIEW, ApplicationStatus.OFFER}
            for item in applications
        )
        return {
            "applications": len(applications),
            "submitted": submitted,
            "interviews": interviewed,
            "interview_conversion_rate": interviewed / submitted if submitted else 0.0,
            "by_status": dict(statuses),
        }

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local Job Apply AI dashboard.")
    parser.add_argument("--database", default="data/job_apply.db")
    parser.add_argument("--profile", default="data/profile.json")
    parser.add_argument('--generation-timeout-seconds', type=float, default=180,
                        help='Total time allowed per generation (default: 180 seconds).')
    parser.add_argument('--require-access-code', action='store_true',
                        help='Require the one-time local Studio access code (off by default).')
    args = parser.parse_args()
    store = SQLiteApplicationStore(Path(args.database))
    profile = CandidateProfileRepository(Path(args.profile))
    app = create_app(store, profile, generation_timeout_seconds=args.generation_timeout_seconds,
                     require_access_code=args.require_access_code)
    if args.require_access_code:
        print('Resume Studio local access code:', app.state.local_session.issue_code(), flush=True)
    uvicorn.run(app, host="127.0.0.1", port=8765, proxy_headers=False)


if __name__ == "__main__":
    main()
