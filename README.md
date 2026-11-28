# Job Apply AI

A LangGraph-based job application workflow focused on interview conversion.

## Compatibility spike

The first slice proves a deterministic Resume Matcher, a reusable Resume Writer →
Tech God review loop, a revision limit, LangGraph checkpointing, and a resumable
human approval interrupt bound to the exact draft hash.

The storage foundation includes durable SQLite checkpoints, idempotent Markdown
export, and distinct prepared/submitted application states.

Implemented product foundations:

- Structured local candidate profile with JSON persistence
- TXT, Markdown, DOCX, and PDF resume import
- Sample-derived `classic_ats` and `dense_backend` DOCX/PDF resume designs
- Local DOCX and PDF downloads for generated Markdown drafts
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
