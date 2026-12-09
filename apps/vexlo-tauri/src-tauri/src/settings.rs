use serde::{Deserialize, Serialize};
use std::{fs, path::PathBuf, sync::Mutex};
use tauri::{App, AppHandle, Emitter, Manager, State, WebviewWindow};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};

#[derive(Clone, Serialize, Deserialize)]
pub struct Appearance {
    pub mode: String,
    pub ink: String,
}

impl Default for Appearance {
    fn default() -> Self {
        Self {
            mode: "dark".into(),
            ink: "neutral".into(),
        }
    }
}

fn valid_appearance(value: &Appearance) -> bool {
    matches!(value.mode.as_str(), "dark" | "light")
        && matches!(value.ink.as_str(), "neutral" | "blue" | "green" | "warm")
}

#[derive(Clone, Serialize, Deserialize)]
pub struct Shortcuts {
    pub visibility: String,
    pub protection: String,
    pub collapse: String,
}

impl Default for Shortcuts {
    fn default() -> Self {
        Self {
            visibility: "Control+Alt+Shift+H".into(),
            protection: "Control+Alt+Shift+P".into(),
            collapse: "Control+Alt+Shift+C".into(),
        }
    }
}

#[derive(Serialize)]
pub struct BindingStatus {
    accelerator: String,
    registered: bool,
}

#[derive(Serialize)]
pub struct ShortcutsStatus {
    supported: bool,
    recording: bool,
    visibility: BindingStatus,
    protection: BindingStatus,
    collapse: BindingStatus,
}

pub struct SettingsState {
    appearance: Mutex<Appearance>,
    shortcuts: Mutex<ShortcutConfig>,
    shortcut_op: Mutex<()>,
    appearance_path: PathBuf,
    shortcuts_path: PathBuf,
}

struct ShortcutConfig {
    bindings: Shortcuts,
    recording: bool,
}

fn load<T: serde::de::DeserializeOwned + Default>(path: &PathBuf) -> T {
    fs::read(path)
        .ok()
        .and_then(|data| serde_json::from_slice(&data).ok())
        .unwrap_or_default()
}

fn load_preference<T: serde::de::DeserializeOwned + Default>(path: &PathBuf, name: &str) -> T {
    if path.exists() {
        return load(path);
    }
    // Keep the user's Electron settings without modifying or deleting the legacy files.
    #[cfg(windows)]
    if let Some(roaming) = std::env::var_os("APPDATA") {
        return load(
            &PathBuf::from(roaming)
                .join("capture-protection-test")
                .join(name),
        );
    }
    #[cfg(not(windows))]
    let _ = name;
    T::default()
}

fn save<T: Serialize>(path: &PathBuf, value: &T) -> Result<(), String> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let temp = path.with_extension(format!("{}.tmp", std::process::id()));
    let bytes = serde_json::to_vec(value).map_err(|e| e.to_string())?;
    fs::write(&temp, bytes).map_err(|e| e.to_string())?;
    if let Err(error) = fs::rename(&temp, path) {
        let _ = fs::remove_file(&temp);
        return Err(error.to_string());
    }
    Ok(())
}

fn main_only(window: &WebviewWindow) -> Result<(), String> {
    if window.label() == "main" {
        Ok(())
    } else {
        Err("This action requires the main window".into())
    }
}

fn appearance_window(window: &WebviewWindow) -> Result<(), String> {
    if matches!(window.label(), "main" | "bubble") {
        Ok(())
    } else {
        Err("This action requires an VEXLO window".into())
    }
}

#[tauri::command]
pub fn get_appearance(
    window: WebviewWindow,
    state: State<'_, SettingsState>,
) -> Result<Appearance, String> {
    appearance_window(&window)?;
    Ok(state.appearance.lock().map_err(|e| e.to_string())?.clone())
}

#[tauri::command]
pub fn set_appearance(
    window: WebviewWindow,
    state: State<'_, SettingsState>,
    appearance: Appearance,
) -> Result<Appearance, String> {
    main_only(&window)?;
    if !valid_appearance(&appearance) {
        return Err("Choose a valid appearance mode and text color".into());
    }
    save(&state.appearance_path, &appearance)?;
    *state.appearance.lock().map_err(|e| e.to_string())? = appearance.clone();
    let _ = window.app_handle().emit("appearance-changed", &appearance);
    Ok(appearance)
}

