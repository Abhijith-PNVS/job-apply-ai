//! The main-window-only, token-free adapter for the local Resume Studio.

use std::{
    error::Error,
    io::{Read, Write},
    path::Path,
    sync::Mutex,
    time::{Duration, Instant},
};

use reqwest::{header, multipart, redirect, Client, Response, StatusCode};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use tauri::{Emitter, Manager, State, WebviewWindow, WindowEvent};
use tauri_plugin_dialog::DialogExt;
use uuid::Uuid;

const STUDIO: &str = "http://127.0.0.1:8765";
const MAX_FILE: u64 = 5_000_000;
const MAX_TEXT: usize = 100_000;
const MAX_JSON: usize = 4_000_000;
const MAX_EXPORT: usize = 25_000_000;
const EXPORT_TIMEOUT: Duration = Duration::from_secs(30);
// shortcut: leave 60 seconds of the 600-second process-local replay window as margin.
const RECOVERY_WINDOW: Duration = Duration::from_secs(540);

pub(crate) struct StudioState {
    client: Client,
    inner: Mutex<Inner>,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Phase {
    Editing,
    Running,
    Ready,
    Uncertain,
    Stopped,
    Saving,
}

impl Phase {
    fn as_str(self) -> &'static str {
        match self {
            Self::Editing => "editing",
            Self::Running => "running",
            Self::Ready => "ready",
            Self::Uncertain => "uncertain",
            Self::Stopped => "stopped",
            Self::Saving => "saving",
        }
    }
}

struct Inner {
    phase: Phase,
    source: Option<SelectedFile>,
    run: Option<Run>,
    result: Option<RetainedResult>,
    message: Option<String>,
    closing_allowed: bool,
}

impl Default for Inner {
    fn default() -> Self {
        Self {
            phase: Phase::Editing,
            source: None,
            run: None,
            result: None,
            message: None,
            closing_allowed: false,
        }
    }
}

struct SelectedFile {
    id: String,
    basename: String,
    bytes: Vec<u8>,
}

#[derive(Clone)]
enum ResumeInput {
    File { basename: String, bytes: Vec<u8> },
    Text(String),
}

#[derive(Clone)]
struct Run {
    operation_id: String,
    input: ResumeInput,
    job_description: String,
    started: Instant,
}

struct RetainedResult {
    view: ResultView,
    markdown: String,
    stem: String,
}

#[derive(Clone, Serialize)]
struct ResultView {
    result_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    target_role: Option<String>,
    plain_text: String,
    review: ReviewView,
    #[serde(skip_serializing_if = "Option::is_none")]
    coverage: Option<u8>,
    gaps: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    revisions: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    stop_reason: Option<String>,
}

#[derive(Clone, Serialize)]
struct ReviewView {
    #[serde(skip_serializing_if = "Option::is_none")]
    score: Option<u8>,
    #[serde(skip_serializing_if = "Option::is_none")]
    verdict: Option<String>,
    findings: Vec<String>,
    requirements: Vec<RequirementView>,
}

#[derive(Clone, Serialize)]
struct RequirementView {
    text: String,
    priority: String,
    coverage: String,
    reason: String,
}

#[derive(Serialize)]
pub(crate) struct RunView {
    state: &'static str,
    #[serde(skip_serializing_if = "Option::is_none")]
    message: Option<String>,
    can_recover: bool,
    #[serde(flatten, skip_serializing_if = "Option::is_none")]
    result: Option<ResultView>,
}

impl Inner {
    fn view(&self) -> RunView {
        RunView {
            state: self.phase.as_str(),
            message: self.message.clone(),
            can_recover: self.phase == Phase::Uncertain
                && self
                    .run
                    .as_ref()
                    .is_some_and(|run| run.started.elapsed() < RECOVERY_WINDOW),
            result: self.result.as_ref().map(|result| result.view.clone()),
        }
    }
}

#[derive(Debug, Serialize)]
pub(crate) struct CommandError {
    code: &'static str,
    message: &'static str,
}

impl CommandError {
    fn new(code: &'static str, message: &'static str) -> Self {
        Self { code, message }
    }
}

type CommandResult<T> = Result<T, CommandError>;

#[derive(Serialize)]
pub(crate) struct ConnectionView {
    status: &'static str,
    #[serde(skip_serializing_if = "Option::is_none")]
    message: Option<&'static str>,
}

