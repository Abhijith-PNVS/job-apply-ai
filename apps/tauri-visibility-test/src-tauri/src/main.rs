#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::time::Duration;
use tauri::{Manager, PhysicalPosition, WebviewWindow};

const GWL_EXSTYLE: i32 = -20;
const WS_EX_LAYERED: isize = 0x0008_0000;
const LWA_ALPHA: u32 = 0x2;
const WM_STYLECHANGING: u32 = 0x007C;
const WM_NCDESTROY: u32 = 0x0082;

#[repr(C)]
struct StyleStruct {
    style_old: u32,
    style_new: u32,
}

type SubclassProc =
    unsafe extern "system" fn(*mut std::ffi::c_void, u32, usize, isize, usize, usize) -> isize;

#[link(name = "user32")]
unsafe extern "system" {
    fn GetWindowDisplayAffinity(hwnd: *mut std::ffi::c_void, affinity: *mut u32) -> i32;
    fn GetWindowLongPtrW(hwnd: *mut std::ffi::c_void, index: i32) -> isize;
    fn SetWindowLongPtrW(hwnd: *mut std::ffi::c_void, index: i32, new_long: isize) -> isize;
    fn SetLayeredWindowAttributes(
        hwnd: *mut std::ffi::c_void,
        color_key: u32,
        alpha: u8,
        flags: u32,
    ) -> i32;
}

#[link(name = "comctl32")]
unsafe extern "system" {
    fn SetWindowSubclass(
        hwnd: *mut std::ffi::c_void,
        proc: SubclassProc,
        id: usize,
        data: usize,
    ) -> i32;
    fn RemoveWindowSubclass(hwnd: *mut std::ffi::c_void, proc: SubclassProc, id: usize) -> i32;
    fn DefSubclassProc(
        hwnd: *mut std::ffi::c_void,
        message: u32,
        wparam: usize,
        lparam: isize,
    ) -> isize;
}

unsafe extern "system" fn keep_opaque_layered(
    hwnd: *mut std::ffi::c_void,
    message: u32,
    wparam: usize,
    lparam: isize,
    id: usize,
    _data: usize,
) -> isize {
    if message == WM_NCDESTROY {
        unsafe { RemoveWindowSubclass(hwnd, keep_opaque_layered, id) };
    }
    let result = unsafe { DefSubclassProc(hwnd, message, wparam, lparam) };
    if message == WM_STYLECHANGING && wparam as i32 == GWL_EXSTYLE && lparam != 0 {
        // Tao rebuilds GWL_EXSTYLE before ShowWindow; keep the layer throughout that transition.
        unsafe { (*(lparam as *mut StyleStruct)).style_new |= WS_EX_LAYERED as u32 };
    }
    result
}

fn keep_layer_on_style_changes(window: &WebviewWindow) -> Result<(), String> {
    let hwnd = window.hwnd().map_err(|error| error.to_string())?.0 as *mut _;
    if unsafe { SetWindowSubclass(hwnd, keep_opaque_layered, 1, 0) } == 0 {
        return Err(format!(
            "Could not monitor window style changes: {}",
            std::io::Error::last_os_error()
        ));
    }
    Ok(())
}

fn enable_opaque_layered_window(window: &WebviewWindow) -> Result<(), String> {
    let hwnd = window.hwnd().map_err(|error| error.to_string())?.0 as *mut _;
    let style = unsafe { GetWindowLongPtrW(hwnd, GWL_EXSTYLE) };
    if style & WS_EX_LAYERED == 0 {
        unsafe { SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED) };
        if unsafe { GetWindowLongPtrW(hwnd, GWL_EXSTYLE) } & WS_EX_LAYERED == 0 {
            return Err(format!(
                "Could not enable WS_EX_LAYERED: {}",
                std::io::Error::last_os_error()
            ));
        }
    }
    if unsafe { SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA) } == 0 {
        return Err(format!(
            "Could not set opaque layered window: {}",
            std::io::Error::last_os_error()
        ));
    }
    Ok(())
}

fn is_layered(window: &WebviewWindow) -> Result<bool, String> {
    let hwnd = window.hwnd().map_err(|error| error.to_string())?.0 as *mut _;
    Ok(unsafe { GetWindowLongPtrW(hwnd, GWL_EXSTYLE) } & WS_EX_LAYERED != 0)
}

