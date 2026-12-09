# VEXLO desktop redesign

**High-level design (HLD) · Tauri implementation in progress**

Open VEXLO and the **Interview** tab is selected. Below the header there is an empty surface. Choose **Resume** to tailor a resume. Choose **Settings** to change how VEXLO looks or behaves. This replaces the current capture-test dashboard as the app's front door.

**Product decision.** This tabbed release intentionally supersedes the earlier node-canvas, menu and status-bar concept. Interview remains empty, and capture state is shown in Settings rather than on the launch view. Settings reports the OS state, not what another participant sees. Verify the exact sharing mode in a live test before relying on protection; the global protection shortcut can change that state from another tab.

**Reading order for a new developer**

1. Read this page to understand what the user sees and which process does the work.
2. Open the [visual storyboard](screens.svg) to see the three screens together. Its sample copy and scores are illustrative.
3. Follow the [low-level design and build guide](LLD.md) for the contracts, states, implementation order and acceptance checks.

![Three VEXLO screen studies showing a blank Interview surface, Resume with a document proof, and Settings with appearance and keyboard controls](screens.svg)

## 1. What a successful session looks like

Imagine a user preparing for a systems engineer opening. They start on Interview and choose Resume. They pick a source file and paste the job description. Beside **Generate resume**, they see that the two inputs will be sent to OpenAI. They choose Generate once. While waiting, they can switch to Settings, change the text color, and come back to the same run. A readable draft appears with its technical review. They choose **Save DOCX**, select a local destination and leave with a file. Nothing is submitted to an employer.

The first desktop version supports this complete path. Job discovery, the application tracker, browser filling, preference datasets, hosted endpoints and live interview assistance stay in their existing surfaces or outside this release. There is no microphone, meeting capture or interview assistant on the empty tab.

## 2. The three screens

| Tab | Main surface | Interaction |
| --- | --- | --- |
| **Interview** · launch default | An empty canvas below the shared header. No heading, onboarding, status strip, test pattern, illustration or controls in its panel. | Tab navigation and the existing window collapse action remain in the header. Returning here during generation reveals no resume information. |
| **Resume** | On a wide window, a narrow input column sits beside a larger document preview. Before generation the right side reads "Your draft will appear here." After generation it contains the actual draft. | Choose file or paste text, enter JD, generate, read the review, choose a format, save locally. One prominent action per state. |
| **Settings** | A settings sheet with **Appearance**, **Keyboard shortcuts** and **Window & capture** sections. The old capture pattern lives inside a closed "Test screen sharing" disclosure. | Change light/dark and text color, adjust session text size, record shortcuts, see fixed shortcuts, test protection. Settings apply across tabs. The restore icon still appears only while collapsed. |

The shell owns the VEXLO icon, wordmark, three-tab navigation and collapse button. Remove Workflow/Edit/Help anchors and the permanent diagnostics footer from this design. Use inline status where the action happens. Tab changes retain a draft in memory. A fresh app launch always starts on Interview.

## 3. Art direction

**The main visual is the document.** Set the input labels on a clean baseline, align the preview title with the form title, and give the paper a generous inner margin. A short violet line connects the selected tab to the page. The vexlo mark provides the one recognisable motion motif. The result should still look finished in a motionless screenshot.

| Element | Design decision |
| --- | --- |
| Color and material | True black canvas in Dark and warm off-white in Light. Use one tonal step for a panel and one hairline at its boundary. In Dark, show the proof on a slightly lighter neutral reading surface. In Light, use white paper with a quiet edge shadow. Keep violet for selection, focus and the main action. |
| Type | Large sentence-case screen titles, smaller semibold section names, regular text for instructions and the document. Preserve the four ink choices. Derive a legible variant of each ink on each surface. Export retains the existing resume design. |
| Composition | Give the document more width than the form. Group related fields with spacing and alignment. Reserve a panel border for the document and for inputs that accept edits. Use the supplied vexlo artwork at its original proportions. |
| Feedback | Selection moves the tab indicator. Choosing a file turns the empty source field into a compact file row. A pending run animates a single vexlo near "Generating resume". Receiving a result brings the paper and its actions into view together. |
| Restraint | No perpetual background motion, animated counters, glowing card outlines, decorative charts, or simulated agent activity. Interview is still, including while a run continues elsewhere. |

The [LLD](LLD.md) specifies sizes, timing, keyboard behavior and reduced motion. It also separates a reading preview from the exported PDF's actual pagination.

## 4. System diagram

```mermaid
flowchart LR
    U[User] --> Shell[VEXLO main window]
    Shell --> I[Interview · empty]
    Shell --> R[Resume]
    Shell --> S[Settings]
    R --> P[Narrow Tauri commands]
    S --> P
    P --> M[Tauri Rust core]
    M -->|preferences and hotkeys| OS[Local desktop]
    M -->|open and save dialogs| Disk[User-selected local files]
    M -->|fixed API calls on loopback| API[Local Python Resume Studio]
    API --> G[Existing JD LangGraph]
    G -->|authorized resume and JD| AI[OpenAI API]
    API --> E[Existing local document exporters]
    E -->|file bytes via Studio| M
```