#[derive(Serialize)]
#[serde(untagged)]
pub(crate) enum PickView {
    Cancelled {
        cancelled: bool,
    },
    Selected {
        file_id: String,
        basename: String,
        size: usize,
    },
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct SourceArg {
    file_id: Option<String>,
    text: Option<String>,
}

#[derive(Serialize)]
pub(crate) struct SaveView {
    status: &'static str,
}

pub fn setup_studio(app: &mut tauri::App) -> Result<(), Box<dyn Error>> {
    let client = Client::builder()
        .redirect(redirect::Policy::none())
        .no_proxy()
        .build()?;
    app.manage(StudioState {
        client,
        inner: Mutex::new(Inner::default()),
    });
    let main = app
        .get_webview_window("main")
        .ok_or_else(|| std::io::Error::other("VEXLO main window is missing"))?;
    let handle = app.handle().clone();
    main.on_window_event(move |event| {
        if let WindowEvent::CloseRequested { api, .. } = event {
            let state = handle.state::<StudioState>();
            let close_state = {
                let Ok(inner) = state.inner.lock() else {
                    api.prevent_close();
                    return;
                };
                if inner.closing_allowed {
                    return;
                }
                match inner.phase {
                    Phase::Running => Some("running"),
                    Phase::Uncertain => Some("uncertain"),
                    Phase::Saving => Some("saving"),
                    _ => None,
                }
            };
            if let Some(close_state) = close_state {
                api.prevent_close();
                if close_state != "saving" {
                    let _ = handle.emit_to(
                        "main",
                        "close-confirmation-requested",
                        serde_json::json!({ "state": close_state }),
                    );
                }
            }
        }
    });
    Ok(())
}

fn trusted_main(window: &WebviewWindow) -> CommandResult<()> {
    let url = window
        .url()
        .map_err(|_| CommandError::new("untrusted_window", "This action is unavailable here."))?;
    let bundled = (url.scheme() == "http" && url.host_str() == Some("tauri.localhost"))
        || (url.scheme() == "tauri" && url.host_str() == Some("localhost"));
    if window.label() != "main" || !bundled {
        return Err(CommandError::new(
            "untrusted_window",
            "This action is unavailable here.",
        ));
    }
    Ok(())
}

fn lock(state: &StudioState) -> CommandResult<std::sync::MutexGuard<'_, Inner>> {
    state
        .inner
        .lock()
        .map_err(|_| CommandError::new("internal", "Resume Studio state is unavailable."))
}

async fn ready(client: &Client) -> ConnectionView {
    let response = client
        .get(format!("{STUDIO}/"))
        .timeout(Duration::from_secs(3))
        .send()
        .await;
    match response {
        Err(_) => ConnectionView {
            status: "offline",
            message: Some("Start local Resume Studio and reconnect."),
        },
        Ok(response) if response.status() == StatusCode::UNAUTHORIZED => ConnectionView {
            status: "incompatible",
            message: Some("Start the token-free local version of Resume Studio."),
        },
        Ok(response)
            if response.status().is_success()
                && response.url().as_str() == format!("{STUDIO}/")
                && is_content_type(&response, "text/html") =>
        {
            ConnectionView {
                status: "ready",
                message: None,
            }
        }
        Ok(_) => ConnectionView {
            status: "error",
            message: Some("Resume Studio at 127.0.0.1:8765 returned an incompatible response."),
        },
    }
}

#[tauri::command]
pub(crate) async fn connect_studio(
    window: WebviewWindow,
    state: State<'_, StudioState>,
) -> CommandResult<ConnectionView> {
    trusted_main(&window)?;
    Ok(ready(&state.client).await)
}

