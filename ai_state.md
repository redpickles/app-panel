# AI Project State

## Project Overview
App Panel is a lightweight, auto-hiding secondary dock/launchbar for Windows 11 (Python + PySide6 + `ctypes` Win32). It attaches to the outer right edge of the rightmost monitor and acts as a **curated, user-reorderable launchbar / app switcher** — it never populates with arbitrary running windows. Python-only, installs from pre-compiled wheels, runs in a local `venv`.

## Stack & Architecture
- Python 3.12, PySide6 (Qt 6), built-in `ctypes` Win32. No Rust/C++/VS Build Tools.
- Dependency: `PySide6>=6.6,<7` (pre-compiled wheels).
- Entry: `launch.bat` (venv bootstrap + silent `pythonw` launch) → `main.py`.
- Flow: `config.json` (`programs` + `settings`) → `load_config()` / `load_settings()` → `AppPanelDock` icons. A 35 ms `QTimer` polls the cursor via Win32 and drives a hidden→opening→visible→closing state machine. Icon click → launch-or-switch via `EnumWindows`/`QueryFullProcessImageNameW`.

### Files
- `main.py` — dock window, polling state machine, slide animation, launch/switch, active-pill, runtime add/remove, Settings modal (bar-height slider), `--selftest`.
- `win32_utils.py` — ctypes helpers: monitors, cursor, mouse-button state, window/process/title enumeration, DWM dark mode, icon/exe resolution, launch.
- `config.json` — curated program list (3 entries: OmniHub + clipster `.bat` launchers + File Explorer).
- `requirements.txt`, `launch.bat`, `venv/`.

## Status & Constraints
- Verified. `main.py --selftest` passes; reveal/retract/positioning verified on a dual-monitor setup (right monitor 2560×1080 at x=2560). Drag-reorder, tooltip, and settings-modal logic verified with offscreen Qt tests. Version `0.1.1.6` (single source: `__version__` in `main.py`). No known blockers.

## Decisions & Gotchas
- **DPI:** Win32 coords are physical px. Panel width = `PANEL_WIDTH_LOGICAL * monitor_dpi`; DPI from `GetDeviceCaps(LOGPIXELSX)` via a `CreateDCW("DISPLAY", device)` DC — NOT `QScreen.name()`.
- **Monitor detection:** `EnumDisplayMonitors` delivered a NULL `HMONITOR` on this machine, so `get_rightmost_monitor()` uses virtual-screen metrics + `MonitorFromPoint` + `GetMonitorInfoW`.
- **venv launcher quirk:** `venv\Scripts\pythonw.exe`/`python.exe` are launcher stubs delegating to the base interpreter, producing a wrapper + worker process pair. Benign — explains two `pythonw` entries; only one process runs the dock.
- **Anti-scrollbar:** trigger = outermost 2 px of the right monitor, vertically limited to the dock's centered range (`bar_height_pct`); suppressed while L/R mouse button held (`GetAsyncKeyState`).
- **`.bat`/`.cmd` entries:** run as `cmd.exe`/child process, so they never match their own name. Launch-or-switch + active pill need a `title` (preferred — precise) or a `match` naming the real target process. Icon order: same-name `.ico` → `favicon.ico` → shell icon.
- **Title matching:** `find_window_for_title`/`list_window_titles` compare `GetWindowTextW` case-insensitively. OmniHub (Tkinter `root.title("OmniHub")`) is the reference case: exe-match misses (its processes are cmd/python), title-match works.
- **Runtime editing (v0.1.1.0–0.1.1.2):** panel menu → **Add app** (`QFileDialog` → append + persist); per-icon right-click → **Set Title** / **Remove from panel**. **Set Title** raises an explicit `QInputDialog` (`WindowStaysOnTopHint`, centered on the dock's monitor, hover-polling frozen while open) so the topmost dock can't cover it and a retract can't hide it. `save_config` writes only user-editable keys, best-effort (OSError swallowed). `_items` are `(row, pill, entry)` tuples; `win32.launch()` uses `os.startfile` for `.lnk`. Title is manual and **required for `.bat`/`.cmd` launchers** so click-again switches instead of relaunching.
- **Drag reorder (v0.1.1.3):** hand-rolled drag on `_AppButton` (not QDrag): press → ≥6 px move starts `dock._begin_drag`; `_update_drag` finds the row under the cursor (global-Y containment, skips the dragged entry) and calls `_move_item(entry, target_index)`, popping/reinserting row+pill+entry in `_items`/`_entries` and re-inserting the widget at layout index `target_index + 1` (layout `[stretch, rows…, stretch]`). The click ending a drag is swallowed; retract is frozen mid-drag; `save_config` only if the order changed; pills travel with entries.
- **Settings modal (v0.1.1.6):** panel menu → **Settings** (right after Add app) → `_SettingsDialog` (topmost, centered on the dock's monitor, polling frozen like Set Title). Bar-height slider 25–90% of monitor height (default 50): `valueChanged` → `dock.set_bar_height()` applies **live** (recompute geometry + reposition — required since polling is frozen). Reset icon = `QStyle.SP_BrowserReload`. Persists on close only if changed. Config: `save_config` is read-modify-write (preserves unmanaged keys; keeps `settings` when not passed); `load_settings` clamps `bar_height_pct`; `_update_geometry` uses it instead of hardcoded middle-50% (hotzone follows bar height).
- **Icon tooltip (v0.1.1.5):** Qt's built-in tooltip renders behind the always-on-top dock, so a custom `_HoverTip(QLabel)` (topmost, mouse-transparent) is used: shown after 400 ms hover (`_schedule_tip`/`_tip_timer`), right edge 8 px left of the dock, centred on the icon; text is `title` or `name`; cancelled on leave/retract/drag/hidden. Do NOT restore `setToolTip` on buttons.
- **No DWM acrylic:** its square tinted rectangle shows through the rounded corner notches against light backgrounds. Only `DWMWA_USE_IMMERSIVE_DARK_MODE` remains. Left-only 12 px rounded corners via a custom-painted `_Panel` (QSS can't do per-corner radii).
- **Qt.Tool** keeps the dock out of Alt+Tab and the taskbar; `WA_TranslucentBackground` + rounded custom-painted panel.
- **Test gotcha:** hand-rolled minimal ICOs don't render in Qt (null pixmap) — write test icons with `QImage.save(path, "ICO")`.

## Immediate Next Actions
1. User runs `launch.bat`; hover the right monitor's outer edge (middle vertical range, default 50% of height) ~200 ms to reveal.
2. Optional future work: single-instance guard, tray/exit control, per-monitor DPI re-check on display changes.