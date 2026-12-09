# VEXLO desktop implementation guide

**Low-level design (LLD) · Tauri implementation in progress**

Start with the [HLD](README.md) and the [screen studies](screens.svg). A *tab* changes the visible panel inside the existing window. A *run* is one user-authorized attempt to generate a resume. A *result* is the particular draft that came back from that run. Keeping those three things separate lets the user change tabs without losing work or paying for another run.

## 1. Build the shell first

Use static HTML, CSS and JavaScript. All three panels live in the Tauri main webview under a local-only content security policy. The bubble remains a separate window with its own page. Use semantic HTML and CSS transitions or the Web Animations API. This design requires no new UI framework, remote font service or animation dependency.

| File in the Tauri desktop app | Responsibility after implementation |
| --- | --- |
| `ui/index.html` and `ui/style.css` | Shared header and three tab panels, responsive styles, theme tokens and motion. Interview is empty by default. |
| `ui/main.js` and `ui/resume.js` | Initialize tabs/settings once; own the form's presentation, focus and live announcements. Generation state persists across tab switches. |
| `src-tauri/src/main.rs` and `src-tauri/capabilities/` | Register narrow Rust commands and window-scoped permissions. Keep generic filesystem, shell and HTTP primitives unavailable to the webview. |
| `src-tauri/src/studio.rs` | Fixed-origin local Studio adapter. Own operation IDs, immutable inputs, one active run, export source, dialogs and local save. |
| `src-tauri/src/capture.rs`, `windows.rs`, `settings.rs` and `ui/bubble.*` | Retain protection, appearance, shortcuts, collapse and restore behavior without exposing Resume commands to the bubble. |

The [Electron prototype](../../apps/capture-protection-test/) supplies behavioral reference, and the [Tauri visibility test](../../apps/tauri-visibility-test/) supplies the Windows capture-hook baseline. Preserve a bundled local webview, strict CSP, scoped capabilities and command-side caller checks. Do not load the Python dashboard HTML into the app webview. Studio's local request guard keeps `X-Frame-Options: DENY`.

### Navigation and Settings

Use `role="tablist"` with buttons named Interview, Resume and Settings in that order. Give each a stable `aria-controls` target and each panel `role="tabpanel"` with `aria-labelledby`. Activate Interview once on startup. Inactive panels use `hidden` and contain no reachable focus targets. Interview's panel has no children. The shell can make the panel focusable without adding visible content.

Use roving tab focus. Plain Left/Right within the tablist selects the adjacent tab, Home/End selects the first/last and Tab enters the active panel or next control. Listen only on the tablist. Keep Ctrl+Shift+Arrow reserved for existing Windows movement. On tab switches keep focus on the selected tab. Background completion must never select Resume or display private content over Interview.

| Settings row | Behavior and lifetime |
| --- | --- |
| Display mode and text color | Light/Dark plus Neutral, Blue, Green and Warm. Reflect the actual stored values on load and on changes. Reuse `appearance.json` and the current broadcast to the bubble. |
| Text size | Smaller and Larger buttons use the same adjustment as focused Ctrl+Shift+Minus/Equal. Show the current value. Keep 14â€“16 px root size, one-pixel steps and session-only lifetime. Disable each button at its limit. |
| Editable Windows shortcuts | Show/hide, protection and collapse. Preserve the current saved bindings and defaults (Ctrl+Alt+Shift+H/P/C). Click to record, press a valid combination, Save to apply. Escape, blur or leaving Settings cancels recording and restores global registrations. Restore before hiding the panel because changing tabs need not blur the native window. Keep unsaved edits visibly distinct from active bindings. |
| Fixed shortcuts | List Ctrl+Shift+Arrows for desktop movement in 24-pixel steps and the focused text-size keys. Explain that registered movement keys override matching text selection in other Windows apps. Label fixed keys as read-only. On unsupported platforms show their availability accurately. |
| Window and capture | Preserve the current switch, OS-reported state and manual share test inside a disclosure. Capture starts off. The collapse button stays accessible in the shared header. Click the icon to restore or drag to move it. Collapsing or hiding the app does not cancel generation. An OS affinity value alone is not a visual pass: after protected collapse/restore, confirm the intended share shows neither app content nor a black rectangle. |

Tab navigation never rewrites a preference. Reuse existing validation, registration-conflict reporting and rollback. Show a save failure beside its setting. Restore keyboard focus to the recording button after cancellation unless the user has just selected another tab.

## 2. Screen and motion specification

### Layout and material