#[tauri::command]
pub(crate) async fn pick_source(
    window: WebviewWindow,
    state: State<'_, StudioState>,
) -> CommandResult<PickView> {
    trusted_main(&window)?;
    {
        let inner = lock(&state)?;
        if matches!(
            inner.phase,
            Phase::Running | Phase::Uncertain | Phase::Saving
        ) {
            return Err(CommandError::new(
                "busy",
                "Finish or discard the current run first.",
            ));
        }
    }
    let selection = window
        .app_handle()
        .dialog()
        .file()
        .set_parent(&window)
        .add_filter("Resume", &["txt", "md", "docx", "pdf"])
        .blocking_pick_file();
    let Some(selection) = selection else {
        return Ok(PickView::Cancelled { cancelled: true });
    };
    let path = selection
        .into_path()
        .map_err(|_| CommandError::new("invalid_source", "Choose a local resume file."))?;
    let file = read_source(&path)?;
    let view = PickView::Selected {
        file_id: file.id.clone(),
        basename: file.basename.clone(),
        size: file.bytes.len(),
    };
    let mut inner = lock(&state)?;
    if matches!(
        inner.phase,
        Phase::Running | Phase::Uncertain | Phase::Saving
    ) {
        return Err(CommandError::new(
            "busy",
            "Finish or discard the current run first.",
        ));
    }
    inner.source = Some(file);
    inner.result = None;
    inner.run = None;
    inner.phase = Phase::Editing;
    inner.message = None;
    Ok(view)
}

fn read_source(path: &Path) -> CommandResult<SelectedFile> {
    let basename = path
        .file_name()
        .and_then(|name| name.to_str())
        .ok_or_else(|| CommandError::new("invalid_source", "Choose a local resume file."))?
        .to_owned();
    let supported = path
        .extension()
        .and_then(|ext| ext.to_str())
        .is_some_and(|ext| {
            matches!(
                ext.to_ascii_lowercase().as_str(),
                "txt" | "md" | "docx" | "pdf"
            )
        });
    if !supported {
        return Err(CommandError::new(
            "invalid_source",
            "Resume must be TXT, MD, DOCX, or PDF.",
        ));
    }
    let mut file = std::fs::File::open(path)
        .map_err(|_| CommandError::new("invalid_source", "Could not read the selected resume."))?;
    if file
        .metadata()
        .map_err(|_| CommandError::new("invalid_source", "Could not read the selected resume."))?
        .len()
        > MAX_FILE
    {
        return Err(CommandError::new(
            "source_too_large",
            "Resume file must be 5 MB or smaller.",
        ));
    }
    let mut bytes = Vec::new();
    Read::by_ref(&mut file)
        .take(MAX_FILE + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| CommandError::new("invalid_source", "Could not read the selected resume."))?;
    if bytes.len() as u64 > MAX_FILE {
        return Err(CommandError::new(
            "source_too_large",
            "Resume file must be 5 MB or smaller.",
        ));
    }
    Ok(SelectedFile {
        id: Uuid::new_v4().to_string(),
        basename,
        bytes,
    })
}

fn text_length(value: &str, field: &'static str) -> CommandResult<String> {
    let trimmed = value.trim();
    let count = trimmed.chars().count();
    if !(40..=MAX_TEXT).contains(&count) {
        return Err(CommandError::new(
            "invalid_input",
            if field == "resume" {
                "Resume text must have 40 to 100,000 characters."
            } else {
                "Job description must have 40 to 100,000 characters."
            },
        ));
    }
    Ok(trimmed.to_owned())
}

fn input_snapshot(inner: &Inner, source: SourceArg) -> CommandResult<ResumeInput> {
    match (source.file_id, source.text) {
        (Some(id), None) => {
            let selected = inner
                .source
                .as_ref()
                .filter(|file| file.id == id)
                .ok_or_else(|| {
                    CommandError::new("stale_source", "Choose the resume file again.")
                })?;
            Ok(ResumeInput::File {
                basename: selected.basename.clone(),
                bytes: selected.bytes.clone(),
            })
        }
        (None, Some(text)) => Ok(ResumeInput::Text(text_length(&text, "resume")?)),
        _ => Err(CommandError::new(
            "invalid_source",
            "Choose one resume file or paste resume text.",
        )),
    }
}

#[tauri::command(rename_all = "snake_case")]
pub(crate) async fn generate_resume(
    window: WebviewWindow,
    state: State<'_, StudioState>,
    source: SourceArg,
    job_description: String,
) -> CommandResult<RunView> {
    trusted_main(&window)?;
    let job_description = text_length(&job_description, "job")?;
    let run = {
        let mut inner = lock(&state)?;
        if matches!(
            inner.phase,
            Phase::Running | Phase::Uncertain | Phase::Saving
        ) {
            return Err(CommandError::new(
                "busy",
                "Finish or discard the current run first.",
            ));
        }
        let input = input_snapshot(&inner, source)?;
        let run = Run {
            operation_id: Uuid::new_v4().to_string(),
            input,
            job_description,
            started: Instant::now(),
        };
        inner.run = Some(run.clone());
        inner.result = None;
        inner.phase = Phase::Running;
        inner.message = None;
        run
    };
    let connection = ready(&state.client).await;
    if connection.status != "ready" {
        let mut inner = lock(&state)?;
        inner.run = None;
        inner.phase = Phase::Editing;
        inner.message = connection.message.map(str::to_owned);
        return Ok(inner.view());
    }
    finish_run(&state, send_run(&state.client, &run).await)
}

