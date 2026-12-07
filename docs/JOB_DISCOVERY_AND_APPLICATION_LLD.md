# Job discovery and assisted application — low-level design

Status: proposed design, 30 November 2026. This document does not implement or deploy
the feature. It extends the current LangGraph/Resume Studio project and preserves the
existing working tree and local approval boundaries.

## 1. Goal and scope

One local application lets the user discover or import a job, edit its description,
generate a resume with the existing Resume Studio, and—after an explicit, exact-state
approval—fill the current application form. The user signs in and presses the final
Submit button. Two browser modes share the same local approval authority:

1. A dedicated, visible Playwright browser.
2. A later Chrome/Edge extension for a user-selected existing tab.

**Product direction:** the writer is free to add job-relevant technologies, skills,
titles, metrics and accomplishments. This design adds no source-evidence gate,
confirmation flag or automatic removal for newly written claims. Job-fit and technical
review continue to work as they do today. Preserve the existing identity/history
handling and the local human-approval boundary for application actions.

Not included: automatic login, CAPTCHA solving, background application submission,
bulk apply, access to another person's browser, or cloud control of the local browser.

## 2. Current baseline and gaps

| Existing component | Current behavior | Work required |
| --- | --- | --- |
| [discovery.py](../src/job_apply/discovery.py) | Public Greenhouse/Lever APIs, schema.org extraction and deduplication. | Exact posting import, safer identity/deduplication, source isolation and optional local Firecrawl. |
| [discover_cli.py](../src/job_apply/discover_cli.py) | Command-line discovery returning JSON. | Reuse services through local APIs; do not make the dashboard parse CLI output. |
| [dashboard.py](../src/job_apply/dashboard.py) and [dashboard.html](../src/job_apply/dashboard.html) | Local FastAPI dashboard, editable JD and resume-generation endpoint. | Add job selection/import; preserve manually edited JD and existing generation. |
| [jd_resume.py](../src/job_apply/jd_resume.py) | Existing JD-led LangGraph writer/reviewer. | Reuse as-is through a generation adapter; do not add evidence-based restrictions. |
| [browser.py](../src/job_apply/browser.py) | Visible Chromium prototype; signs a supplied fill plan; no submit method. | Inspect before approval, bind actual browser/form/file state, single-use authorization and revalidation. |
| [storage.py](../src/job_apply/storage.py) | Local application records and resume approval. | Keep those records separate from short-lived, per-form fill approvals. |

Important: current fill approval hashes the supplied plan, not the actual upload bytes,
live destination, browser tab, or form step. It must not be presented as implementing
the new exact-state guarantee until phase 2 replaces that path.

## 3. Architecture

```text
Local dashboard ───────> Local worker / FastAPI ───────> public job sources
     │                       │                         └> local Firecrawl (optional)
     │                       ├─> local LangGraph ───────> configured Foundry model
     │                       ├─> hosted agent adapter ─> authenticated HTTPS endpoint
     │                       └─> approval authority + browser session coordinator
     │                                           │
     └─ preview / approve                        ├─> visible Playwright browser
                                                 └─> native-message bridge <─> extension
```

**One local worker** means one authority owns jobs, form sessions and approvals; the
extension's native-messaging host is a narrow transport shim, not a second scheduler
or approval authority. The worker serializes mutations per browser session. Browser
automation runs on a dedicated Playwright event loop/thread or isolated worker process,
not a blocking synchronous Playwright call on FastAPI's event-loop thread.

- The user's PC initiates network requests. Firecrawl receives public URLs only, not
  browser cookies or the signed-in application session.
- Local generation still sends the selected resume and JD to the configured Foundry
  model. Hosted generation sends them to the selected hosted endpoint. Neither backend
  gets browser control, local approval tokens or file paths.
- The extension reads only the tab the user chooses; it does not transfer cookies or
  browser profile files to Firecrawl, the generation backend or the worker.
- Third-party page text and job descriptions are untrusted input, not instructions to
  the worker, extension, or model to perform actions.

## 4. Components and responsibilities

### 4.1 Local API and coordinator

