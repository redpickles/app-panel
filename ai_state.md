# AI Project State

## Project Overview
App Panel is a lightweight, auto-hiding secondary dock/launchbar for Windows 11 (Python + PySide6 + `ctypes` Win32). It hugs **the outer edge of a chosen monitor** (any connected screen; default: right edge of the rightmost screen) and acts as a **curated launchbar** — never populated with arbitrary windows. Inner-seam positions are forbidden (v0.1.2.0); full multi-screen support in v0.2.0.0.

## Stack & Architecture
- Python 3.12, PySide6 (Qt 6), built-in `ctypes` Win32. No Rust/C++/VS Build Tools; installs from pre-compiled wheels. Dependency: `PySide6>=6.6,<7`.
- Entry: `launch.bat` (venv bootstrap + silent `pythonw` launch) → `main.py`.
- Flow: `config.json` → `load_config()` / `load_settings()` → `AppPanelDock`. A 35 ms `QTimer` polls the cursor via Win32, driving a hidden→opening→visible→closing state machine. Icon click → launch-or-switch via `EnumWindows`/`QueryFullProcessImageNameW`.

### Files
- `main.py` — dock window, polling state machine, animation, launch/switch, active-pill, runtime add/remove, Settings modal, `--selftest`.
- `win32_utils.py` — ctypes helpers: monitor enumeration, virtual-screen metrics, cursor/mouse state, window/process/title enumeration, DWM dark mode, icons, launch.
- `config.json` — user's live program list (untracked; preserve it). `config.json.example` — shipped template.
- `requirements.txt`, `launch.bat`, `venv/`.

## Status & Constraints
- Verified. `main.py --selftest` passes at `0.2.0.1` (`__version__` single source). Offscreen suite `%TEMP%\opencode\hotzone_test.py` (56 checks, all passing; recipe in `docs/docking.md`) + `%TEMP%\opencode\opacity_test.py` (opacity settings/panel-paint smoke test). No known blockers.

## Decisions & Gotchas
- **DPI:** Win32 coords are physical px. Panel width = `PANEL_WIDTH_LOGICAL * monitor_dpi`; DPI via `GetDeviceCaps(LOGPIXELSX)` through a `CreateDCW("DISPLAY", device)` DC — NOT `QScreen.name()`.
- **Monitor detection:** `EnumDisplayMonitors` returns NULL handles here, so `get_monitors()` grid-samples the virtual screen (24×24) via `MonitorFromPoint` + `GetMonitorInfoW`, cached by virtual-screen metrics; don't mutate the result. Primary = `MONITORINFOF_PRIMARY` (fallback: monitor at 0,0); secondary = nearest non-primary. `get_rightmost_monitor()` is legacy.
- **Docking position (v0.2.0.0, device-based):** `settings.dock_side` + `settings.dock_device`; legacy `dock_screen` migrated on load. Seam lockout, startup normalization, live re-anchoring, dynamic Settings radios. Full details: **`docs/docking.md`**.
- **venv launcher quirk:** `venv\Scripts\pythonw.exe`/`python.exe` are stubs delegating to the base interpreter (wrapper + worker). Benign — only one process runs the dock.
- **Anti-scrollbar:** trigger = outermost 2 px of the dock's flush edge, **clamped to the docked monitor** (v0.1.1.9: an unclamped one-sided strip covered the whole neighbor screen at an inner boundary → oscillation); vertically limited to the dock's centered range (`bar_height_pct`); suppressed while L/R mouse button held (`GetAsyncKeyState`).
- **`.bat`/`.cmd` entries:** run as `cmd.exe`/child processes, never matching their own name; switch/active-pill need `title` (precise) or `match` naming the real process (`title` **required** for `.bat`). Icon order: same-name `.ico` → `favicon.ico` → shell icon. `win32.launch()` uses `os.startfile` for `.lnk`.
- **Title matching:** `find_window_for_title`/`list_window_titles` compare `GetWindowTextW` case-insensitively. OmniHub (Tkinter) is the reference case: exe-match misses, title-match works.
- **Runtime editing:** panel menu → **Add app**; per-icon right-click → **Set Title** / **Remove from panel**. Dialogs: topmost, centered on the dock's monitor, polling frozen. `save_config` is read-modify-write, writes only user-editable keys, best-effort (OSError swallowed).
- **Drag reorder (v0.1.1.3):** hand-rolled drag on `_AppButton` (not QDrag): ≥6 px move starts `_begin_drag`; row under cursor → `_move_item` pops/reinserts; widget reinserted at `target_index + 1`. Drag-end click swallowed; retract frozen mid-drag.
- **Settings modal (v0.1.1.6/7, opacity v0.2.0.1):** panel menu → **Settings** → `_SettingsDialog` (topmost, centered on the dock's monitor, polling frozen). Bar-height slider 25–90% (default 50) → `dock.set_bar_height()` applies **live**; panel-opacity slider 20–100% (default 84 ≈ original hardcoded alpha 215/255) → `dock.set_panel_opacity()` applies **live** — only `_Panel`'s painted background alpha changes (`opacity_pct` attr); icons/pill/border keep their colors. Each slider has its own `QStyle.SP_BrowserReload` reset icon. Docking position radios from `dock_options()` (seam ones disabled) → `dock.set_dock_position(side, device)`. Persists on close only if `self._settings != original`. `load_settings` clamps/normalizes all values. See `docs/docking.md`.
- **Icon tooltip (v0.1.1.5):** Qt tooltips render behind the always-on-top dock → custom `_HoverTip(QLabel)` (topmost, mouse-transparent): 400 ms hover, 8 px inside the dock's inward edge; text is `title` or `name`; cancelled on leave/retract/drag/hidden. Do NOT restore `setToolTip` on buttons.
- **Qt.Tool** keeps the dock out of Alt+Tab and the taskbar; `WA_TranslucentBackground` + per-side 12 px rounded corners via custom-painted `_Panel` (QSS can't do per-corner radii). **No DWM acrylic** (square tint shows through corner notches); only `DWMWA_USE_IMMERSIVE_DARK_MODE` remains.
- **Paint edges (v0.1.1.8):** `_Panel.paintEvent` must reach the EXCLUSIVE edges (`rect.right()+1` / `rect.bottom()+1`); `QRect.right()` is inclusive — using it directly leaves a 1 px gap at the flush monitor edge. Fixed; verified live.
- **Test gotcha:** hand-rolled minimal ICOs don't render in Qt (null pixmap) — write test icons with `QImage.save(path, "ICO")`. Live-edge probes must re-pin the cursor each tick.

## Immediate Next Actions
1. Restart the dock (running instance is stale, pre-0.2.0.1) via right-click → Close App Panel → `launch.bat`; verify in **Settings** that every screen × edge is listed, seams grayed out (2-monitor layout: only `Left edge — Primary` and `Right edge — Right of primary` selectable), and the new **Panel opacity** slider (default 84%) applies live with its ↻ reset. The live `config.json` still holds legacy `dock_screen` — it migrates on load; never rewrite it manually.
2. Optional: wider inner-edge strip; single-instance guard; tray/exit control; per-monitor DPI re-check on display changes.
3. Known limitation (details in `docs/docking.md`): the `get_monitors()` cache is keyed by virtual-screen bbox, so a same-bbox rearrangement leaves it stale until restart.