#[tauri::command]
pub(crate) async fn recover_run(
    window: WebviewWindow,
    state: State<'_, StudioState>,
) -> CommandResult<RunView> {
    trusted_main(&window)?;
    let run = {
        let mut inner = lock(&state)?;
        if inner.phase != Phase::Uncertain {
            return Err(CommandError::new(
                "invalid_state",
                "There is no uncertain run to recover.",
            ));
        }
        let run = inner
            .run
            .as_ref()
            .ok_or_else(|| CommandError::new("invalid_state", "There is no run to recover."))?
            .clone();
        if run.started.elapsed() >= RECOVERY_WINDOW {
            return Err(CommandError::new(
                "recovery_expired",
                "Recovery time has expired. Discard this run before starting another.",
            ));
        }
        inner.phase = Phase::Running;
        inner.message = None;
        run
    };
    // No readiness probe here: replay must use the exact original payload and operation ID.
    finish_run(&state, send_run(&state.client, &run).await)
}

enum SendFailure {
    Transport,
    Stopped(String),
}

fn finish_run(
    state: &StudioState,
    outcome: Result<RetainedResult, SendFailure>,
) -> CommandResult<RunView> {
    let mut inner = lock(state)?;
    match outcome {
        Ok(result) => {
            inner.phase = Phase::Ready;
            inner.run = None;
            inner.result = Some(result);
            inner.message = None;
        }
        Err(SendFailure::Transport) => {
            inner.phase = Phase::Uncertain;
            inner.message = Some(
                "Studio's response was lost. The run may have completed and been billed. Recover only if you accept that a Studio restart may make replay a new paid run."
                    .to_owned(),
            );
        }
        Err(SendFailure::Stopped(message)) => {
            inner.phase = Phase::Stopped;
            inner.run = None;
            inner.message = Some(message);
        }
    }
    Ok(inner.view())
}

async fn send_run(client: &Client, run: &Run) -> Result<RetainedResult, SendFailure> {
    let mut form = multipart::Form::new()
        .text("job_description", run.job_description.clone())
        .text("operation_id", run.operation_id.clone());
    form = match &run.input {
        ResumeInput::Text(text) => form.text("resume_text", text.clone()),
        ResumeInput::File { basename, bytes } => form.part(
            "resume_file",
            multipart::Part::bytes(bytes.clone()).file_name(basename.clone()),
        ),
    };
    let response = client
        .post(format!("{STUDIO}/api/generate"))
        .header(header::ORIGIN, STUDIO)
        .header(header::ACCEPT, "application/json")
        .multipart(form)
        .send()
        .await
        .map_err(|error| {
            if error.is_connect() {
                SendFailure::Stopped("Start local Resume Studio and try again.".to_owned())
            } else {
                SendFailure::Transport
            }
        })?;
    if !response.status().is_success() {
        return Err(SendFailure::Stopped(http_message(response).await));
    }
    if !is_content_type(&response, "application/json")
        || response.url().as_str() != format!("{STUDIO}/api/generate")
    {
        return Err(SendFailure::Stopped(
            "Studio returned an incompatible generation response.".to_owned(),
        ));
    }
    let bytes = read_bounded(response, MAX_JSON)
        .await
        .map_err(|error| match error {
            ReadError::Transport => SendFailure::Transport,
            ReadError::TooLarge => SendFailure::Stopped(
                "Studio returned a generation result that is too large.".to_owned(),
            ),
        })?;
    let value: Value = serde_json::from_slice(&bytes).map_err(|_| {
        SendFailure::Stopped("Studio returned an unreadable generation result.".to_owned())
    })?;
    project_response(&value).ok_or_else(|| {
        SendFailure::Stopped("Studio returned an incomplete generation result.".to_owned())
    })
}