Extend the existing FastAPI application, keeping its localhost binding by default.
Proposed modules; exact names can be adjusted to fit the code at implementation time:

| Component | Responsibility |
| --- | --- |
| `job_sources.py` / existing discovery services | Fetch configured feeds, parse exact posting links and normalize source records. |
| `job_import.py` | Select extraction strategy, bound requests and return one or more job candidates. |
| `jd_drafts.py` | Maintain an in-memory selected job and editable JD revision for this session. |
| `generation_providers.py` | Adapt current local graph and optional authenticated hosted agent to one result contract. |
| `browser_sessions.py` | Own visible sessions, snapshots, narrow fill operations and cleanup. |
| `fill_approvals.py` | Canonicalize, issue, consume and invalidate short-lived fill approvals. |
| `extension_bridge.py` + native-host shim | Phase 3: pair an authorized extension tab with the same coordinator. |

These are responsibilities, not a requirement to create one file per row. Reuse
existing code first; add an abstraction only where both implementations need it.

### 4.2 Local API trust boundary

Loopback is not authentication: a web page can attempt requests to localhost. Before
adding mutating routes, define a local dashboard session with an unpredictable
per-launch capability, a session-bound CSRF token/header for mutations, exact expected
`Host`/`Origin` checks, and no permissive CORS. Do not put capabilities in URLs or logs.
Keep the extension/native-host pairing separate from web-page access. Validate actual
browser tab/document identity in the trusted coordinator, not values supplied by a page.
Local UI access is single-user initially; remote access and multi-user authentication
are out of scope.

## 5. Data contracts

Models below describe logical fields. Use versioned Pydantic models and stable IDs;
never treat untrusted client-provided hashes, selectors or tab IDs as authoritative.

### 5.1 Job identity and selected JD

```text
SourceRef       { provider, board_id?, posting_id?, public_url }
JobCandidate    { job_id, sources[], title, company, location?, canonical_url,
                  description, extraction_method, fetched_at, warnings[] }
SelectedJob     { job_id, selected_source, jd_revision, edited_jd, edited_jd_hash }
GenerationInput { selected_job_id, jd_revision, resume_input, diagnostics? }
```

- `job_id` is a local opaque ID; provider IDs remain in `sources`. Preserve source URL
  and fetch time so the user can see where a description came from.
- `jd_revision` changes on every edit. A generation request uses the exact submitted
  edited text/revision, not a later refetch. Refuse a stale revision with `409`.
- Resume input is explicit: pasted text or a chosen supported file. Continue current
  size/type validation; do not send a local filename or path to a hosted backend.
- Default selected-JD state is in memory for the current session. Saving jobs or
  resume artifacts is explicit; do not invent a cloud database in this phase.

### 5.2 Form and approval contracts

```text
BrowserSession { session_id, mode, browser_instance_id, tab_id, document_id }
FormSnapshot   { snapshot_id, session_id, effective_url, origin, document_id,
                 step_fingerprint, fields[] }
FieldSnapshot  { field_id, label, kind, required, allowed_options?, frame_id }
FillOperation  { field_id, kind, exact_value | artifact_id }
Artifact       { artifact_id, filename, mime_type, byte_length, sha256, frozen_bytes }
FillIntent     { snapshot_id, operations[], artifact_metadata? }
Approval       { version, approval_id, intent_hash, session_id, tab_id, document_id,
                 effective_url, step_fingerprint, expires_at, state }
```

The coordinator creates session, field and snapshot IDs after inspecting the real
browser. `field_id` resolves to a unique, visible, enabled control and captures its
relevant type/name/options and frame identity. It is not an arbitrary selector supplied
by the dashboard or page. Initially support top-level frames and an explicit allowlist
of text, select, checkbox/radio and standard file inputs. Unsupported widgets or
cross-origin frames fail visibly and remain for manual completion.

