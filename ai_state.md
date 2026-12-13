# AI Project State

## Project Overview
App Panel is a lightweight, auto-hiding secondary dock/launchbar for Windows 11 (Python + PySide6 + `ctypes` Win32). It hugs a **chosen edge of a chosen monitor** (left/right × primary/secondary; default: right edge of secondary) and acts as a **curated launchbar / app switcher** — it never populates with arbitrary running windows.

## Stack & Architecture
- Python 3.12, PySide6 (Qt 6), built-in `ctypes` Win32. No Rust/C++/VS Build Tools; installs from pre-compiled wheels. Dependency: `PySide6>=6.6,<7`.
- Entry: `launch.bat` (venv bootstrap + silent `pythonw` launch) → `main.py`.
- Flow: `config.json` → `load_config()` / `load_settings()` → `AppPanelDock` icons. A 35 ms `QTimer` polls the cursor via Win32 and drives a hidden→opening→visible→closing state machine. Icon click → launch-or-switch via `EnumWindows`/`QueryFullProcessImageNameW`.

### Files
- `main.py` — dock window, polling state machine, slide animation, launch/switch, active-pill, runtime add/remove, Settings modal (bar height + docking position), `--selftest`.
- `win32_utils.py` — ctypes helpers: monitor enumeration (primary/secondary/rightmost), cursor, mouse-button state, window/process/title enumeration, DWM dark mode, icon/exe resolution, launch.
- `config.json` — user's live curated program list (untracked; preserve it). `config.json.example` — shipped template.
- `requirements.txt`, `launch.bat`, `venv/`.

## Status & Constraints
- Verified. `main.py --selftest` passes; geometry + live-apply verified with offscreen Qt checks. Version `0.1.1.8` (single source: `__version__` in `main.py`). No known blockers.

## Decisions & Gotchas
- **DPI:** Win32 coords are physical px. Panel width = `PANEL_WIDTH_LOGICAL * monitor_dpi`; DPI via `GetDeviceCaps(LOGPIXELSX)` through a `CreateDCW("DISPLAY", device)` DC — NOT `QScreen.name()`.
- **Monitor detection:** `EnumDisplayMonitors` returns NULL handles here, so `get_monitors()` grid-samples the virtual screen (24×24) via `MonitorFromPoint` + `GetMonitorInfoW`, cached by virtual-screen metrics; don't mutate the result. Primary = `MONITORINFOF_PRIMARY` (fallback: monitor at 0,0); secondary = nearest non-primary, falls back to primary. `get_rightmost_monitor()` is legacy.
- **Docking position (v0.1.1.7):** `settings.dock_side` (`left`/`right`, default right) + `settings.dock_screen` (`primary`/`secondary`, default secondary). `_Panel.side` rounds corners opposite the flush edge; `_resolve_monitor()` picks the monitor, `_apply_geometry()` recomputes + repositions live. Left-dock hidden position sits over the neighbor monitor (slide briefly crosses the boundary — accepted). Hotzone follows the docked edge; tooltip shows inward (`show_at_left` when docked left).
- **venv launcher quirk:** `venv\Scripts\pythonw.exe`/`python.exe` are stubs delegating to the base interpreter (wrapper + worker pair). Benign — only one process runs the dock.
- **Anti-scrollbar:** trigger = outermost 2 px of the dock's flush edge, vertically limited to the dock's centered range (`bar_height_pct`); suppressed while L/R mouse button held (`GetAsyncKeyState`).
- **`.bat`/`.cmd` entries:** run as `cmd.exe`/child processes, never matching their own name; switch/active-pill need `title` (precise) or `match` naming the real process (`title` is **required** for these). Icon order: same-name `.ico` → `favicon.ico` → shell icon. `win32.launch()` uses `os.startfile` for `.lnk`.
- **Title matching:** `find_window_for_title`/`list_window_titles` compare `GetWindowTextW` case-insensitively. OmniHub (Tkinter) is the reference case: exe-match misses, title-match works.
- **Runtime editing:** panel menu → **Add app**; per-icon right-click → **Set Title** / **Remove from panel**. Dialogs: topmost, centered on the dock's monitor, hover-polling frozen. `save_config` is read-modify-write, writes only user-editable keys, best-effort (OSError swallowed). `_items` are `(row, pill, entry)` tuples.
- **Drag reorder (v0.1.1.3):** hand-rolled drag on `_AppButton` (not QDrag): press → ≥6 px move starts `_begin_drag`; `_update_drag` finds the row under the cursor → `_move_item` pops/reinserts row+pill+entry; widget reinserted at layout index `target_index + 1`. Drag-end click swallowed; retract frozen mid-drag.
- **Settings modal (v0.1.1.6/7):** panel menu → **Settings** → `_SettingsDialog` (topmost, centered on the dock's monitor, polling frozen). Bar-height slider 25–90% (default 50) → `dock.set_bar_height()` applies **live**; reset icon = `QStyle.SP_BrowserReload` (height only). Docking-position radios → `dock.set_dock_position(side, screen)` (validates, no-ops when unchanged, flips `_panel.side`, re-geometry). Persists on close only if `self._settings != original` (whole dict). `load_settings` clamps/normalizes all values.
- **Icon tooltip (v0.1.1.5):** Qt tooltips render behind the always-on-top dock → custom `_HoverTip(QLabel)` (topmost, mouse-transparent): shown after 400 ms hover, 8 px inside the dock's inward edge, centred on the icon; text is `title` or `name`; cancelled on leave/retract/drag/hidden. Do NOT restore `setToolTip` on buttons.
- **Qt.Tool** keeps the dock out of Alt+Tab and the taskbar; `WA_TranslucentBackground` + per-side 12 px rounded corners via custom-painted `_Panel` (QSS can't do per-corner radii). **No DWM acrylic** — its square tinted rectangle shows through the corner notches against light backgrounds; only `DWMWA_USE_IMMERSIVE_DARK_MODE` remains.
- **Paint edges (v0.1.1.8):** `_Panel.paintEvent` must reach the EXCLUSIVE edges (`rect.right()+1` / `rect.bottom()+1`); `QRect.right()` is inclusive (width-1). Using it directly leaves the last column/row unfilled → 1 px gap at the flush monitor edge (the 1 px pen, alpha 36, is invisible on light desktops). Fixed; verified live.
- **Test gotcha:** hand-rolled minimal ICOs don't render in Qt (null pixmap) — write test icons with `QImage.save(path, "ICO")`. Live-edge probes must re-pin the cursor each tick (user mouse movement interrupts the dwell).

## Immediate Next Actions
1. Dock is running (v0.1.1.8) with the edge-gap fix verified live; hover the flush edge to reveal.
2. Optional: single-instance guard, tray/exit control, per-monitor DPI re-check on display changes.