fn project_response(value: &Value) -> Option<RetainedResult> {
    let result = value.get("result")?;
    let markdown = result.get("resume_markdown")?.as_str()?;
    let plain_text = value.get("plain_text")?.as_str()?;
    let stem = value.get("download_stem")?.as_str()?;
    if markdown.trim().is_empty() || plain_text.trim().is_empty() || !valid_stem(stem) {
        return None;
    }
    let review = result.get("review")?;
    let findings = strings(review.get("findings"))
        .into_iter()
        .chain(strings(review.get("revision_instructions")))
        .collect();
    let requirements = review
        .get("requirements")
        .or_else(|| result.pointer("/match_analysis/requirements"))
        .and_then(Value::as_array)
        .map(|items| {
            items
                .iter()
                .filter_map(|item| {
                    Some(RequirementView {
                        text: item
                            .get("text")
                            .or_else(|| item.get("requirement"))?
                            .as_str()?
                            .to_owned(),
                        priority: item.get("priority")?.as_str()?.to_owned(),
                        coverage: item
                            .get("coverage")
                            .or_else(|| item.get("evidence_state"))?
                            .as_str()?
                            .to_owned(),
                        reason: item
                            .get("reason")
                            .and_then(Value::as_str)
                            .unwrap_or_default()
                            .to_owned(),
                    })
                })
                .collect()
        })
        .unwrap_or_default();
    let score = percent(review.get("score"));
    let verdict = review
        .get("verdict")
        .and_then(Value::as_str)
        .map(str::to_owned);
    let coverage = percent(result.get("job_match_percent"))
        .or_else(|| percent(result.pointer("/match_analysis/coverage/overall/coverage")))
        .or_else(|| {
            percent(result.pointer("/match/requirement_contract/coverage/overall/coverage"))
        })
        .or_else(|| percent(result.pointer("/match/required_coverage")));
    let gaps = strings(result.get("core_stack_gaps"))
        .into_iter()
        .chain(strings(result.pointer("/match/gaps")))
        .collect();
    let status = result.get("status").and_then(Value::as_str);
    let stop_reason = status
        .filter(|status| {
            !matches!(
                *status,
                "jd_resume_for_confirmation" | "ready_for_local_review"
            )
        })
        .map(str::to_owned);
    let target_role = result
        .get("target_role")
        .or_else(|| result.pointer("/match/target_role"))
        .and_then(Value::as_str)
        .filter(|value| !value.is_empty())
        .map(str::to_owned);
    Some(RetainedResult {
        view: ResultView {
            result_id: Uuid::new_v4().to_string(),
            target_role,
            plain_text: plain_text.to_owned(),
            review: ReviewView {
                score,
                verdict,
                findings,
                requirements,
            },
            coverage,
            gaps,
            revisions: result
                .get("revision_count")
                .and_then(Value::as_u64)
                .and_then(|count| u32::try_from(count).ok()),
            stop_reason,
        },
        markdown: markdown.to_owned(),
        stem: stem.to_owned(),
    })
}

fn strings(value: Option<&Value>) -> Vec<String> {
    value
        .and_then(Value::as_array)
        .map(|items| {
            items
                .iter()
                .filter_map(Value::as_str)
                .map(str::to_owned)
                .collect()
        })
        .unwrap_or_default()
}

fn percent(value: Option<&Value>) -> Option<u8> {
    value
        .and_then(Value::as_u64)
        .filter(|value| *value <= 100)
        .and_then(|value| u8::try_from(value).ok())
}

fn valid_stem(stem: &str) -> bool {
    !stem.is_empty()
        && stem.len() <= 120
        && stem.as_bytes()[0].is_ascii_alphanumeric()
        && stem
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || byte == b'_' || byte == b'-')
}

fn is_content_type(response: &Response, expected: &str) -> bool {
    response
        .headers()
        .get(header::CONTENT_TYPE)
        .and_then(|value| value.to_str().ok())
        .is_some_and(|value| {
            value
                .split(';')
                .next()
                .is_some_and(|value| value.trim() == expected)
        })
}

fn expected_disposition(response: &Response, stem: &str, format: &str) -> bool {
    response
        .headers()
        .get(header::CONTENT_DISPOSITION)
        .and_then(|value| value.to_str().ok())
        .is_some_and(|value| value == format!("attachment; filename=\"{stem}.{format}\""))
}

enum ReadError {
    TooLarge,
    Transport,
}

