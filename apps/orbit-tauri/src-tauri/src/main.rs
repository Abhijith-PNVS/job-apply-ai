#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod capture;
mod settings;
mod studio;
mod windows;

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .setup(|app| {
            capture::setup_shell(app)?;
            studio::setup_studio(app)?;
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            capture::shell_status,
            capture::set_protection,
            capture::collapse,
            capture::expand,
            capture::move_bubble,
            settings::get_appearance,
            settings::set_appearance,
            settings::shortcuts_status,
            settings::set_shortcuts,
            settings::shortcut_recording,
            studio::connect_studio,
            studio::pick_source,
            studio::generate_resume,
            studio::recover_run,
            studio::discard_run,
            studio::save_result,
            studio::clear_draft,
            studio::run_status,
            studio::invalidate_result,
            studio::confirm_close,
        ])
        .run(tauri::generate_context!())
        .expect("failed to run ORBIT");
}
