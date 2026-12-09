use serde::Serialize;
use std::sync::{
    atomic::{AtomicBool, Ordering},
    Mutex,
};
use tauri::{App, AppHandle, Emitter, Manager, WebviewWindow, WindowEvent};

use crate::{settings, windows};

pub struct ShellState {
    enabled: Mutex<bool>,
    quitting: AtomicBool,
}

#[derive(Clone, Serialize)]
pub struct ShellStatus {
    platform: &'static str,
    supported: bool,
    enabled: bool,
    affinity: Option<u32>,
    collapsed: bool,
    layered: Option<bool>,
}

fn main_window(app: &AppHandle) -> Result<WebviewWindow, String> {
    app.get_webview_window("main")
        .ok_or("Main window is unavailable".into())
}

fn bubble_window(app: &AppHandle) -> Result<WebviewWindow, String> {
    app.get_webview_window("bubble")
        .ok_or("Restore icon is unavailable".into())
}

fn require_label(window: &WebviewWindow, expected: &str) -> Result<(), String> {
    if window.label() == expected {
        Ok(())
    } else {
        Err(format!("This action requires the {expected} window"))
    }
}

fn status(app: &AppHandle) -> Result<ShellStatus, String> {
    let main = main_window(app)?;
    let bubble = bubble_window(app)?;
    let affinity = windows::affinity(&main)?;
    let enabled = if let Some(value) = affinity {
        value == 17
    } else {
        *app.state::<ShellState>()
            .enabled
            .lock()
            .map_err(|e| e.to_string())?
    };
    Ok(ShellStatus {
        platform: std::env::consts::OS,
        supported: cfg!(any(windows, target_os = "macos")),
        enabled,
        affinity,
        collapsed: bubble.is_visible().map_err(|e| e.to_string())?
            && !main.is_visible().map_err(|e| e.to_string())?,
        layered: windows::layered(&main)?,
    })
}

fn emit_status(app: &AppHandle) {
    if let Ok(value) = status(app) {
        let _ = app.emit("shell-status-changed", value);
    }
}

#[tauri::command]
pub fn shell_status(window: WebviewWindow) -> Result<ShellStatus, String> {
    require_label(&window, "main")?;
    status(window.app_handle())
}

fn apply_protection(app: &AppHandle, enabled: bool) -> Result<ShellStatus, String> {
    if !cfg!(any(windows, target_os = "macos")) {
        return Err("Capture protection is supported only on Windows and macOS".into());
    }
    let main = main_window(app)?;
    let bubble = bubble_window(app)?;
    // On enable, protect the main first. A failed bubble update must never hide it.
    if enabled {
        main.set_content_protected(true)
            .map_err(|e| e.to_string())?;
        bubble
            .set_content_protected(true)
            .map_err(|e| e.to_string())?;
    } else {
        bubble
            .set_content_protected(false)
            .map_err(|e| e.to_string())?;
        main.set_content_protected(false)
            .map_err(|e| e.to_string())?;
    }
    if cfg!(windows)
        && (windows::affinity(&main)? != Some(if enabled { 17 } else { 0 })
            || windows::affinity(&bubble)? != Some(if enabled { 17 } else { 0 }))
    {
        return Err("Windows did not accept the capture protection setting".into());
    }
    *app.state::<ShellState>()
        .enabled
        .lock()
        .map_err(|e| e.to_string())? = enabled;
    let value = status(app)?;
    emit_status(app);
    Ok(value)
}

#[tauri::command]
pub fn set_protection(window: WebviewWindow, enabled: bool) -> Result<ShellStatus, String> {
    require_label(&window, "main")?;
    apply_protection(window.app_handle(), enabled)
}

fn collapse_windows(app: &AppHandle) -> Result<ShellStatus, String> {
    let main = main_window(app)?;
    let bubble = bubble_window(app)?;
    if bubble.is_visible().map_err(|e| e.to_string())? {
        return status(app);
    }
    if !main.is_visible().map_err(|e| e.to_string())? {
        return Err("Show the main window before collapsing".into());
    }
    settings::resume_recording(app)?;
    let protected = status(app)?.enabled;
    // Protect the hidden icon before revealing it, and never hide the main on failure.
    windows::make_layered(&bubble)?;
    bubble
        .set_content_protected(protected)
        .map_err(|e| e.to_string())?;
    if cfg!(windows) && windows::affinity(&bubble)? != Some(if protected { 17 } else { 0 }) {
        return Err("Restore icon did not accept capture protection".into());
    }
    let position = main.outer_position().map_err(|e| e.to_string())?;
    let size = main.outer_size().map_err(|e| e.to_string())?;
    let icon_size = bubble.outer_size().map_err(|e| e.to_string())?;
    let desired = windows::clamp_position_near(
        &bubble,
        &main,
        position
            .x
            .saturating_add(size.width.saturating_sub(icon_size.width) as i32)
            .saturating_sub(8),
        position.y.saturating_add(8),
    )?;
    bubble.set_position(desired).map_err(|e| e.to_string())?;
    bubble.show().map_err(|e| e.to_string())?;
    if let Err(error) = main.hide() {
        let _ = bubble.hide();
        let _ = main.show();
        return Err(error.to_string());
    }
    let _ = bubble.set_focus();
    let value = status(app)?;
    emit_status(app);
    Ok(value)
}

