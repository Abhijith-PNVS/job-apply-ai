# Job Apply AI

A LangGraph-based job application workflow focused on interview conversion.

## Compatibility spike

The first slice proves a deterministic Resume Matcher, a reusable Resume Writer →
Tech God review loop, a revision limit, LangGraph checkpointing, and a resumable
human approval interrupt bound to the exact resume hash.

The storage foundation includes durable SQLite checkpoints, idempotent Markdown
export, and distinct prepared/submitted application states.

Implemented product foundations:

- Requirement-first Foundry pipeline: the job description is analyzed before the resume is visible, producing role identity plus atomic P0–P3/category labels
- Evidence linking classifies every unchanged JD label as `exact`, `transferable`, `unsupported`, or `contradictory`; unsupported gaps stay visible and are never converted into candidate claims
- Exact-tool semantics require the exact named tool in candidate evidence (for example, LangGraph does not prove LangChain)
- Deterministic P0/P1/P2/P3 weighting (8/4/2/1) with exact/transferable credit (1/0.5) reports overall, priority, and category coverage
- Match analysis accounts for every requirement. Resumes retain strong source accomplishments, show directly supported P0/P1 evidence once in a natural section, and omit gap commentary rather than repeating JD keywords.
- Deterministic resume verification checks assigned coverage, exact tools, ATS structure, immutable identity/history, contiguous roles, and reverse chronology before independent hierarchical review
- Review routing considers role identity/seniority, mandatory requirements, core scope, exact tools, preferred evidence, integrity, and chronology; fixable resume defects may be revised, but unresolvable P0 or manager-identity source gaps stop the loop
- Dashboard match analysis exposes role identity, weighted coverage, evidence citations, placements, exact-tool status, unsupported gaps, verifier findings, and routing checks
- The default dashboard and hosted agent generate a JD-led working resume. The writer may propose technologies, skills, role titles, metrics, and accomplishments that are not present in the source resume. Source accomplishments are optional context, not a requirement for generated content. Name, contact information, education, employers, locations, and employment periods remain anchored to the source. A JD checklist and role story guide the writer, and Tech God reviews the draft for job alignment and technical quality; review feedback can trigger up to four rewrites. The dashboard displays the review and document coverage scores, neither of which predicts an ATS result. Local approval remains required for application actions.
- Foundry-hosted reasoning is side-effect free. Export, browser fill, and any application action remain local and approval-bound; automatic submission is not permitted
- Structured local candidate profile with JSON persistence
- TXT, Markdown, DOCX, and PDF resume import
- Sample-derived `classic_ats` and `dense_backend` DOCX/PDF resume designs
- Local DOCX and PDF downloads for generated Markdown resumes
- STAR-derived role bullet contracts and validation
- Public Greenhouse and Lever discovery adapters
- Bounded local scraper for schema.org `JobPosting` data on explicitly supplied public HTTPS pages
- Canonical job deduplication and posting-liveness checks
- Explainable job-quality and company hiring signals
- Local FastAPI dashboard and pipeline metrics
- Exact-state approval for visible Playwright autofill; no submit operation exists
- Deterministic A/B assignment and minimum-sample outcome summaries

Run the offline demonstration without using API credits:

```powershell
uv run --isolated --python 3.14 --with-editable ".[dev]" job-apply-spike --auto-approve
```

Run the focused tests:

```powershell
uv run --isolated --python 3.14 --with-editable ".[dev]" pytest
```

Run the local dashboard:

```powershell
uv run --isolated --python 3.14 --with-editable ".[dev]" job-apply-dashboard
```

The optional **Show run diagnostics** checkbox reveals in-memory run-local IDs,
action types, placement states and the stop reason. It does not include resume text,
contact information, quotations or job-description text.

Discover roles from public career pages that publish schema.org `JobPosting` data:

```powershell
uv run --isolated --python 3.14 --with-editable ".[dev]" job-apply-discover https://job-boards.greenhouse.io/anthropic
```

Greenhouse and Lever board URLs are automatically routed through their public APIs;
other career pages use schema.org `JobPosting` extraction. Replace the example URL
with the real company board you want to search. Reserved example
domains are documentation placeholders and may not resolve or contain job data.
The scraper accepts only explicit public HTTPS URLs, revalidates redirect targets,
limits each response to 2 MB, and does not bypass authentication, CAPTCHAs, or
site access controls. Greenhouse and Lever public APIs remain the preferred sources.

Render the local structured profile with either sample-derived design:

```powershell
uv run --isolated --python 3.14 --with-editable ".[dev]" job-apply-render --profile data/profile.json --output outputs/resume --design classic_ats
```

Use `--design dense_backend` for the tighter 10-point backend layout.

Visible browser autofill requires Chromium once:

```powershell
uv run --isolated --python 3.14 --with-editable ".[dev]" playwright install chromium
```

The browser adapter fills only a previously approved exact field plan and leaves
the visible form open for human review. It has no submit method.

Live mode also requires `OPENAI_API_KEY` and `OPENAI_MODEL` in `.env`:

```powershell
uv run --isolated --python 3.14 --with-editable ".[dev]" job-apply-spike --live
```

The complete design is documented in [docs/PROJECT_PLAN.md](docs/PROJECT_PLAN.md).
Resume typography, layout, and STAR rules are documented in
[docs/RESUME_DESIGN_SYSTEM.md](docs/RESUME_DESIGN_SYSTEM.md).