async fn read_bounded(mut response: Response, limit: usize) -> Result<Vec<u8>, ReadError> {
    if response
        .content_length()
        .is_some_and(|length| length > limit as u64)
    {
        return Err(ReadError::TooLarge);
    }
    let mut bytes = Vec::new();
    while let Some(chunk) = response.chunk().await.map_err(|_| ReadError::Transport)? {
        if bytes.len().saturating_add(chunk.len()) > limit {
            return Err(ReadError::TooLarge);
        }
        bytes.extend_from_slice(&chunk);
    }
    Ok(bytes)
}

async fn http_message(response: Response) -> String {
    let status = response.status();
    match status.as_u16() {
        400 | 403 => format!("Studio rejected the local Host or Origin (HTTP {status}). Reconnect to 127.0.0.1:8765."),
        401 => "This desktop requires the token-free local version of Resume Studio (HTTP 401).".to_owned(),
        409 => "Recovery conflicted with a changed operation (HTTP 409). Discard this run before starting another.".to_owned(),
        413 | 422 => format!("Studio rejected the resume or job description (HTTP {status}). Check file format, size, and minimum length."),
        502 | 503 | 504 => {
            let detail = if is_content_type(&response, "application/json") {
                read_bounded(response, 2_000)
                    .await
                    .ok()
                    .and_then(|bytes| serde_json::from_slice::<Value>(&bytes).ok())
                    .and_then(|json| json.get("detail")?.as_str().map(safe_detail))
            } else {
                None
            };
            match detail {
                Some(detail) if !detail.is_empty() => format!("Studio stopped (HTTP {status}): {detail}"),
                _ => format!("Studio stopped (HTTP {status}). Check the local Studio output."),
            }
        }
        _ => format!("Studio returned HTTP {status}. No automatic retry was made."),
    }
}

fn safe_detail(value: &str) -> String {
    value
        .chars()
        .filter(|character| !character.is_control())
        .take(240)
        .collect()
}

#[tauri::command(rename_all = "snake_case")]
pub(crate) fn discard_run(
    window: WebviewWindow,
    state: State<'_, StudioState>,
    confirm: bool,
) -> CommandResult<RunView> {
    trusted_main(&window)?;
    if !confirm {
        return Err(CommandError::new(
            "confirmation_required",
            "Confirm that the prior run may have been billed.",
        ));
    }
    let mut inner = lock(&state)?;
    if inner.phase != Phase::Uncertain {
        return Err(CommandError::new(
            "invalid_state",
            "There is no uncertain run to discard.",
        ));
    }
    inner.run = None;
    inner.phase = Phase::Editing;
    inner.message = None;
    Ok(inner.view())
}

#[tauri::command]
pub(crate) fn run_status(
    window: WebviewWindow,
    state: State<'_, StudioState>,
) -> CommandResult<RunView> {
    trusted_main(&window)?;
    Ok(lock(&state)?.view())
}

#[tauri::command]
pub(crate) fn invalidate_result(
    window: WebviewWindow,
    state: State<'_, StudioState>,
) -> CommandResult<RunView> {
    trusted_main(&window)?;
    let mut inner = lock(&state)?;
    if matches!(
        inner.phase,
        Phase::Running | Phase::Uncertain | Phase::Saving
    ) {
        return Err(CommandError::new(
            "busy",
            "Finish or discard the current run first.",
        ));
    }
    inner.result = None;
    inner.run = None;
    inner.phase = Phase::Editing;
    inner.message = None;
    Ok(inner.view())
}

#[tauri::command]
pub(crate) fn clear_draft(
    window: WebviewWindow,
    state: State<'_, StudioState>,
) -> CommandResult<RunView> {
    trusted_main(&window)?;
    let mut inner = lock(&state)?;
    if matches!(
        inner.phase,
        Phase::Running | Phase::Uncertain | Phase::Saving
    ) {
        return Err(CommandError::new(
            "busy",
            "Finish or discard the current run first.",
        ));
    }
    *inner = Inner::default();
    Ok(inner.view())
}

#[tauri::command]
pub(crate) fn confirm_close(
    window: WebviewWindow,
    state: State<'_, StudioState>,
) -> CommandResult<()> {
    trusted_main(&window)?;
    {
        let mut inner = lock(&state)?;
        if !matches!(inner.phase, Phase::Running | Phase::Uncertain) {
            return Err(CommandError::new(
                "invalid_state",
                "There is no active run to close.",
            ));
        }
        inner.closing_allowed = true;
    }
    if window.close().is_err() {
        lock(&state)?.closing_allowed = false;
        return Err(CommandError::new("close_failed", "Could not close VEXLO."));
    }
    Ok(())
}