**How to read this.** Tauri displays a local webview and exposes a narrow set of Rust commands through window-scoped capabilities and command-side checks. The Rust core, not the webview, owns file selection, the fixed loopback connection to Studio and saving. *Loopback* reaches only this computer. Python owns the model credentials and generation. The floating icon has no resume capabilities.

**Framework check.** Both test apps initially showed a black rectangle after protected hide/show, even with Windows affinity `0x11`. The user confirmed that the Electron opaque-layered-window change passed its capture check. The Tauri test needed an additional Windows style-change hook to preserve the layered style through hide/show; the user confirmed that the updated test passed the requested Snipping Tool check. The failed off-screen move was not adopted. This release now targets Tauri, with the Electron prototype retained as a reference. Capture exclusion remains unverified in the intended video-call sharing mode and must not be advertised as reliable until that mode passes a live check.

**First-release deployment decision.** Connect to the user's already-running local Studio at `http://127.0.0.1:8765`. Tauri does not launch Python or choose a server by scanning ports. Studio is token-free: no access code, session cookie or CSRF token is required by desktop, browser Studio or the extension. The server still binds to loopback and checks the exact local Host and Origin on requests. If Studio is stopped, Resume preserves the form and explains how to start it; Interview, Settings and collapse still work. A packaged one-click Python runtime is a separate delivery decision.

**Trust boundary.** This design is for a trusted, single-user PC. Loopback and Host/Origin checks reduce remote and cross-site browser access, but are not authentication: another local process can call Studio, interact with data its endpoints expose and potentially incur OpenAI charges. A loopback address also cannot authenticate the identity of a process occupying that port. Do not deploy this token-free connection on a shared or untrusted host. The OpenAI provider key and the separate human approvals for browser filling and application submission remain required. A future self-contained distribution should own and authenticate its backend before sending private inputs.

## 5. One generation, end to end

```mermaid
sequenceDiagram
    actor User
    participant R as Resume panel
    participant M as Tauri Rust core
    participant S as Local Studio
    participant G as JD graph and model
    User->>R: Choose source and enter job description
    User->>R: Generate resume
    R->>M: Submit one authorized input revision
    M->>S: POST /api/generate with operation ID
    S->>G: Analyze job, critique story, draft and review
    loop While existing review policy requests a rewrite
      G->>G: Rewrite and review again
    end
    G-->>S: Final draft plus review outcome
    S-->>M: Markdown, plain text, review and filename stem
    M-->>R: Displayable result and local result ID
    User->>R: Choose Save and format
    R->>M: Save this result ID
    M->>User: Native save dialog
    M->>S: POST /api/download/{format}
    S-->>M: Rendered file bytes
    M-->>User: Write to chosen destination
```

**Two distinct user decisions.** Generate authorizes sending the displayed inputs to the configured OpenAI workflow. Save authorizes writing one file. Neither grants permission to fill a browser form or submit an application. Review findings accompany the draft and do not introduce a new evidence gate or change the writer's policy.

## 6. Reuse map

| Repository evidence today | Design consequence |
| --- | --- |
| [Electron desktop prototype](../../apps/capture-protection-test/) separates native actions from page events, and the [Tauri visibility test](../../apps/tauri-visibility-test/) verifies the Windows capture hook. | Reimplement those behaviors in the [Tauri app](../../apps/vexlo-tauri/) using narrow Rust commands; retain the prototypes as regression references. |
| [Appearance](../../apps/capture-protection-test/appearance.js), [shortcuts](../../apps/capture-protection-test/shortcuts.js) and [collapse](../../apps/capture-protection-test/collapse.js) work independently of the diagnostic layout. | Relocate their controls to Settings. Keep saved bindings, recording rollback, icon restore, drag and movement behavior. |
| [Dashboard routes](../../src/job_apply/dashboard.py), [local request guard](../../src/job_apply/local_session.py) and [operation replay](../../src/job_apply/generation_ops.py) define the local service contract. | Use the token-free Studio contract with loopback binding and Host/Origin checks. No iframe, new public server, provider SDK in the Tauri webview or new database. |
| [JD graph](../../src/job_apply/jd_resume.py), [model binding](../../src/job_apply/openai_model.py) and [exporters](../../src/job_apply/documents.py) own resume behavior. | Keep the current writer, Tech God review loop, local file formatting and filename convention. The Studio security routes change; the graph and prompts do not. |

## 7. Release criteria

- Starting with Studio stopped shows an empty Interview panel immediately. Entering Settings does not contact Studio.
- Studio, browser and extension generation/export do not request a Studio access code, cookie or CSRF token. A stopped Studio shows a connection explanation without a generation request.
- A synthetic source and JD can be generated, reviewed and saved in all three formats from Resume. Switching tabs and collapsing during a run do not duplicate the request.
- Appearance and shortcut configuration are reachable only through Settings. Existing shortcuts still execute in their documented contexts.
- With protection on, a live test in the intended screen-sharing mode shows neither app content nor a black rectangle after collapse and restore. OS affinity readback alone does not satisfy this gate.
- At 620 Ã— 480 the active panel scrolls, labels wrap, and every action is keyboard reachable. At desktop size the document and inputs can be viewed side by side. Both themes and reduced motion pass the visual checks in the LLD.
- No app-owned log, analytics event, screenshot fixture or new preference file contains real resume text, JD text, provider keys or output filenames. Automated tests use synthetic material and a fake generator.
