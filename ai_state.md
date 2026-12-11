# AI Project State

## Project Overview
App Panel is a lightweight, auto-hiding secondary dock/launchbar for Windows 11 (Python + PySide6 + `ctypes` Win32). It attaches to the outer right edge of the rightmost monitor and acts as a **curated, fixed-order launchbar / app switcher** — it never populates with arbitrary running windows. Target: a fast, isolated, no-compiler tool that installs from pre-compiled wheels only.

## Stack & Architecture
- **Language/Framework:** Python 3.12, PySide6 (Qt 6), built-in `ctypes` Win32. No Rust/C++/VS Build Tools.
- **Core Dependencies:** `PySide6>=6.6,<7` (pre-compiled wheels).
- **Entrypoints:** `launch.bat` (venv bootstrap + silent `pythonw` launch) → `main.py`.
- **Data Flow:** `config.json` → `load_config()` → `AppPanelDock` icons. A 35 ms `QTimer` polls the cursor via Win32 and drives a hidden→opening→visible→closing state machine. Icon click → launch-or-switch via `EnumWindows`/`QueryFullProcessImageNameW`.

### Files
- `main.py` — dock window, polling state machine, slide animation (`QPropertyAnimation` on a `slide` Property), launch/switch, active-pill indicator, `--selftest`.
- `win32_utils.py` — ctypes helpers: monitor metrics, cursor, mouse-button state, window/process/title enumeration, DWM dark mode, icon/exe resolution, launch.
- `config.json` — curated program list (currently 6 entries: user's OmniHub `.bat` launcher + 5 samples).
- `requirements.txt`, `launch.bat`, `venv/` (created on first run).

## Status & Constraints
- **Current Status:** Complete and verified. `main.py --selftest` passes; end-to-end reveal/retract/positioning verified on a dual-monitor setup (right monitor 2560×1080 at x=2560). `launch.bat` runs the dock silently with venv-isolated packages.
- **Known Blockers / Constraints:** None blocking. Version is `0.1.0.7` (single source: `__version__` in `main.py`).

## Decisions & Gotchas
- **DPI:** all Win32 coords are physical px (Qt sets per-monitor DPI awareness). Panel width is `PANEL_WIDTH_LOGICAL * monitor_dpi`; monitor DPI comes from `GetDeviceCaps(LOGPIXELSX)` via a `CreateDCW("DISPLAY", device)` DC — NOT from `QScreen.name()` (Qt returns friendly names like "LG ULTRAWIDE", not device paths).
- **Monitor detection:** `EnumDisplayMonitors` callback delivered a NULL `HMONITOR` on this machine, so `get_rightmost_monitor()` uses virtual-screen metrics + `MonitorFromPoint` + `GetMonitorInfoW` instead. Verified correct.
- **Window positioning:** uses `SetWindowPos` with physical px (bypasses Qt logical-px scaling) so the dock sits exactly flush to the edge; verified rect matches computed panel rect.
- **venv launcher quirk:** on this machine `venv\Scripts\pythonw.exe`/`python.exe` are larger launcher stubs (~258/270 KB vs base ~102 KB) that delegate to the base interpreter while injecting `venv\Lib\site-packages`. Result: a wrapper process + a worker process; the worker loads PySide6/shiboken6 **from the venv**, so isolation is intact and only one process runs the dock. Benign, but explains two `pythonw` entries in the process list.
- **Anti-scrollbar:** trigger = outermost 2 px of right monitor, vertically limited to the dock's centered Y-range (middle 50% of height); suppressed while L/R mouse button held (`GetAsyncKeyState`).
- **Stub launchers:** `calc.exe`→`Calculator.exe`, `wt.exe`→`WindowsTerminal.exe`; config `match` lists extra process names for switch/active detection.
- **`.bat`/`.cmd` entries:** launch and icon resolution work as-is (verified empirically). A `.bat` runs as `cmd.exe`/child process, so it never matches its own window name — launch-or-switch and the active pill need either a `match` entry naming the real target process, or (preferred, v0.1.0.7) a `title` entry matching the app's window title. Title matching avoids false positives when the child process name is generic (e.g. `python.exe` is always running). Icon: same-name `.ico` → `favicon.ico` → shell icon.
- **Title matching (v0.1.0.7):** `win32.find_window_for_title()` / `list_window_titles()` iterate top-level windows and compare `GetWindowTextW` case-insensitively. Used by `_launch_or_switch` (after exe-based match misses) and `_refresh_active_state` (only polled if any entry has a title). OmniHub (Tkinter, `root.title("OmniHub")`) is the reference case: exe-based matching misses (its processes are `cmd.exe`/`python.exe`), title matching finds hwnd 592676 and drives the active pill.
- **Qt.Tool** keeps the dock out of Alt+Tab and the taskbar; `WA_TranslucentBackground` + rounded custom-painted panel. **No DWM acrylic backdrop** (removed in v0.1.0.5): the backdrop's square tinted rectangle showed through the rounded corner notches as square halos against light backgrounds — diagnosed by pixel-sampling the corner notch over a white window vs a dark window (notch read `(32,32,32)` over white = backdrop, not transparency). Only `DWMWA_USE_IMMERSIVE_DARK_MODE` remains.

## Latest Session Delta
- Built the full app (`main.py`, `win32_utils.py`, `config.json`, `requirements.txt`, `launch.bat`), created `venv`, installed PySide6 6.12.1.
- Fixed `QFileIconProvider` import (QtWidgets, not QtGui) and the `slide` Property definition order.
- Replaced broken `EnumDisplayMonitors` monitor detection with `MonitorFromPoint`/`GetMonitorInfoW`; added GDI-based monitor DPI.
- Verified: selftest, e2e reveal/retract/positioning, and `launch.bat` venv isolation.
- Added `favicon.ico` auto-detection next to `exe` in `_icon_for` (v0.1.0.1); documented `.bat` behavior + `match` guidance in README; empirically verified `.bat` launch, icon, and switch-instead-of-relaunch behavior.
- Added right-click context menu with "Close App Panel" (v0.1.0.2): `contextMenuEvent` on the dock builds the menu, pauses `_poll_timer` during `menu.exec()` (so the dock doesn't retract under the menu), resumes after. Verified via simulated context-menu event + Close click → app exits; self-test passes at 0.1.0.2.
- Replaced QSS panel styling with a custom-painted `_Panel` widget (v0.1.0.3): rounded corners on the **left side only** (right edge flush to monitor edge; QSS can't do per-corner radii). Verified by screen-capturing the dock corners (launch dock, `SetCursorPos` into hotzone, `CopyFromScreen`, zoom). Self-test passes at 0.1.0.3.
- Raised corner radius 8→12 px (v0.1.0.4): user reported 8 px too subtle at 100% scale (zoomed capture proved it *was* rendering, so it was perception, not a bug); 12 px chosen via prompt.
- Removed DWM acrylic backdrop (v0.1.0.5): user reported square corners against light backgrounds only; pixel-grid diagnosis showed the corner notch rendering the backdrop's square dark tint `(32,32,32)` over white instead of transparency. Verified rounded notches on both white and dark backgrounds after removal; self-test passes at 0.1.0.5.
- Icon auto-detection extended (v0.1.0.6): a same-name `.ico` next to `exe` (`omnihub.bat` → `omnihub.ico`) is checked **before** `favicon.ico`; verified via pixel-signature test (same-name wins when both exist, favicon fallback, shell fallback). Note: hand-rolled minimal ICOs don't render in Qt — test icons must be written with `QImage.save(path, "ICO")`.
- Launch-or-switch for `.bat` launchers (v0.1.0.7): added optional `title` config field; `_launch_or_switch` falls back to `find_window_for_title`, `_refresh_active_state` lights the pill if a window with that title exists. User's OmniHub entry got `"title": "OmniHub"`; verified against the live window (exe-match misses as expected, title-match finds hwnd, negative title returns None). Dock restarted; self-test passes at 0.1.0.7; README documents the `title` field.

## Immediate Next Actions
1. User double-clicks `launch.bat` to run the dock; hover the right monitor's outer edge (middle 50% of height) for ~200 ms to reveal.
2. Optional future work: single-instance guard, tray/exit control, per-monitor DPI re-check on display changes.