#[tauri::command(rename_all = "snake_case")]
pub(crate) async fn save_result(
    window: WebviewWindow,
    state: State<'_, StudioState>,
    result_id: String,
    format: String,
) -> CommandResult<SaveView> {
    trusted_main(&window)?;
    let media_type = match format.as_str() {
        "docx" => "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "pdf" => "application/pdf",
        "txt" => "text/plain",
        _ => {
            return Err(CommandError::new(
                "invalid_format",
                "Choose DOCX, PDF, or TXT.",
            ))
        }
    };
    let (markdown, stem) = {
        let mut inner = lock(&state)?;
        if inner.phase != Phase::Ready {
            return Err(CommandError::new(
                "invalid_state",
                "Generate a resume before saving.",
            ));
        }
        let result = inner
            .result
            .as_ref()
            .filter(|result| result.view.result_id == result_id)
            .ok_or_else(|| {
                CommandError::new("stale_result", "This resume result is no longer current.")
            })?;
        let snapshot = (result.markdown.clone(), result.stem.clone());
        inner.phase = Phase::Saving;
        snapshot
    };
    let selected = window
        .app_handle()
        .dialog()
        .file()
        .set_parent(&window)
        .set_file_name(format!("{stem}.{format}"))
        .add_filter(format.to_uppercase(), &[format.as_str()])
        .blocking_save_file();
    let outcome: CommandResult<SaveView> = async {
        match selected {
            None => Ok(SaveView {
                status: "cancelled",
            }),
            Some(selected) => {
                let path = selected.into_path().map_err(|_| {
                    CommandError::new("invalid_destination", "Choose a local save destination.")
                })?;
                if !path
                    .extension()
                    .and_then(|value| value.to_str())
                    .is_some_and(|value| value.eq_ignore_ascii_case(&format))
                {
                    return Err(CommandError::new(
                        "invalid_destination",
                        "The filename extension must match the selected format.",
                    ));
                }
                let bytes = download(&state.client, &markdown, &stem, &format, media_type).await?;
                write_atomic(&path, &bytes)?;
                Ok(SaveView { status: "saved" })
            }
        }
    }
    .await;
    let mut inner = lock(&state)?;
    inner.phase = Phase::Ready;
    outcome
}

async fn download(
    client: &Client,
    markdown: &str,
    stem: &str,
    format: &str,
    media_type: &str,
) -> CommandResult<Vec<u8>> {
    let response = client
        .post(format!("{STUDIO}/api/download/{format}"))
        .header(header::ORIGIN, STUDIO)
        .header(header::ACCEPT, media_type)
        .json(&serde_json::json!({ "markdown": markdown, "download_stem": stem }))
        .timeout(EXPORT_TIMEOUT)
        .send()
        .await
        .map_err(|_| {
            CommandError::new(
                "export_unavailable",
                "Could not connect to local Resume Studio for export.",
            )
        })?;
    if !response.status().is_success()
        || response.url().as_str() != format!("{STUDIO}/api/download/{format}")
        || !is_content_type(&response, media_type)
        || !expected_disposition(&response, stem, format)
    {
        return Err(CommandError::new(
            "export_failed",
            "Resume Studio could not export this format.",
        ));
    }
    let bytes = read_bounded(response, MAX_EXPORT).await.map_err(|_| {
        CommandError::new(
            "export_failed",
            "Resume Studio export was too large or incomplete.",
        )
    })?;
    if bytes.is_empty() {
        return Err(CommandError::new(
            "export_failed",
            "Resume Studio returned an empty export.",
        ));
    }
    let valid_file = match format {
        "pdf" => bytes.starts_with(b"%PDF-"),
        "docx" => bytes.starts_with(b"PK\x03\x04"),
        "txt" => std::str::from_utf8(&bytes).is_ok(),
        _ => false,
    };
    if !valid_file {
        return Err(CommandError::new(
            "export_failed",
            "Resume Studio returned an invalid export file.",
        ));
    }
    Ok(bytes)
}

