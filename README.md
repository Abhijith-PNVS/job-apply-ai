# Job Apply AI

A LangGraph-based job application workflow focused on interview conversion.

## Compatibility spike

The first slice proves a deterministic Resume Matcher, a reusable Resume Writer →
Tech God review loop, a revision limit, LangGraph checkpointing, and a resumable
human approval interrupt bound to the exact resume hash.

The storage foundation includes durable SQLite checkpoints, idempotent Markdown
export, and distinct prepared/submitted application states.

Implemented product foundations:

- Requirement-first generation pipeline: the job description is analyzed before the resume is visible, producing role identity plus atomic P0–P3/category labels
- Evidence linking classifies every unchanged JD label as `exact`, `transferable`, `unsupported`, or `contradictory`; unsupported gaps stay visible and are never converted into candidate claims
- Exact-tool semantics require the exact named tool in candidate evidence (for example, LangGraph does not prove LangChain)
- Deterministic P0/P1/P2/P3 weighting (8/4/2/1) with exact/transferable credit (1/0.5) reports overall, priority, and category coverage
- Match analysis accounts for every requirement. Resumes retain strong source accomplishments, show directly supported P0/P1 evidence once in a natural section, and omit gap commentary rather than repeating JD keywords.
- Deterministic resume verification checks assigned coverage, exact tools, ATS structure, intact employment records, and reverse chronology before independent hierarchical review
- Review routing considers role identity/seniority, mandatory requirements, core scope, exact tools, preferred evidence, integrity, and chronology; fixable resume defects may be revised, but unresolvable P0 or manager-identity source gaps stop the loop
- Dashboard match analysis exposes role identity, weighted coverage, evidence citations, placements, exact-tool status, unsupported gaps, verifier findings, and routing checks
- The default dashboard and separate hosted agent generate a JD-led working resume. The writer may propose technologies, skills, metrics, accomplishments, and titles for roles without a source title. Source accomplishments are optional context, not a requirement for generated content. Name, contact information, education, employers, historical titles when present, locations, and employment periods remain anchored to the source. A JD checklist and role story guide the writer, and Tech God reviews the draft for job alignment and technical quality; review feedback can trigger up to four rewrites, but a Tech God score above 92 stops further automated rewriting and review. Unresolved findings remain visible. The dashboard displays the review and document coverage scores, neither of which predicts an ATS result. Local approval remains required for application actions.
- JD-led generation keeps application conditions such as location, work mode, relocation, and visa status out of resume scoring and the generated summary/skills. The summary focuses on engineering value; Technical Skills uses concise technology categories. Historical employment locations stay intact.
- The JD-led writer adapts work examples to the target level and each historical role, from implementation and independent delivery through senior/staff ownership and principal/architect direction when relevant. It shows technical decisions, operational results, and observable collaboration or leadership in experience bullets; user-facing interface work is included only when the role calls for it.
- Foundry-hosted reasoning is side-effect free. Export, browser fill, and any application action remain local and approval-bound; automatic submission is not permitted
- Structured local candidate profile with JSON persistence
- TXT, Markdown, DOCX, and PDF resume import
- Sample-derived `classic_ats` and `dense_backend` DOCX/PDF resume designs
- Responsive Resume Studio: upload a resume, paste or upload the job description, then preview, copy, or download the result as TXT, DOCX, or PDF. Download names use the candidate name, target role, and generation date. The gradient respects reduced motion, and the writer page does not load application-tracking data. The notebook photograph by [Tirachard Kumtanom](https://www.pexels.com/photo/white-blank-notebook-733857/) is served locally under the [Pexels license](https://www.pexels.com/license/).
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

To generate resumes in the local Resume Studio, copy `.env.example` to an ignored `.env` and set `OPENAI_API_KEY` and `OPENAI_MODEL` to a key and model available to your OpenAI API account. The local dashboard uses OpenAI directly; it does not require a Foundry project. Generation sends the uploaded resume and job description to OpenAI, so review both before submitting them. Keep your API key out of the browser, logs, and source control. The separate Foundry-hosted agent workflow still uses the Foundry settings in `.env.example` if you choose to run it.

The optional **Show run diagnostics** checkbox reveals in-memory run-local IDs,
action types, placement states and the stop reason. It does not include resume text,
contact information, quotations or job-description text.

Open `http://127.0.0.1:8765/`. The access-code lock is off by default; opening Studio creates a per-browser session with an HttpOnly cookie and CSRF token. To restore the lock, launch with `--require-access-code` and enter the one-time code printed in the local terminal. Do not share that code or redirect launch output to a shared log. The code expires after 10 minutes; restart Studio for a new one. Sessions last up to eight hours. Keep this single-worker dashboard on loopback, not behind a public proxy.

In **Import a Greenhouse or Lever posting**, enter an exact public job link (not a board/search page). Review the returned source and edit the JD before choosing **Generate resume**. Manual paste/upload still works for other sites. Studio sends the authorized resume and selected job revision through the direct OpenAI generation flow; exports stay local. Imported selections are temporary and session-owned. For identical Studio requests, generation results or uncertain failures are replayed for 10 minutes after completion within the running process. After expiry/restart a new request can incur another generation charge. If a run stops because an extracted fact cannot be matched to the uploaded text, Studio names the first mismatched field type, never its value. Check that field in the selectable text; if PDF reading order splits it, use an original DOCX or a corrected TXT copy. Studio allows 180 seconds for the entire workflow by default. For longer runs, append `--generation-timeout-seconds 600` to the dashboard launch command. This does not extend an individual OpenAI API request timeout. Use **Start a new generation** only if you intend to authorize another potentially paid run; ordinary retries retain the same operation ID. Studio does not use Firecrawl, submit applications, or provision a hosted API; the optional extension can fill approved fields locally.

### Scan a browser tab and fill an application

1. In Chrome (`chrome://extensions`) or Edge (`edge://extensions`), enable **Developer mode**, choose **Load unpacked**, and select the project's [extension](./extension) directory. Pin **Resume Studio Assistant**. After updating the code, reload the extension.
2. Open exactly one `http://127.0.0.1:8765/` Studio tab (unlock it if you enabled `--require-access-code`). In the HTTPS job-posting tab, open the extension and choose **Scan JD**. If the site has no usable posting markup, highlight just the description before scanning. Review/edit the captured text and choose **Replace JD in Studio**.
3. In Studio upload your source resume, generate, and review the result. The extension uses the **generated PDF**, not the original upload. If you change the JD in Studio, import the revised JD via the extension again and regenerate before filling.
4. Navigate to the intended application form yourself (including sign-in). Open the extension on that tab and choose **Preview fields and resume**. Verify the selected posting and the actual destination, edit suggested values, select individual fields and/or the PDF, and choose **Approve this fill**. The extension does not click Next or Submit. For unsupported controls or if the site rejects the PDF, use Studio's PDF download and attach it manually. Review the form before submitting it yourself.

This extension uses `activeTab` for the page you explicitly activate, plus host access to the local Studio origin (Chrome host permissions are not port-specific; the code checks the exact Studio URL). It has no all-sites grant, cookie permission, remote debugging connection, or native host to install. Only selected job metadata and the JD digest are kept in browser-session storage; PDF bytes and field values are held in memory. Closing the popup discards its preview. **Forget selected job** clears its saved selection. A site may react immediately to input or file changes even though the extension does not submit.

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

The separate CLI live mode also requires `OPENAI_API_KEY` and `OPENAI_MODEL` in `.env`:

```powershell
uv run --isolated --python 3.14 --with-editable ".[dev]" job-apply-spike --live
```

The complete design is documented in [docs/PROJECT_PLAN.md](docs/PROJECT_PLAN.md).
Resume typography, layout, and STAR rules are documented in
[docs/RESUME_DESIGN_SYSTEM.md](docs/RESUME_DESIGN_SYSTEM.md).