fn normalize_accelerator(raw: &str) -> Result<String, String> {
    if raw.len() > 64 {
        return Err("Shortcut is too long".into());
    }
    let parts: Vec<_> = raw
        .split('+')
        .map(|part| part.trim().to_ascii_uppercase())
        .collect();
    if !(3..=4).contains(&parts.len()) {
        return Err("Use two or three modifiers and one key".into());
    }
    let mut control = false;
    let mut alt = false;
    let mut shift = false;
    for part in &parts[..parts.len() - 1] {
        let slot = match part.as_str() {
            "CTRL" | "CONTROL" => &mut control,
            "ALT" => &mut alt,
            "SHIFT" => &mut shift,
            _ => return Err("Only Ctrl, Alt and Shift modifiers are supported".into()),
        };
        if *slot {
            return Err("Duplicate shortcut modifier".into());
        }
        *slot = true;
    }
    let key = &parts[parts.len() - 1];
    let single = key.len() == 1
        && key
            .chars()
            .all(|c| c.is_ascii_uppercase() || c.is_ascii_digit());
    let function = key
        .strip_prefix('F')
        .and_then(|number| number.parse::<u8>().ok())
        .is_some_and(|number| (1..=24).contains(&number));
    if !single && !function {
        return Err("Use a letter, digit or F1â€“F24 key".into());
    }
    let mut canonical = Vec::new();
    if control {
        canonical.push("Control");
    }
    if alt {
        canonical.push("Alt");
    }
    if shift {
        canonical.push("Shift");
    }
    canonical.push(key);
    Ok(canonical.join("+"))
}

fn normalize_shortcuts(value: Shortcuts) -> Result<Shortcuts, String> {
    let value = Shortcuts {
        visibility: normalize_accelerator(&value.visibility)?,
        protection: normalize_accelerator(&value.protection)?,
        collapse: normalize_accelerator(&value.collapse)?,
    };
    if value.visibility == value.protection
        || value.visibility == value.collapse
        || value.protection == value.collapse
    {
        return Err("Each action needs a different shortcut".into());
    }
    Ok(value)
}

fn status(app: &AppHandle, config: &ShortcutConfig) -> ShortcutsStatus {
    let registered = |accelerator: &String| {
        cfg!(windows) && app.global_shortcut().is_registered(accelerator.as_str())
    };
    ShortcutsStatus {
        supported: cfg!(windows),
        recording: config.recording,
        visibility: BindingStatus {
            accelerator: config.bindings.visibility.clone(),
            registered: registered(&config.bindings.visibility),
        },
        protection: BindingStatus {
            accelerator: config.bindings.protection.clone(),
            registered: registered(&config.bindings.protection),
        },
        collapse: BindingStatus {
            accelerator: config.bindings.collapse.clone(),
            registered: registered(&config.bindings.collapse),
        },
    }
}

#[tauri::command]
pub fn shortcuts_status(
    window: WebviewWindow,
    state: State<'_, SettingsState>,
) -> Result<ShortcutsStatus, String> {
    main_only(&window)?;
    let config = state.shortcuts.lock().map_err(|e| e.to_string())?;
    Ok(status(window.app_handle(), &config))
}

fn register_action(app: &AppHandle, accelerator: &str, action: &'static str) -> Result<(), String> {
    app.global_shortcut()
        .on_shortcut(accelerator, move |app, _, event| {
            if event.state != ShortcutState::Pressed {
                return;
            }
            let result = match action {
                "visibility" => crate::capture::shortcut_visibility(app),
                "protection" => crate::capture::shortcut_protection(app),
                "collapse" => crate::capture::shortcut_collapse(app),
                "up" => crate::capture::shortcut_move(app, 0, -24),
                "down" => crate::capture::shortcut_move(app, 0, 24),
                "left" => crate::capture::shortcut_move(app, -24, 0),
                "right" => crate::capture::shortcut_move(app, 24, 0),
                _ => Ok(()),
            };
            if let Err(error) = result {
                eprintln!("VEXLO shortcut failed: {error}");
            }
        })
        .map_err(|error| error.to_string())
}

fn register_all(app: &AppHandle, bindings: &Shortcuts) {
    if !cfg!(windows) {
        return;
    }
    for (accelerator, action) in [
        (bindings.visibility.as_str(), "visibility"),
        (bindings.protection.as_str(), "protection"),
        (bindings.collapse.as_str(), "collapse"),
        ("Control+Shift+Up", "up"),
        ("Control+Shift+Down", "down"),
        ("Control+Shift+Left", "left"),
        ("Control+Shift+Right", "right"),
    ] {
        let _ = register_action(app, accelerator, action);
    }
}