| Token or constraint | Dark / desktop specification | Adaptation |
| --- | --- | --- |
| Surface | Canvas `#000000`, chrome `#141418`, controls `#202026`, document `#18181D`, primary ink `#F5F5F7`, muted ink `#B5B3BD`. | Light uses `#FAFAF8` canvas, `#FFFFFF` paper, `#17171B` primary and `#56565F` secondary. |
| Accent | `#8B5CF6` with near-black action text. One accent rule or 2 px outline identifies selection or keyboard focus. | Light uses `#7C3AED` with white action text. Selected controls also have a check, position change or explicit label. |
| Type | Space Grotesk bold for titles if available locally, then Bahnschrift. Inter then Segoe UI for body. Default root 16 px. Screen titles 2 rem, section titles 1.25 rem, body 1 rem, helper text 0.875 rem with line-height 1.5. | Root scaling must also affect input, button and review text. Use wrapping and natural heights. Never load fonts or artwork from the network. |
| Spacing | 4 / 8 / 12 / 16 / 24 / 32 / 48 px scale. A 64 px header holds the supplied mark, navigation and collapse. Content max width 1400 px, centered, with 32 px gutters. Document reading measure about 65â€“75 characters. | Below 700 px use 16 px gutters and a second header row if necessary. Give tab labels priority over the wordmark. |
| Form and paper | At â‰¥1024 CSS px use approx. 35% input, 65% preview with a 24 px gutter. A 12 px panel radius and one quiet border give the paper an edge. Full preview paragraphs wrap. | Below 1024 px stack input, result heading, preview, review and export. Use one scroll region inside the active panel. Give overflowing JDs a native resizable or scrollable textarea. |
| Accessibility | At least 4.5:1 normal text contrast, 3:1 for large text. Check both themes and all ink choices on the actual surface. Target 44 px for primary interactive controls. | Verify at 620 Ã— 480, 1024 Ã— 768, 1280 Ã— 720, 1360 Ã— 900 and at 200% zoom. Vertical scrolling is expected. No horizontal page scrolling or truncated shortcuts. |

**Resume before a run.** Use the heading "Resume", one sentence of help, a labeled source control with **Choose file** and **Paste text** alternatives, and a labeled multiline JD field. Show the chosen file's basename, size and Replace action. Keep the full path private. Immediately above **Generate resume** place "Your resume and job description will be sent to OpenAI for this run." File selection, paste, tab entry and animation never trigger generation.

**Resume after a run.** The right side becomes a reading proof with a quiet paper margin. Render returned plain text with preserved line breaks, or render a small allowlist of Markdown elements as text nodes. Treat model output as untrusted. Never use raw HTML, activate remote images or auto-open links. Show target role, technical score out of 100, requirement coverage as a separate percentage, verdict, revision count and understandable stop reason. Expand review findings, missing/partial requirements and core gaps on demand. A "revise" verdict can coexist with a usable draft. Do not manufacture a pass, an interview probability or a new export gate.

Offer a format selector (default DOCX) and one **Save DOCX/PDF/TXT** button. Saving locally does not change the draft. Use the backend's document exporters and filename stem for all formats. App font size, theme and page width affect the reading proof only. The saved PDF is the reference for pagination.

### Motion storyboard

| User action | Timing and choreography | Reduced motion / interruption |
| --- | --- | --- |
| Select a tab | Selected underline translates from old tab to new over 180 ms. New panel content fades in over 140 ms while rising 4 px. Ease out with `cubic-bezier(.22,1,.36,1)`. | Switch immediately. Apply selected state, accessible names and focus synchronously in all modes. Cancel earlier transitions on rapid navigation. |
| Select a source | Filename row fades in over 150 ms. Border briefly takes the violet focus color. Keep Replace in a stable location. | Update row instantly. A polite message reads the basename only after user selection. |
| Generate | Set a single pending label immediately. After 200 ms, fade in a small vexlo near the label, rotating once every 6 s. All other surfaces stay still. | Static vexlo and the same "Generating resume" label. Pause animation on hidden tabs, collapsed window and hidden document. Resume only if still pending. |
| Receive a draft | Bring the paper from 6 px below with opacity 0â†’1 in 220 ms. Reveal its review summary 50 ms later. Never stagger individual words or bullets. | Present the complete text immediately. Announce completion once. Do not steal focus from another tab or reset scroll while reading. |
| Record or save | Recording uses a steady 2 px focus ring and "Press your keys". Saving swaps the action label in place. On success show "Saved" with a check for 1.5 s. | Same text and keyboard behavior. Errors stay until addressed. Do not rely on a timed toast to report failure. |