fn write_atomic(path: &Path, bytes: &[u8]) -> CommandResult<()> {
    let directory = path.parent().ok_or_else(|| {
        CommandError::new("invalid_destination", "Choose a local save destination.")
    })?;
    let mut temporary = tempfile::NamedTempFile::new_in(directory).map_err(|_| {
        CommandError::new(
            "save_failed",
            "Could not create a temporary file at the save destination.",
        )
    })?;
    temporary
        .write_all(bytes)
        .and_then(|_| temporary.as_file().sync_all())
        .map_err(|_| CommandError::new("save_failed", "Could not write the exported resume."))?;
    temporary
        .persist(path)
        .map_err(|_| CommandError::new("save_failed", "Could not replace the selected file."))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn validates_pasted_text_and_file_ids() {
        assert!(text_length(&"x".repeat(39), "resume").is_err());
        assert!(text_length(&"x".repeat(100_001), "job").is_err());
        let inner = Inner::default();
        assert!(input_snapshot(
            &inner,
            SourceArg {
                file_id: Some("stale".into()),
                text: None
            }
        )
        .is_err());
        assert!(input_snapshot(
            &inner,
            SourceArg {
                file_id: None,
                text: Some("x".repeat(40))
            }
        )
        .is_ok());
    }

    #[test]
    fn projects_only_display_fields_and_keeps_markdown_private() {
        let response = serde_json::json!({
            "result": {
                "status": "revision_limit_reached",
                "target_role": "Engineer",
                "resume_markdown": "# Synthetic Candidate\n\nBuilt a test fixture.",
                "review": {"score": 74, "verdict": "revise", "revision_instructions": ["Add scale."], "requirements": [
                    {"requirement": "Synthetic API", "priority": "required", "coverage": "partial", "reason": "Fixture only."}
                ]},
                "job_match_percent": 70,
                "core_stack_gaps": ["Synthetic gap"],
                "revision_count": 4
            },
            "source": "openai",
            "plain_text": "Synthetic Candidate\nBuilt a test fixture.",
            "download_stem": "Synthetic_Candidate_Engineer_2026-12-08"
        });
        let projected = project_response(&response).unwrap();
        let visible = serde_json::to_string(&projected.view).unwrap();
        assert!(!visible.contains("resume_markdown"));
        assert!(!visible.contains("download_stem"));
        assert_eq!(projected.view.review.score, Some(74));
        assert_eq!(projected.view.coverage, Some(70));
        assert_eq!(projected.view.review.requirements[0].text, "Synthetic API");
        assert_eq!(
            projected.view.stop_reason.as_deref(),
            Some("revision_limit_reached")
        );
        let mut inner = Inner::default();
        inner.phase = Phase::Ready;
        inner.result = Some(projected);
        let wire = serde_json::to_value(inner.view()).unwrap();
        assert_eq!(wire["state"], "ready");
        assert!(wire.get("result_id").is_some());
        assert!(wire.get("result").is_none());
        assert!(wire.get("resume_markdown").is_none());
    }

    #[test]
    fn rejects_untrusted_filename_stem() {
        assert!(valid_stem("Candidate_Engineer_2026-12-08"));
        assert!(!valid_stem("../secrets"));
        assert!(!valid_stem("C:\\candidate"));
    }

    #[test]
    fn writes_complete_export_over_existing_file() {
        let directory = tempfile::tempdir().unwrap();
        let destination = directory.path().join("synthetic.txt");
        std::fs::write(&destination, "previous").unwrap();
        write_atomic(&destination, b"complete synthetic resume").unwrap();
        assert_eq!(
            std::fs::read(&destination).unwrap(),
            b"complete synthetic resume"
        );
        assert_eq!(std::fs::read_dir(directory.path()).unwrap().count(), 1);
    }

    #[test]
    fn transport_loss_preserves_replay_snapshot() {
        let state = StudioState {
            client: Client::new(),
            inner: Mutex::new(Inner {
                phase: Phase::Running,
                run: Some(Run {
                    operation_id: Uuid::new_v4().to_string(),
                    input: ResumeInput::Text("synthetic resume text".into()),
                    job_description: "synthetic job description".into(),
                    started: Instant::now(),
                }),
                ..Inner::default()
            }),
        };
        let view = finish_run(&state, Err(SendFailure::Transport)).unwrap();
        assert_eq!(view.state, "uncertain");
        assert!(view.can_recover);
        assert!(lock(&state).unwrap().run.is_some());
    }
}