#[tauri::command]
pub fn collapse(window: WebviewWindow) -> Result<ShellStatus, String> {
    require_label(&window, "main")?;
    collapse_windows(window.app_handle())
}

fn expand_windows(app: &AppHandle) -> Result<ShellStatus, String> {
    let main = main_window(app)?;
    let bubble = bubble_window(app)?;
    main.show().map_err(|e| e.to_string())?;
    let _ = main.set_focus();
    bubble.hide().map_err(|e| e.to_string())?;
    let value = status(app)?;
    emit_status(app);
    Ok(value)
}

#[tauri::command]
pub fn expand(window: WebviewWindow) -> Result<ShellStatus, String> {
    require_label(&window, "bubble")?;
    expand_windows(window.app_handle())
}

#[tauri::command]
pub fn move_bubble(window: WebviewWindow, dx: f64, dy: f64) -> Result<(), String> {
    require_label(&window, "bubble")?;
    if !dx.is_finite() || !dy.is_finite() {
        return Err("Bubble movement requires finite deltas".into());
    }
    if !window.is_visible().map_err(|e| e.to_string())? {
        return Err("Restore icon is not visible".into());
    }
    let scale = window.scale_factor().map_err(|e| e.to_string())?;
    windows::move_by(
        &window,
        (dx * scale).round() as i32,
        (dy * scale).round() as i32,
    )
}

pub fn shortcut_visibility(app: &AppHandle) -> Result<(), String> {
    let main = main_window(app)?;
    let bubble = bubble_window(app)?;
    if bubble.is_visible().map_err(|e| e.to_string())? {
        expand_windows(app)?;
    } else if main.is_visible().map_err(|e| e.to_string())? {
        if !settings::recovery_registered(app) {
            return Err("Recovery shortcut is unavailable".into());
        }
        main.hide().map_err(|e| e.to_string())?;
        emit_status(app);
    } else {
        main.show().map_err(|e| e.to_string())?;
        let _ = main.set_focus();
        emit_status(app);
    }
    Ok(())
}

pub fn shortcut_protection(app: &AppHandle) -> Result<(), String> {
    let enabled = status(app)?.enabled;
    apply_protection(app, !enabled)?;
    Ok(())
}

pub fn shortcut_collapse(app: &AppHandle) -> Result<(), String> {
    let bubble = bubble_window(app)?;
    if bubble.is_visible().map_err(|e| e.to_string())? {
        expand_windows(app)?;
    } else {
        collapse_windows(app)?;
    }
    Ok(())
}

pub fn shortcut_move(app: &AppHandle, dx: i32, dy: i32) -> Result<(), String> {
    let bubble = bubble_window(app)?;
    let main = main_window(app)?;
    let target = if bubble.is_visible().map_err(|e| e.to_string())? {
        bubble
    } else {
        main
    };
    if target.is_visible().map_err(|e| e.to_string())? {
        windows::move_by(&target, dx, dy)?;
    }
    Ok(())
}

pub fn setup_shell(app: &mut App) -> Result<(), Box<dyn std::error::Error>> {
    let main = app
        .get_webview_window("main")
        .ok_or("Main window is missing")?;
    let bubble = app
        .get_webview_window("bubble")
        .ok_or("Restore icon is missing")?;
    windows::install(&main).map_err(std::io::Error::other)?;
    app.manage(ShellState {
        enabled: Mutex::new(false),
        quitting: AtomicBool::new(false),
    });
    settings::setup_settings(app)?;
    let handle = app.handle().clone();
    bubble.on_window_event(move |event| {
        if let WindowEvent::CloseRequested { api, .. } = event {
            if !handle.state::<ShellState>().quitting.load(Ordering::SeqCst)
                && handle.get_webview_window("main").is_some()
            {
                api.prevent_close();
                let _ = expand_windows(&handle);
            }
        }
    });
    let handle = app.handle().clone();
    main.on_window_event(move |event| {
        if matches!(event, WindowEvent::Destroyed) {
            handle
                .state::<ShellState>()
                .quitting
                .store(true, Ordering::SeqCst);
            if let Some(bubble) = handle.get_webview_window("bubble") {
                let _ = bubble.close();
            }
        }
    });
    // A restore icon that failed to remain hidden must not obscure the launch window.
    if bubble.is_visible()? {
        bubble.hide()?;
    }
    Ok(())
}
