# Tauri visibility test

An isolated Windows-only test of Tauri 2 capture exclusion before and after hiding a window. It does not replace the Electron prototype or connect to Resume Studio.

## Run

From this directory, run `npm install` once, then `npm start`. The window starts with protection **off** and has a conspicuous magenta pattern.

Run `npm run selftest` for an unattended Windows check. It prints the initial, protected and after-hide/show affinity values, then closes. Expected: `Ok(0)`, then `Ok(17)`, then `Ok(17)`, with the layered window style still enabled after hide/show. This is an OS setting check, not a screen-share result.

## Compare

1. Start a video call with a second participant and share the **whole screen**. Ask what they see; with protection off, the pattern should be visible.
2. Click **Turn protection on**. The Windows affinity readback should be `0x11`. Ask whether the pattern disappeared entirely or was replaced by a black rectangle.
3. Click **Hide for 1 second, then show**. The app restores automatically. Check the affinity readback and ask the participant again. Repeat the cycle several times.
4. Click **Turn protection off** and confirm that the pattern reappears in the share.

To test the reported workaround, restart the app so the earlier native hide/show cannot affect the result. Turn protection on, then click **Move off-screen for 1 second, then restore (experimental)** without using **Hide** in that run. It parks beyond all currently connected monitors, keeps the window logically visible, and restores its original physical position; if that fails, it tries to center the window. Compare the actual shared image before and after. An unchanged `0x11` does not count as a visual pass. Do not adopt this as the app's hide behavior until it passes repeatedly in the intended sharing app and monitor setup. Changing monitors while parked needs a separate recovery test.

`0x11` means Windows reports `WDA_EXCLUDEFROMCAPTURE`; `0x1` means the content may appear black in capture; `0x0` is unprotected. These values cannot prove what every recorder sees. Test the exact meeting app and sharing mode you intend to use. A camera aimed at the screen is unaffected.

## Observed visual result

The original Tauri test showed a black rectangle after protected hide/show and after the off-screen move test, despite affinity `0x11`. Tao rewrote the outer window's extended style during hide/show, removing `WS_EX_LAYERED`. This test now preserves that style during the change, rather than restoring it after the window appears. On December 8, 2026, the user confirmed that the updated Tauri window no longer showed the black rectangle in the requested Snipping Tool check after protected hide/show. The self-test also confirms that the layered style and affinity `0x11` survive the transition. A Teams whole-screen share and other capture modes remain unverified; do not treat the OS self-test as a substitute for those visual checks.