fn restore_shortcuts(app: &AppHandle, bindings: &Shortcuts) -> Vec<String> {
    if !cfg!(windows) {
        return Vec::new();
    }
    let mut failures = Vec::new();
    for (accelerator, action) in [
        (bindings.visibility.as_str(), "visibility"),
        (bindings.protection.as_str(), "protection"),
        (bindings.collapse.as_str(), "collapse"),
        ("Control+Shift+Up", "up"),
        ("Control+Shift+Down", "down"),
        ("Control+Shift+Left", "left"),
        ("Control+Shift+Right", "right"),
    ] {
        if let Err(error) = register_action(app, accelerator, action) {
            failures.push(format!("{accelerator}: {error}"));
        }
    }
    failures
}

fn ensure_recovery(app: &AppHandle, bindings: &Shortcuts) {
    if !app
        .global_shortcut()
        .is_registered(bindings.visibility.as_str())
    {
        if let Some(main) = app.get_webview_window("main") {
            let _ = main.show();
        }
    }
}

#[tauri::command]
pub fn set_shortcuts(
    window: WebviewWindow,
    state: State<'_, SettingsState>,
    shortcuts: Shortcuts,
) -> Result<ShortcutsStatus, String> {
    main_only(&window)?;
    if !cfg!(windows) {
        return Err("Global shortcuts are supported only on Windows".into());
    }
    if !window.is_visible().map_err(|e| e.to_string())? {
        return Err("Show the main window before changing shortcuts".into());
    }
    let next = normalize_shortcuts(shortcuts)?;
    let _operation = state
        .shortcut_op
        .try_lock()
        .map_err(|_| "Another shortcut change is in progress")?;
    let previous = {
        let config = state.shortcuts.lock().map_err(|e| e.to_string())?;
        if config.recording {
            return Err("Finish recording before saving shortcuts".into());
        }
        if next.visibility == config.bindings.visibility
            && next.protection == config.bindings.protection
            && next.collapse == config.bindings.collapse
        {
            return Ok(status(window.app_handle(), &config));
        }
        config.bindings.clone()
    };
    if let Err(error) = window.app_handle().global_shortcut().unregister_all() {
        let failures = restore_shortcuts(window.app_handle(), &previous);
        ensure_recovery(window.app_handle(), &previous);
        let detail = if failures.is_empty() {
            "previous shortcuts restored".to_owned()
        } else {
            format!("could not restore: {}", failures.join(", "))
        };
        return Err(format!("Could not update shortcuts: {error}. {detail}."));
    }
    register_all(window.app_handle(), &next);
    let available = [
        next.visibility.as_str(),
        next.protection.as_str(),
        next.collapse.as_str(),
    ]
    .iter()
    .all(|key| window.app_handle().global_shortcut().is_registered(*key));
    let saved = available && save(&state.shortcuts_path, &next).is_ok();
    if !saved {
        let unregister_failed = window.app_handle().global_shortcut().unregister_all().is_err();
        let failures = restore_shortcuts(window.app_handle(), &previous);
        ensure_recovery(window.app_handle(), &previous);
        let detail = if failures.is_empty() {
            "previous shortcuts restored".to_owned()
        } else {
            format!("could not restore: {}", failures.join(", "))
        };
        if unregister_failed {
            return Err(format!("Could not update shortcuts. {detail}."));
        }
        return Err(format!("Shortcut unavailable or could not be saved; {detail}."));
    }
    let mut config = state.shortcuts.lock().map_err(|e| e.to_string())?;
    config.bindings = next;
    Ok(status(window.app_handle(), &config))
}