Animate opacity and transforms on an isolated element. Avoid animating blur, page size or all document lines. Pending state has no percentage or per-agent announcements because Studio returns a single final response. Performance review uses the same synthetic long document on a reference laptop. Record a tab switch and result reveal, aim for 60 Hz, and investigate frames longer than 32 ms or any animation continuing in the background.

## 3. Connect to Studio

For the repository-based release, start the installed `job-apply-dashboard` command from the project environment, using the existing [setup instructions](../../README.md). Bind to the existing loopback address. Python reads its configured model and key. VEXLO must never ask the user to paste a provider key into the app.

**Token-free local connection.** On entering Resume, Tauri's Rust core may send `GET /` to the fixed Studio origin to check availability. Studio issues no access code, session cookie or CSRF token; desktop, browser Studio and the extension call the local API without a handshake. The server still binds to `127.0.0.1` and validates the exact local Host and Origin on mutating requests. These checks are not credentials: another local process can forge headers and call Studio, including paid generation. This release is limited to a trusted single-user PC. The provider API key and browser-fill/application approval boundaries remain separate.

Tauri's Rust POSTs set the exact loopback Origin; browser POSTs supply their same-origin Origin normally. No client sends a Studio cookie, access code or CSRF header. Disable redirects and reject any unexpected origin or response type. Use only the three route shapes below. Never accept an arbitrary host, route, filename path or request headers from the webview.

| Method and route | Request | Successful response |
| --- | --- | --- |
| `GET /` | No credentials | Local Studio page; use only as a readiness check with fixed origin, no redirects and an expected HTML content type. |
| `POST /api/generate` | Multipart form. Exactly one of `resume_text` and `resume_file` in desktop UI, plus `job_description` and a UUID `operation_id`. Leave optional diagnostics off. | `GenerationResponse` with `result`, `source`, `plain_text`, `download_stem`. This design consumes the default JD-led result. |
| `POST /api/download/{format}` | JSON `{markdown, download_stem}` using the retained result. Allow only `docx`, `pdf`, `txt`. | File bytes and suggested filename. Check format, content type and successful status before saving. |

Without a session owner, Studio uses one process-local owner for job selections and operation replay. UUID operation IDs and payload fingerprints still prevent accidental duplicate runs, but they do not authenticate or isolate local clients. Do not expose this service beyond loopback or use it on a shared PC.

**Validation shared with the current API.** The trimmed JD and extracted or pasted resume each need 40â€“100,000 characters. Allowed uploads are TXT, MD, DOCX and PDF, up to 5,000,000 bytes. Tauri checks size, extension, and pasted text locally. Studio extracts file text and makes the authoritative check. An image-only PDF can contain no readable text. Suggest DOCX or pasted text in that case. For the first release, the desktop JD is pasted text. The existing browser Studio continues to support imported postings and revisions.

### Narrow Tauri command bridge

| Main-window operation | What it returns or does |
| --- | --- |
| `connect_studio()` | Return `ready`, `offline`, `incompatible` or a safe error. No Studio token, cookie or code handling. |
| `pick_source()` | Native open dialog. Validate and read at most the allowed bytes, hold one snapshot in Rust memory, return `{file_id, basename, size}` or `cancelled`. Cancellation keeps the old source. No arbitrary webview path reads. |
| `generate_resume({source, job_description})` | Source is `{file_id}` or `{text}`. Rust validates, creates a run and locks its input snapshot before dispatch. Return a run view with `state`, fresh `result_id`, target role, plain text, review, coverage, gaps and revisions when ready. Show the actual backend status as `stop_reason` only when meaningful; do not invent one. |
| `recover_run()` | Only on explicit user action and within the replay window. Reuse the immutable input snapshot and operation ID. Warn that a Studio restart can erase its process-local cache and make replay a new paid run. Never substitute a fresh operation silently. |
| `discard_run({confirm})` | Only in `Uncertain`, after explicit confirmation that the original request may have run and been billed. Forget the operation ID and immutable run snapshot, retain the editable source and JD, and return to `Editing`. This does not cancel Studio work. |
| `save_result({result_id, format})` | Validate current result, allowlist format and use a native save dialog. Rust supplies the sanitized backend stem plus the chosen extension and handles overwrite confirmation. Return `saved`, `cancelled` or a safe error. Never let document text choose a directory. |
| `invalidate_result()` and `clear_draft()` | On an edit after success, drop the old result without dropping the selected file. Clear Draft also forgets source bytes. Neither can interrupt a running, uncertain or saving operation. |
| `run_status()` and `confirm_close()` | Restore the in-memory run view after tab changes; close during Running or Uncertain only after a separate explicit confirmation. Saving defers close until it completes or cancels. |

