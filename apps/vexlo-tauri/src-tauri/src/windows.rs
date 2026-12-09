use tauri::{PhysicalPosition, WebviewWindow};

#[cfg(windows)]
mod capture_style {
    use std::ffi::c_void;
    use tauri::WebviewWindow;

    const GWL_EXSTYLE: i32 = -20;
    const WS_EX_LAYERED: isize = 0x0008_0000;
    const LWA_ALPHA: u32 = 0x2;
    const WM_STYLECHANGING: u32 = 0x007c;
    const WM_NCDESTROY: u32 = 0x0082;

    #[repr(C)]
    struct StyleStruct {
        style_old: u32,
        style_new: u32,
    }

    type SubclassProc =
        unsafe extern "system" fn(*mut c_void, u32, usize, isize, usize, usize) -> isize;

    #[link(name = "user32")]
    unsafe extern "system" {
        fn GetWindowDisplayAffinity(hwnd: *mut c_void, affinity: *mut u32) -> i32;
        fn GetWindowLongPtrW(hwnd: *mut c_void, index: i32) -> isize;
        fn SetWindowLongPtrW(hwnd: *mut c_void, index: i32, new_long: isize) -> isize;
        fn SetLayeredWindowAttributes(
            hwnd: *mut c_void,
            color_key: u32,
            alpha: u8,
            flags: u32,
        ) -> i32;
    }

    #[link(name = "comctl32")]
    unsafe extern "system" {
        fn SetWindowSubclass(hwnd: *mut c_void, proc: SubclassProc, id: usize, data: usize) -> i32;
        fn RemoveWindowSubclass(hwnd: *mut c_void, proc: SubclassProc, id: usize) -> i32;
        fn DefSubclassProc(hwnd: *mut c_void, message: u32, wparam: usize, lparam: isize) -> isize;
    }

    unsafe extern "system" fn keep_opaque_layered(
        hwnd: *mut c_void,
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
            // Tao rewrites the extended style on hide/show; preserve the tested opaque layer.
            unsafe { (*(lparam as *mut StyleStruct)).style_new |= WS_EX_LAYERED as u32 };
        }
        result
    }

    pub fn install(window: &WebviewWindow) -> Result<(), String> {
        let hwnd = window.hwnd().map_err(|error| error.to_string())?.0 as *mut c_void;
        if unsafe { SetWindowSubclass(hwnd, keep_opaque_layered, 1, 0) } == 0 {
            return Err(format!(
                "Could not monitor window style changes: {}",
                std::io::Error::last_os_error()
            ));
        }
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

    pub fn make_layered(window: &WebviewWindow) -> Result<(), String> {
        let hwnd = window.hwnd().map_err(|error| error.to_string())?.0 as *mut c_void;
        let style = unsafe { GetWindowLongPtrW(hwnd, GWL_EXSTYLE) };
        if style & WS_EX_LAYERED == 0 {
            unsafe { SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED) };
            if unsafe { GetWindowLongPtrW(hwnd, GWL_EXSTYLE) } & WS_EX_LAYERED == 0 {
                return Err(format!(
                    "Could not enable restore icon's layered window style: {}",
                    std::io::Error::last_os_error()
                ));
            }
        }
        Ok(())
    }

    pub fn affinity(window: &WebviewWindow) -> Result<Option<u32>, String> {
        let hwnd = window.hwnd().map_err(|error| error.to_string())?.0 as *mut c_void;
        let mut value = 0;
        if unsafe { GetWindowDisplayAffinity(hwnd, &mut value) } == 0 {
            return Err(std::io::Error::last_os_error().to_string());
        }
        Ok(Some(value))
    }

    pub fn layered(window: &WebviewWindow) -> Result<Option<bool>, String> {
        let hwnd = window.hwnd().map_err(|error| error.to_string())?.0 as *mut c_void;
        Ok(Some(
            unsafe { GetWindowLongPtrW(hwnd, GWL_EXSTYLE) } & WS_EX_LAYERED != 0,
        ))
    }
}

#[cfg(windows)]
pub use capture_style::{affinity, install, layered, make_layered};

#[cfg(not(windows))]
pub fn install(_window: &WebviewWindow) -> Result<(), String> {
    Ok(())
}
#[cfg(not(windows))]
pub fn affinity(_window: &WebviewWindow) -> Result<Option<u32>, String> {
    Ok(None)
}
#[cfg(not(windows))]
pub fn layered(_window: &WebviewWindow) -> Result<Option<bool>, String> {
    Ok(None)
}
#[cfg(not(windows))]
pub fn make_layered(_window: &WebviewWindow) -> Result<(), String> {
    Ok(())
}

pub fn clamp_position(
    window: &WebviewWindow,
    x: i32,
    y: i32,
) -> Result<PhysicalPosition<i32>, String> {
    clamp_position_near(window, window, x, y)
}

pub fn clamp_position_near(
    window: &WebviewWindow,
    anchor: &WebviewWindow,
    x: i32,
    y: i32,
) -> Result<PhysicalPosition<i32>, String> {
    let monitor = anchor
        .current_monitor()
        .map_err(|e| e.to_string())?
        .or(anchor.primary_monitor().map_err(|e| e.to_string())?)
        .ok_or("No available monitor")?;
    let area = monitor.work_area();
    let size = window.outer_size().map_err(|e| e.to_string())?;
    Ok(PhysicalPosition::new(
        clamp_axis(x, area.position.x, area.size.width, size.width),
        clamp_axis(y, area.position.y, area.size.height, size.height),
    ))
}

fn clamp_axis(value: i32, start: i32, area_size: u32, window_size: u32) -> i32 {
    let end = i64::from(start) + (i64::from(area_size) - i64::from(window_size)).max(0);
    i64::from(value)
        .clamp(i64::from(start), end)
        .clamp(i64::from(i32::MIN), i64::from(i32::MAX)) as i32
}

pub fn move_by(window: &WebviewWindow, dx: i32, dy: i32) -> Result<(), String> {
    let position = window.outer_position().map_err(|e| e.to_string())?;
    let next = clamp_position(
        window,
        position.x.saturating_add(dx),
        position.y.saturating_add(dy),
    )?;
    window.set_position(next).map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::clamp_axis;

    #[test]
    fn clamp_handles_negative_monitors_and_oversized_windows() {
        assert_eq!(clamp_axis(-1000, -1920, 1920, 68), -1000);
        assert_eq!(clamp_axis(100, -1920, 1920, 68), -68);
        assert_eq!(clamp_axis(200, 10, 100, 200), 10);
    }
}