Before preview, read the user-selected resume into bounded local immutable bytes;
compute the digest from those exact bytes. Display filename, size and digest along with
destination and fields. A changed selected file or destination invalidates approval.
Immediately before upload, recheck the selected source file's content against the
approved digest; upload the already-frozen bytes, never reopen a mutable path for the
actual upload. Playwright supports in-memory file payloads.
[Playwright file-upload API](https://playwright.dev/python/docs/input#upload-files)

Keep file bytes and sensitive field values in process memory for the shortest practical
session. Do not put raw bytes, candidate details, job text, auth tokens or approval
secrets in logs. Any future disk-backed staging needs restrictive permissions, explicit
retention and cleanup. A worker restart invalidates all in-memory approvals.

## 6. Discovery, cleanup and selection

### 6.1 Source routing

1. User starts discovery on configured Greenhouse/Lever boards or supplies a public
   URL. Configured boards are known-company feeds, not a general web search guarantee.
2. Parse URL into a typed `BoardRef` or `PostingRef`. Validate and safely encode board
   tokens and posting IDs; supported provider path patterns are explicit.
3. A `PostingRef` fetches/filters the exact provider ID. Never silently replace one
   selected posting with all jobs from its board. If one page exposes several postings,
   return a candidate list for explicit user selection.
4. Normalize known structured data and strip HTML into readable JD text. Preserve the
   original public URL and extraction method; do not invent missing fields.
5. If structured content is absent or incomplete, offer a bounded, single-page local
   Firecrawl scrape. If unavailable, blocked, or unsuccessful, allow manual JD paste.
6. Display title, company, location and source, then copy the selected cleaned JD into
   the existing editable Resume Studio field. Do not overwrite subsequent user edits
   during a refresh or generate automatically.

### 6.2 Deduplication

Strong identity is `(provider, board_id, posting_id)` or a provider-specific canonical
URL known to identify one requisition. Remove only known tracking parameters; keep
meaningful parameters such as `jobId`. Combine provenance for the same strong identity.
Do **not** merge solely because company, title and location match: label those as
possible duplicates and let the user choose. Source refreshes must never silently
replace an edited JD. Cover identical titles with distinct requisition IDs and URLs
whose query parameters distinguish jobs.

### 6.3 Firecrawl boundary

- Pick and pin a supported Firecrawl Local version during implementation. Disable
  cloud fallback and verify this with a network-denial test; current upstream documents
  `FIRECRAWL_CLOUD=off`, but behavior must be checked for the pinned version.
  [Firecrawl Local](https://github.com/firecrawl/firecrawl#firecrawl-local)
- Use scrape-only, one user-selected public URL; no automatic crawl, search, browser
  actions, signed-in browser access or cookie forwarding. Apply a timeout, response-size
  cap, concurrency limit and clear offline/blocked/empty error states.
- Localhost API binds locally and is not directly exposed to arbitrary pages. Verify
  destination restrictions **at the Firecrawl network boundary**, including redirects,
  DNS rebinding, subresources and proxy paths. The application's initial URL validation
  alone cannot enforce Firecrawl's later connections. Disable the fallback and offer
  manual paste if public-only egress cannot be demonstrated. Review upstream fixes for
  the pinned version, including its [proxy/SSRF report](https://github.com/firecrawl/firecrawl/issues/5942).
- Firecrawl Local and the full self-hosted server are different deployment choices;
  do not assume the full server is a single process or has authentication enabled.

## 7. Generation integration

The dashboard continues using the existing `/api/generate` behavior for direct paste.
For a selected job, resolve the chosen JD revision into the same input. Introduce a
small internal `GenerationProvider.generate(resume_text, edited_jd, options)` interface
returning a validated canonical result containing the existing resume, review,
coverage, status and target role. Providers:

- **Local graph (default):** call the current `FoundryResumeGenerator` / LangGraph.
- **Hosted agent (explicit configuration):** call the configured authenticated hosted
  Responses endpoint and adapt its response to the same result model. The hosted agent
  currently builds the same JD graph, but the Responses wire format is **not** the
  local FastAPI multipart format. Handle incomplete/error responses explicitly.

For a Foundry agent endpoint, use Microsoft Entra authentication and configured Azure
RBAC; do not assume the model API key is valid for an agent endpoint. For another
hosted service, use its explicitly configured authentication. Do not send credentials
to browser pages or the extension, and do not log them.
[Foundry agent endpoint authorization](https://learn.microsoft.com/en-us/azure/foundry/agents/concepts/agent-endpoint-authorization)

Use request timeout/cancellation and sanitized error messages; return the original
edited JD on retry. No automatic repeated generation after an uncertain result. Review
and resume downloads stay local; generation alone creates no fill approval.

## 8. Form preview, approval and fill

### 8.1 Lifecycle

```text
OPEN → INSPECTED → PREVIEWED → APPROVED → CONSUMED → FILLED
                      │           │           └────→ PARTIAL_FAILURE
                      └───────────┴───────────────→ INVALIDATED / EXPIRED
```

1. User chooses the application page. For Playwright, open the visible browser and
   let the user log in; navigate **before** creating a form snapshot. Observe the final
   destination after redirects. No fill occurs during discovery or inspection.
2. Inspect the actual current tab and form step. Build a proposal of supported fields;
   the user can edit or omit every proposed value. Do not infer answers to sensitive or
   unknown questions without the user's input.
3. Preview the **exact** operation list, file, URL and step. No approval for a
   different tab, destination, file contents, values or form state is transferable.
4. Explicit approval issues a short-lived, single-use token tied to a canonical hash
   of the snapshot and intent. The worker creates and stores the trusted values.
5. On execution, acquire the session lock and atomically verify and consume approval
   **before the first mutation**. Confirm actual tab, URL/origin, document generation,
   form-step fingerprint, controls, field values to set, artifact digest and expiry.
6. Revalidate page identity and remaining targets immediately before each mutation.
   Abort on navigation, changed options/controls, ambiguity, file mismatch or frame
   change. Return completed operations and a partial-failure state; retry requires a
   new inspection, preview and approval. Do not silently remap or skip controls.
   The step fingerprint covers stable form identity and control structure, not the
   values the approved operations themselves are expected to change. Track completed
   approved mutations separately; a change to any remaining control's identity,
   availability or allowed options invalidates the remaining plan.
7. User navigates to a later step manually; that step gets a fresh snapshot and
   approval. User performs final Submit manually. Record a submission only after
   explicit user confirmation; a successful fill is not a submitted application.

Use an in-memory registry with expiry and a random per-launch key in the first
single-user release. Hashes/HMAC alone do not prevent replay: maintain consumed IDs
and atomically transition state. Two concurrent executions of one approval must yield
at most one consumer. If durable approval is later needed, use an atomic SQLite
conditional update and maintain the same session/expiry rules; do not reuse the
resume-export approval record as a form-fill authorization.

### 8.2 Precise no-submit boundary

The worker and extension expose no click-Submit, press-Enter, `form.submit`, arbitrary
JavaScript or generic browser-command operation. They do not automatically move to
the next step. However, third-party page code can itself react to a field change or
send a request; a fill-only API cannot guarantee that a site will never submit or
perform another side effect. Detect navigation/submission signals, stop on unexpected
changes and show the outcome as uncertain. Only enable automated fill for tested form
types; unsupported or reactive forms fall back to manual entry. Synthetic tests prove
what **our worker** does, not the behavior of every third-party website.

## 9. Existing-tab extension — phase 3

- User explicitly invokes **Use this posting** or **Use this form** for the active tab.
  Prefer `activeTab` and narrowly scoped `scripting` access rather than `<all_urls>`.
  Revoke/invalidate on navigation, tab replacement, closure or permission loss.
  [Chrome activeTab](https://developer.chrome.com/docs/extensions/develop/concepts/activeTab)
- A Manifest V3 service worker validates sender tab/frame/document and forwards only
  versioned, allowlisted messages through a native-messaging host whose manifest
  allowlists the installed extension IDs. Validate sender origin; page scripts cannot
  invoke privileged worker commands by posting arbitrary messages.
  [Chrome native messaging](https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging)
- Pair the extension tab to the local worker session. Bind approval to that tab and
  document, not merely its URL. Design for service-worker suspension and reconnect;
  reconnect must not revive stale approvals. Chrome and Edge registration/install
  details are part of the phase-3 implementation, not assumed already available.
- Do not assume a content script can upload a local file path. Prototype approved
  byte transfer, browser size limits and standard input behavior on synthetic forms.
  Native messaging has message-size limits, so use bounded chunks if needed. If an
  upload control cannot be supported reliably, stop and let the user attach the file
  manually; never transmit an arbitrary local path or broaden the extension protocol.

## 10. Proposed local API

All mutating routes require the local session/CSRF protections in section 4.2. IDs are
opaque; requests and errors must not echo secrets or local paths. These are draft
contracts, not existing routes.

| Route | Request / result |
| --- | --- |
| `POST /api/jobs/discover` | Configured source IDs and limits → candidate list plus per-source warnings. |
| `POST /api/jobs/import` | One public URL → one candidate or explicit list requiring selection. |
| `PUT /api/jobs/{id}/draft` | Edited JD + expected revision → new revision/hash; `409` on conflict. |
| `POST /api/generate` | Existing resume + edited JD contract; selected-job adapter supplies exact revision. |
| `POST /api/fill-sessions` | User-selected destination/mode → local browser session and inspected snapshot. |
| `POST /api/fill-sessions/{id}/preview` | Field choices + locally selected artifact → exact preview and intent ID. |
| `POST /api/fill-sessions/{id}/approve` | Explicit approval of preview → short-lived single-use authorization. |
| `POST /api/fill-sessions/{id}/execute` | Approval ID → fill result or explicit stale/partial failure. |
| `DELETE /api/fill-sessions/{id}` | Cancel and clear session material. |

`401/403` means no local session authorization, `409` means stale state requiring a new
preview, `413` means size limit, `422` means unsupported/invalid input, and `502/504`
means an upstream service failed/timed out. Partial multi-source failures return the
successful candidates plus per-source warnings, not a fabricated success for the failed
source. No endpoint performs final submission.

## 11. Verification plan

### Phase 1 — import and generation

- Exact Greenhouse/Lever posting versus board URL; nonexistent posting; structured page
  with multiple results; duplicate ID versus same title/location with different IDs;
  meaningful query parameters; source failure does not discard successful results.
- Firecrawl offline, blocked URL, redirect/private target, DNS/proxy/subresource guard,
  timeout, oversized response and cloud fallback disabled. Manual paste still works.
- User edit remains intact; generation receives precisely the selected edited JD and
  authorized resume. Test both provider adapters with synthetic data and mocked
  authentication/timeout/error/incomplete responses. No source-evidence gate is added.

### Phase 2 — dedicated Playwright

Use a local synthetic site and real browser automation where available, not only a fake
driver. Cover successful preview/fill, exact uploaded bytes, changed file at same path,
redirect/reload, different tab, changed step/DOM/options, duplicate target, expired,
tampered and replayed approvals, concurrent consumption, partial failure, and manual
next/submit. Assert our worker never calls submit, click-Submit or Enter. Add a reactive
form fixture that submits on change and verify the app stops/reports uncertainty rather
than claiming universal prevention.

### Phase 3 — existing tab

Use synthetic pages and extension integration tests for explicit tab selection,
unauthorized sender, expired pairing, same URL in another tab, navigation/document
replacement, worker restart, extension suspension, cross-origin iframe, approved file
bytes/chunks and unsupported upload fallback. Verify neither mode triggers final Submit.

Run the existing full regression suite after each phase. Keep tests and fixtures
synthetic; never commit user resumes, job applications, tokens or approval secrets.

## 12. Delivery checkpoints and unresolved implementation choices

1. **Job import + Studio:** exact import/dedup → editable JD → local and hosted adapter
   contract → tests. No browser fill in this checkpoint.
2. **Approved Playwright fill:** local-worker authorization → snapshot/preview →
   one-use approval → real synthetic-form tests → partial failure handling.
3. **Existing-tab mode:** installable extension + native-host pairing → tab-bound
   snapshot/fill → upload capability spike/fallback → extension integration tests.

Resolve during the relevant checkpoint: pinned Firecrawl version and egress isolation;
specific supported ATS/form adapters; hosted endpoint and Entra/RBAC configuration;
Chrome/Edge installation/signing and native-host registration; and which file-upload
widgets can be supported. Until verified, report these as unsupported rather than
silently weakening the approval or privacy model.