#[tauri::command]
fn get_affinity(window: WebviewWindow) -> Result<u32, String> {
    let hwnd = window.hwnd().map_err(|error| error.to_string())?;
    let mut affinity = 0;
    let success = unsafe { GetWindowDisplayAffinity(hwnd.0 as *mut _, &mut affinity) };
    if success == 0 {
        return Err(std::io::Error::last_os_error().to_string());
    }
    Ok(affinity)
}

#[tauri::command]
fn hide_then_show(window: WebviewWindow) -> Result<u32, String> {
    window.hide().map_err(|error| error.to_string())?;
    std::thread::sleep(Duration::from_secs(1));
    window.show().map_err(|error| error.to_string())?;
    window.set_focus().map_err(|error| error.to_string())?;
    std::thread::sleep(Duration::from_millis(150));
    get_affinity(window)
}

#[tauri::command]
fn park_then_restore(window: WebviewWindow) -> Result<String, String> {
    let original = window.outer_position().map_err(|error| error.to_string())?;
    let right_edge = window
        .available_monitors()
        .map_err(|error| error.to_string())?
        .iter()
        .map(|monitor| i64::from(monitor.position().x) + i64::from(monitor.size().width))
        .max()
        .ok_or("No monitor available for off-screen test")?;
    let park_x = i32::try_from(right_edge + 100).map_err(|_| "No safe off-screen position")?;
    window
        .set_position(PhysicalPosition::new(park_x, original.y))
        .map_err(|error| error.to_string())?;
    let parked = window.outer_position();
    std::thread::sleep(Duration::from_secs(1));
    if let Err(error) = window.set_position(original) {
        let _ = window.center();
        return Err(format!("Could not restore the window: {error}"));
    }
    if window
        .current_monitor()
        .map_err(|error| error.to_string())?
        .is_none()
    {
        window.center().map_err(|error| error.to_string())?;
    }
    window.set_focus().map_err(|error| error.to_string())?;
    let restored = window.outer_position().map_err(|error| error.to_string())?;
    let parked = parked.map_err(|error| error.to_string())?;
    if i64::from(parked.x) < right_edge {
        return Err(format!(
            "Windows kept the test window on-screen at {parked:?}"
        ));
    }
    Ok(format!(
        "Parked at {parked:?}, then restored to {restored:?}"
    ))
}

fn main() {
    let self_test = std::env::args().any(|arg| arg == "--self-test");
    tauri::Builder::default()
        .setup(move |app| {
            let window = app.get_webview_window("main").expect("main test window");
            // Electron's working capture path keeps the protected HWND layered and fully opaque.
            keep_layer_on_style_changes(&window).map_err(std::io::Error::other)?;
            enable_opaque_layered_window(&window).map_err(std::io::Error::other)?;
            eprintln!("layered window: {:?}", is_layered(&window));
            eprintln!("initial affinity: {:?}", get_affinity(window.clone()));
            if self_test {
                std::thread::spawn(move || {
                    std::thread::sleep(Duration::from_secs(1));
                    let layered = is_layered(&window);
                    let before = get_affinity(window.clone());
                    let enabled = window.set_content_protected(true).map_err(|error| error.to_string());
                    let protected = get_affinity(window.clone());
                    let after = hide_then_show(window.clone());
                    let layered_after_hide_show = is_layered(&window);
                    eprintln!("self-test before: {before:?}, set: {enabled:?}, protected: {protected:?}, after hide/show: {after:?}, layered after hide/show: {layered_after_hide_show:?}");
                    let park = park_then_restore(window.clone());
                    let after_park = get_affinity(window);
                    eprintln!("off-screen park: {park:?}, affinity after restore: {after_park:?}");
                    let passed = layered == Ok(true)
                        && before == Ok(0)
                        && enabled.is_ok()
                        && protected == Ok(17)
                        && after == Ok(17)
                        && layered_after_hide_show == Ok(true)
                        && park.is_ok()
                        && after_park == Ok(17);
                    eprintln!("OS affinity check only: {} (not a visual capture test)", if passed { "PASS" } else { "FAIL" });
                    std::process::exit(if passed { 0 } else { 1 });
                });
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![get_affinity, hide_then_show, park_then_restore])
        .run(tauri::generate_context!())
        .expect("failed to run Tauri visibility test");
}
