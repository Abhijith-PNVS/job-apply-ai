# Capture Protection Test

A deliberately visible, local-only Electron window for comparing ordinary capture with Electron's window content-protection setting. It does not connect to an AI service, capture the screen itself, or interact with the job-application workflow.

## Run

From this directory, install dependencies and start the app:

```powershell
npm ci
npm start
```

Use `npm test` for the controller tests. The app starts with protection **off** so you can establish a baseline. Use the switch to request protection on or off. The status is read back from `BrowserWindow.isContentProtected()`.

**Appearance:** choose Light or Dark, then one of four text-color swatches in the app. The choice is saved locally and also styles the floating icon. It changes only the interface, not capture protection.

With the main window focused, press **Ctrl+Shift+-** to decrease text size and **Ctrl+Shift++** (the Equal key) to increase it again. Text size resets when the app restarts.

On Windows, the test window has no taskbar button and cannot be minimized. Click **Collapse to floating icon** to replace it with a circular icon that stays above normal windows. Drag it to move it within the current display, or click it to restore and focus the window. The icon is not a system-tray icon and has no taskbar button. Close the main window with the title-bar **X** or Alt+F4. This taskbar setting is separate from capture protection and does not hide the app from Task Manager. macOS main-window behavior is unchanged.

The floating icon follows the current capture-protection setting. With protection **off**, it can appear in a screen share; with protection **on**, the app requests exclusion for the icon before showing it. If that setting cannot be applied, the main window is restored instead. A video-call app may still capture either window, so verify your exact setup.

The protected Electron test initially appeared as a black rectangle after hide/show. With an opaque layered main window (`opacity: 1`), the user confirmed that this capture check passed. The separate Tauri test also passed the requested Snipping Tool check after its window-style fix. Neither result establishes what a participant sees in every video-call sharing mode; do not infer clean exclusion from the switch or an OS status check alone.

Windows-wide shortcuts (also work while another app has focus):

- **Ctrl+Alt+Shift+H** hides the main window or shows and focuses it again. If collapsed, it restores the main window and hides the floating icon.
- **Ctrl+Alt+Shift+P** toggles capture protection. The status in the window updates when this shortcut is pressed.
- **Ctrl+Alt+Shift+C** collapses the window to the icon or restores it.
- **Ctrl+Shift+Up/Down/Left/Right** moves the visible window or collapsed icon 24 pixels within the current display. These fixed global keys take over the same text-selection shortcuts in other apps while this app runs.

The window starts visible. Its shortcut status appears inside the window. To change one, select its button in **Windows shortcuts**, wait for the recording prompt, and press two or three modifiers with a letter, digit, or F-key (for example, Ctrl+Alt+Shift+C). Select **Save shortcuts** to apply it; Escape cancels recording. The app temporarily unregisters its own shortcuts while recording so pressing an old combination does not activate it. Changes are stored locally for the next launch. The three combinations must be distinct; if a new combination is invalid or already owned by another app, the current shortcuts remain in place. If the show/hide shortcut cannot register, the window will not hide. Closing the app unregisters its shortcuts. The shortcuts are Windows-only.

## Check the actual share

1. In your chosen video-call app, start a test call with a second participant and share the screen or window you intend to use.
2. With protection **off**, confirm the colored test pattern is visible to the participant.
3. Turn protection **on**, wait briefly for the desktop composition to update, and ask the participant whether the pattern disappeared. Try each capture mode you expect to use.
4. Turn protection **off** again and confirm the pattern returns. If the result is inconsistent, do not rely on exclusion for that setup.

The app only checks that the setting is enabled; it cannot guarantee exclusion from every recorder or call app. A physical camera can always see the display. On Windows, Electron maps this setting to `WDA_EXCLUDEFROMCAPTURE`; Windows 10 version 2004 or later excludes the window, while older Windows versions may show a black region. On macOS, newer ScreenCaptureKit apps may still capture protected windows. See [Electron's BrowserWindow documentation](https://www.electronjs.org/docs/latest/api/browser-window/#winsetcontentprotectionenable).
