# AI Project State

## Project Overview
App Panel is a lightweight, auto-hiding secondary dock/launchbar for Windows 11 (Python + PySide6 + `ctypes` Win32). It attaches to the outer right edge of the rightmost monitor and acts as a **curated, user-reorderable launchbar / app switcher** — it never populates with arbitrary running windows. Python-only, installs from pre-compiled wheels, runs in a local `venv`.

## Stack & Architecture
- Python 3.12, PySide6 (Qt 6), built-in `ctypes` Win32. No Rust/C++/VS Build Tools.
- Dependency: `PySide6>=6.6,<7` (pre-compiled wheels).
- Entry: `launch.bat` (venv bootstrap + silent `pythonw` launch) → `main.py`.
- Flow: `config.json` → `load_config()` → `AppPanelDock` icons. A 35 ms `QTimer` polls the cursor via Win32 and drives a hidden→opening→visible→closing state machine. Icon click → launch-or-switch via `EnumWindows`/`QueryFullProcessImageNameW`.

### Files
- `main.py` — dock window, polling state machine, slide animation, launch/switch, active-pill, runtime add/remove, `--selftest`.
- `win32_utils.py` — ctypes helpers: monitors, cursor, mouse-button state, window/process/title enumeration, DWM dark mode, icon/exe resolution, launch.
- `config.json` — curated program list (3 entries: OmniHub + clipster `.bat` launchers + File Explorer).
- `requirements.txt`, `launch.bat`, `venv/`.

## Status & Constraints
- Complete and verified. `main.py --selftest` passes; reveal/retract/positioning verified on a dual-monitor setup (right monitor 2560×1080 at x=2560). Drag-reorder and custom-tooltip logic verified with offscreen Qt tests. Version `0.1.1.5` (single source: `__version__` in `main.py`). No known blockers.

## Decisions & Gotchas
- **DPI:** Win32 coords are physical px. Panel width = `PANEL_WIDTH_LOGICAL * monitor_dpi`; DPI from `GetDeviceCaps(LOGPIXELSX)` via a `CreateDCW("DISPLAY", device)` DC — NOT `QScreen.name()`.
- **Monitor detection:** `EnumDisplayMonitors` delivered a NULL `HMONITOR` on this machine, so `get_rightmost_monitor()` uses virtual-screen metrics + `MonitorFromPoint` + `GetMonitorInfoW`.
- **venv launcher quirk:** `venv\Scripts\pythonw.exe`/`python.exe` are launcher stubs that delegate to the base interpreter, producing a wrapper + worker process pair. Benign — explains two `pythonw` entries; only one process runs the dock.
- **Anti-scrollbar:** trigger = outermost 2 px of the right monitor, vertically limited to the middle 50% of height; suppressed while L/R mouse button held (`GetAsyncKeyState`).
- **`.bat`/`.cmd` entries:** run as `cmd.exe`/child process, so they never match their own name. Launch-or-switch + active pill need a `title` (preferred — precise) or a `match` naming the real target process. Icon order: same-name `.ico` → `favicon.ico` → shell icon.
- **Title matching:** `find_window_for_title`/`list_window_titles` compare `GetWindowTextW` case-insensitively. OmniHub (Tkinter `root.title("OmniHub")`) is the reference case: exe-match misses (its processes are cmd/python), title-match works.
- **Runtime editing (v0.1.1.0–0.1.1.2):** panel menu → **Add app** (`QFileDialog` → append + `save_config`); per-icon right-click (`_AppButton.contextMenuEvent`) → **Set Title** and **Remove from panel**. **Set Title** builds an explicit `QInputDialog` raised with `WindowStaysOnTopHint`, centered on the dock's monitor, and freezes hover polling while open — so the topmost dock never covers it and a retract can't hide it. Echo-mode setter is `setTextEchoMode`. `save_config` writes only user-editable keys (name/exe/icon/title/match), best-effort (OSError swallowed). `_items` are `(row, pill, entry)` tuples. `win32.launch()` uses `os.startfile` for `.lnk`. Title can't be auto-detected reliably; entered manually and **required for `.bat`/`.cmd` launchers** so click-again switches instead of relaunching.
- **Drag reorder (v0.1.1.3):** hand-rolled drag on `_AppButton` (not QDrag): press → ≥6 px move starts `dock._begin_drag`; `_update_drag` finds the row under the cursor (global-Y containment, skips the dragged entry) and calls `_move_item(entry, target_index)`, which pops/reinserts the row+pill+entry in both `_items` and `_entries` and re-inserts the widget at layout index `target_index + 1` (layout is `[stretch, rows…, stretch]`). Live move-on-crossing is oscillation-free (after a move the cursor sits inside the dragged row, which is skipped). The click that ends a drag is swallowed by `_on_icon_clicked` checking `_drag_entry is not None`; release still calls `super().mouseReleaseEvent()` so the button resets its pressed state. `_poll_visible` freezes retract while `_drag_entry` is set. Only if the `id()` list changed at `_end_drag` is `save_config` called. Pills travel with entries.
- **Icon tooltip (v0.1.1.5):** Qt's built-in tooltip is a non-topmost popup placed below the icon — inside the always-on-top dock's own rectangle — so it renders hidden behind the panel. Fix: custom `_HoverTip(QLabel)` topmost label (`WindowStaysOnTopHint`, mouse-transparent), shown after 400 ms hover via `_schedule_tip`/`_tip_timer` on `_AppButton` enter/leave, positioned with its right edge 8 px left of the dock, centred on the icon. Text: `title` if set, else `name`. Cancelled on leave/retract/drag-start/hidden. Do NOT restore `setToolTip` on buttons.
- **No DWM acrylic:** its square tinted rectangle shows through the rounded corner notches against light backgrounds. Only `DWMWA_USE_IMMERSIVE_DARK_MODE` remains. Left-only 12 px rounded corners via a custom-painted `_Panel` (QSS can't do per-corner radii).
- **Qt.Tool** keeps the dock out of Alt+Tab and the taskbar; `WA_TranslucentBackground` + rounded custom-painted panel.
- **Test gotcha:** hand-rolled minimal ICOs don't render in Qt (null pixmap) — write test icons with `QImage.save(path, "ICO")`.

## Immediate Next Actions
1. User runs `launch.bat`; hover the right monitor's outer edge (middle 50% of height) ~200 ms to reveal.
2. Optional future work: single-instance guard, tray/exit control, per-monitor DPI re-check on display changes.