#[tauri::command]
pub fn shortcut_recording(
    window: WebviewWindow,
    state: State<'_, SettingsState>,
    enabled: bool,
) -> Result<ShortcutsStatus, String> {
    main_only(&window)?;
    if !cfg!(windows) {
        return Err("Global shortcuts are supported only on Windows".into());
    }
    let _operation = state
        .shortcut_op
        .try_lock()
        .map_err(|_| "Another shortcut change is in progress")?;
    let was_recording = state.shortcuts.lock().map_err(|e| e.to_string())?.recording;
    if enabled && !was_recording {
        if !window.is_visible().map_err(|e| e.to_string())?
            || !window.is_focused().map_err(|e| e.to_string())?
        {
            return Err("Focus the main window before recording a shortcut".into());
        }
        state.shortcuts.lock().map_err(|e| e.to_string())?.recording = true;
        if let Err(error) = window.app_handle().global_shortcut().unregister_all() {
            let mut config = state.shortcuts.lock().map_err(|e| e.to_string())?;
            config.recording = false;
            let bindings = config.bindings.clone();
            drop(config);
            register_all(window.app_handle(), &bindings);
            ensure_recovery(window.app_handle(), &bindings);
            return Err(error.to_string());
        }
    } else if !enabled && was_recording {
        let bindings = state
            .shortcuts
            .lock()
            .map_err(|e| e.to_string())?
            .bindings
            .clone();
        register_all(window.app_handle(), &bindings);
        ensure_recovery(window.app_handle(), &bindings);
        state.shortcuts.lock().map_err(|e| e.to_string())?.recording = false;
    }
    let config = state.shortcuts.lock().map_err(|e| e.to_string())?;
    Ok(status(window.app_handle(), &config))
}

fn restore_recording(app: &AppHandle, state: &SettingsState) -> Result<(), String> {
    let bindings = {
        let config = state.shortcuts.lock().map_err(|e| e.to_string())?;
        if !config.recording {
            return Ok(());
        }
        config.bindings.clone()
    };
    register_all(app, &bindings);
    ensure_recovery(app, &bindings);
    state.shortcuts.lock().map_err(|e| e.to_string())?.recording = false;
    Ok(())
}

pub fn resume_recording(app: &AppHandle) -> Result<(), String> {
    if let Some(state) = app.try_state::<SettingsState>() {
        let _operation = state
            .shortcut_op
            .try_lock()
            .map_err(|_| "Another shortcut change is in progress")?;
        restore_recording(app, &state)?;
    }
    Ok(())
}

pub fn recovery_registered(app: &AppHandle) -> bool {
    app.try_state::<SettingsState>()
        .and_then(|state| {
            state.shortcuts.lock().ok().map(|config| {
                app.global_shortcut()
                    .is_registered(config.bindings.visibility.as_str())
                    && !config.recording
            })
        })
        .unwrap_or(false)
}

pub fn setup_settings(app: &mut App) -> Result<(), Box<dyn std::error::Error>> {
    let directory = app.path().app_data_dir()?;
    let appearance_path = directory.join("appearance.json");
    let shortcuts_path = directory.join("shortcuts.json");
    let mut appearance: Appearance = load_preference(&appearance_path, "appearance.json");
    if !valid_appearance(&appearance) {
        appearance = Appearance::default();
    }
    let bindings =
        normalize_shortcuts(load_preference(&shortcuts_path, "shortcuts.json")).unwrap_or_default();
    app.manage(SettingsState {
        appearance: Mutex::new(appearance),
        shortcuts: Mutex::new(ShortcutConfig {
            bindings: bindings.clone(),
            recording: false,
        }),
        shortcut_op: Mutex::new(()),
        appearance_path,
        shortcuts_path,
    });
    register_all(app.handle(), &bindings);
    let handle = app.handle().clone();
    if let Some(main) = app.get_webview_window("main") {
        main.on_window_event(move |event| {
            if matches!(
                event,
                tauri::WindowEvent::Focused(false) | tauri::WindowEvent::Destroyed
            ) {
                let handle = handle.clone();
                std::thread::spawn(move || {
                    if let Some(state) = handle.try_state::<SettingsState>() {
                        if let Ok(_operation) = state.shortcut_op.lock() {
                            let _ = restore_recording(&handle, &state);
                        }
                    }
                });
            }
        });
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shortcut_validation_rejects_conflicts_and_weak_keys() {
        assert!(normalize_accelerator("Ctrl+Alt+H").is_ok());
        assert!(normalize_accelerator("Ctrl+H").is_err());
        assert!(normalize_accelerator("Ctrl+Ctrl+H").is_err());
        let mut duplicated = Shortcuts::default();
        duplicated.collapse = duplicated.visibility.clone();
        assert!(normalize_shortcuts(duplicated).is_err());
    }

    #[test]
    fn appearance_has_only_two_modes_and_four_inks() {
        assert!(valid_appearance(&Appearance::default()));
        assert!(!valid_appearance(&Appearance {
            mode: "automatic".into(),
            ink: "blue".into()
        }));
    }
}