Limit Resume commands to the bundled main window with capability and command-side checks; the CSP disallows subframes. Reject the bubble, stale window, malformed payload and unknown result/file IDs. For export, freeze the exact selected result before showing the save dialog; the reviewer verdict is not a save gate. Write only a successful export, using a temporary file in the chosen directory and rename on success so failure preserves an existing destination. Clean up partial files on normal errors and cancellation. A forced OS termination may leave a temporary file, but must not replace the destination with a partial export. Never send a file path or bytes to a model during export.

## 4. Run ownership and recovery

```mermaid
stateDiagram-v2
    [*] --> Editing
    Editing --> Running: Generate with valid inputs and reachable Studio
    Running --> Ready: Receive valid draft
    Running --> Editing: Inputs rejected before generation
    Running --> Stopped: Studio returns terminal failure
    Running --> Uncertain: Transport lost after dispatch
    Uncertain --> Running: Explicit replay of same operation
    Uncertain --> Editing: Confirm discard of prior operation
    Stopped --> Editing: User chooses another attempt
    Ready --> Saving: Choose result and format
    Saving --> Ready: Saved or cancelled or export failed
    Ready --> Editing: Change inputs or clear draft
```

Tab selection is independent of this state machine. Moving, collapsing and restoring a window also leave the run alone. Never bind the model request to a component's mount/unmount lifecycle.

1. **Before dispatch**, reject invalid form data, snapshot input bytes and JD, and allocate an operation UUID. Disable changes to this run's inputs while pending. Keep navigation usable. Reject a second Generate even if it arrives through a second event.
2. **During the request**, Rust holds the operation and the webview holds a pending view. Studio runs analysis â†’ story critique â†’ writer â†’ Tech God review, then may cycle back to the writer. The graph owns its stop rules, including the existing four-rewrite cap. Desktop does not run a second review loop.
3. **On success**, store exact Markdown and sanitized filename stem in main under a fresh result ID. Render a projection of the response. Handle missing optional fields without substituting zeros. A transport success can carry `revision_limit_reached`, `review_stalled` or `score_threshold_reached`. Show both that reason and the review verdict.
4. **On edit after success**, invalidate the old result and disable its Save action before enabling a new generation. Picking a replacement source changes the input revision only after selection succeeds. Never display an old score against a new JD.
5. **On a lost response**, keep the operation ID and immutable inputs. Studio keys replay by its process-local owner, operation ID and payload fingerprint. Its default total deadline is 180 s and it retains terminal outcomes for 600 s in the running process. Do not hardcode a 180 s desktop timeout; wait for Studio's terminal response unless the transport fails. A received non-2xx HTTP response is a known outcome for this attempt, not `Uncertain`; a capacity 503 can arrive before generation starts and without a stopped header. Reserve `Uncertain` for transport loss after dispatch with no response. Never replay automatically. Bound explicit recovery conservatively to 600 s from original dispatch with timing margin. A known restart or elapsed window disables recovery and requires an explicit new, potentially paid attempt. A server deadline near 600 s can leave no desktop replay time after a lost response; show the uncertain outcome rather than promising recovery. An undetected restart can erase the cache, so the Recover action must warn that replay could run and bill again.
6. **On close during generation or an uncertain outcome**, explain that closing cannot recall data already sent and loses desktop recovery state. Offer "Keep window open" or "Close window"; an actual close discards desktop memory and credentials. During `Saving`, defer close or quit until the save succeeds, fails or its native dialog is cancelled, then allow the user to close. Clean temporary files on normal failures; forced termination cannot guarantee cleanup. The bubble has no access to this state.

| What happened | User-facing response and next action |
| --- | --- |
| Studio was never reachable | "Start local Resume Studio and reconnect." Show the project launch command. Keep the user's inputs. Do not send any generation request. |
| 400 or 403 | A rejected Host or Origin is a connection configuration problem. Keep inputs, show the fixed loopback address and do not bypass the request guard. Reconnect only on user action. |
| 401 | This desktop is talking to an older or incompatible locked Studio. Keep inputs and ask the user to start the token-free local version; do not request a code. |
| 413 or 422 | Show the file-size, format, unreadable file or minimum-length correction beside the relevant field. Keep all other fields. |
| 409 | Operation ID reused with changed input. Stop recovery. Return to editing and require a new Generate action. |
| 502 / 503 / 504 | Show the HTTP status and Studio's bounded, escaped safe `detail`; do not infer a precise model, billing, capacity or invalid-output category from the status or parse its prose. The current API has no stable machine-readable error code. A received response ends this attempt, including a headerless preflight 503; `X-Studio-Generation-Status: stopped` is additional context, not a prerequisite. Offer an explicit new attempt after correction. A transport loss has unknown outcome. More detailed categories require a separately tested server error-code contract. |
| Save dialog cancelled, disk full or exporter failed | Keep the ready result. Cancel is neutral. On error offer Save again or a different destination without running the model. |

Never log raw service responses, multipart bodies, preview text, filenames, provider keys or approval secrets. If instrumentation is needed, record a local category, elapsed time and status only. Existing application approval, export formatting and local browser submission boundaries are unchanged.

## 5. A junior developer's build order

Land one independently reviewable slice at a time. Use generated fixture text throughout development. A paid live generation is unnecessary for these checks.

| Slice | Work | Gate before moving on |
| --- | --- | --- |
| 1 · Shell | Build three panels, move the existing controls into Settings, keep Interview empty. Add keyboard tab navigation and recording cleanup when leaving Settings. | Launch with Studio stopped. Keyboard through all panels. Reload into Interview. Record, cancel and save a shortcut. New Tauri tests and existing Electron tests pass. |
| 2 · Resume UI with fixtures | Use a fake adapter with a delayed successful result, a revise result and a failed result. Add the responsive form, reading proof and motion. | New drafts need one deliberate Generate. Switch tabs and collapse mid-run. Return to the same result. All content remains keyboard reachable in both themes. |
| 3 · Real local connection | Implement the fixed-origin client, open dialog, validation and token-free Studio request guard. Compare payloads and response handling against the Python route definitions. | Exercise no-token generation/export, refused connection, wrong Host/Origin, wrong-origin redirect and duplicate Generate. No provider key in devtools or IPC payloads. |
| 4 · Review and export | Map the actual review fields and stop reasons. Wire three local exports, native save, cancel and error handling. | With an injected fake generator, open the saved DOCX and PDF and read TXT. Check a distinctive synthetic bullet and the suggested name/role/date. All three match the displayed draft. No second generation. |
| 5 · Recovery and polish | Exercise unknown outcomes, stale IDs, tab-switch races, window close, reduced motion and large text. Verify the bubble stays operational. | Pass the matrix below and record the actual OS, size, theme and outcomes using synthetic data. Never publish a real candidate screenshot. |

### Verification matrix

| Layer | Required checks |
| --- | --- |
| Renderer | Interview panel empty on every launch. No generation on mount, paste or file selection. Plain arrows navigate tabs, tab order skips hidden panels. One pointer or keyboard activation dispatches only once. Reduced motion and session font scale work in all tabs. |
| Native bridge | Only the main frame can invoke Resume calls. A cancelled file picker preserves the previous source. Unsupported file/format, oversize input, unknown or stale IDs, failed writes and changed destination are handled locally. An uncertain run can be discarded only after confirmation; close waits for an active save to finish or cancel. |
| Service contract | Run an actual local test instance built by `create_app(..., resume_generator=fake)` and use isolated test storage. Verify exact multipart names, no Studio cookies or CSRF headers, strict Host/Origin checks, 409 on payload mismatch and one fake model run for duplicate same-operation requests. Test terminal timeout, headerless preflight 503 and client disconnect as distinct outcomes. |
| Regression | Keep the [Tauri UI tests](../../apps/vexlo-tauri/ui/tests/), [Electron tests](../../apps/capture-protection-test/tests/), [Studio route tests](../../tests/test_browser_dashboard.py), [local request-guard tests](../../tests/test_local_session.py), [operation tests](../../tests/test_generation_ops.py) and [graph tests](../../tests/test_jd_resume.py) green. Browser Studio and the extension remain usable without a Studio access code, cookie or CSRF token. |
| Human visual pass | Inspect the sizes from section 2 with a long synthetic JD and two-page result. Try dark/light, four ink choices, text scaling, rapid tab changes and reduced motion. Watch an actual run transition with the fake backend. Check contrast, scroll, text selection, focus return and OS save cancellation. In the intended sharing app and mode, compare protection off, protection on before any transition, and protection on after hide/show and collapse/restore; no app content or black rectangle may appear. A screenshot-tool result or OS affinity alone does not satisfy this live-share gate. |

**Definition of done.** A junior developer can demonstrate the HLD walkthrough from start to saved file, repeat it offline with a fake model, explain which bytes leave the PC on Generate, and show that switching to Interview always reveals an empty panel. Completing this design document alone does not implement any of those changes.
