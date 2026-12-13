# Implementation gotchas

Detailed technical notes offloaded from `ai_state.md` (which keeps one-line
summaries). Versions note when a behavior was introduced or fixed.

## Win32 / DPI

- **DPI:** Win32 coords are physical px. Panel width = `PANEL_WIDTH_LOGICAL * monitor_dpi`; DPI via `GetDeviceCaps(LOGPIXELSX)` through a `CreateDCW("DISPLAY", device)` DC — NOT `QScreen.name()`.
- **venv launcher quirk:** `venv\Scripts\pythonw.exe`/`python.exe` are stubs delegating to the base interpreter (wrapper + worker). Benign — only one process runs the dock.

## Monitors

- **Monitor detection:** `EnumDisplayMonitors` returns NULL handles here, so `get_monitors()` grid-samples the virtual screen (24×24) via `MonitorFromPoint` + `GetMonitorInfoW`, cached by virtual-screen metrics; don't mutate the result. Primary = `MONITORINFOF_PRIMARY` (fallback: monitor at 0,0); secondary = nearest non-primary. `get_rightmost_monitor()` is legacy.
- **Cache staleness:** the `get_monitors()` cache is keyed by the virtual-screen bbox, so a same-bbox rearrangement leaves it stale until restart (known limitation).

## Docking / hotzone / painting

- **Anti-scrollbar:** trigger = outermost 2 px of the dock's flush edge, **clamped to the docked monitor** (v0.1.1.9: an unclamped one-sided strip covered the whole neighbor screen at an inner boundary → oscillation); vertically limited to the dock's centered range (`bar_height_pct`); suppressed while L/R mouse button held (`GetAsyncKeyState`).
- **Paint edges (v0.1.1.8):** `_Panel.paintEvent` must reach the EXCLUSIVE edges (`rect.right()+1` / `rect.bottom()+1`); `QRect.right()` is inclusive — using it directly leaves a 1 px gap at the flush monitor edge. Fixed; verified live.
- **Window style:** `Qt.Tool` keeps the dock out of Alt+Tab and the taskbar; `WA_TranslucentBackground` + per-side 12 px rounded corners via custom-painted `_Panel` (QSS can't do per-corner radii). **No DWM acrylic** (square tint shows through corner notches); only `DWMWA_USE_IMMERSIVE_DARK_MODE` remains.
- Docking-position mechanics (seam lockout, re-anchoring, radio labels): `docs/docking.md`.

## Launching / window matching

- **`.bat`/`.cmd` entries:** run as `cmd.exe`/child processes, never matching their own name; switch/active-pill need `title` (precise) or `match` naming the real process (`title` **required** for `.bat`). Icon order: same-name `.ico` → `favicon.ico` → shell icon. `win32.launch()` uses `os.startfile` for `.lnk`.
- **Title matching:** `find_window_for_title`/`list_window_titles` compare `GetWindowTextW` case-insensitively. OmniHub (Tkinter) is the reference case: exe-match misses, title-match works.

## Runtime editing & dialogs

- **Runtime editing:** panel menu → **Add app** (appends to the active profile); per-icon right-click → **Set Title** / **Remove from panel**. Dialogs: topmost, centered on the dock's monitor, polling frozen. `save_config` is read-modify-write, writes only user-editable keys, best-effort (OSError swallowed).
- **Backup pickers:** the Settings modal's Export/Import buttons only record the request and close the dialog (file pickers must not nest inside `exec()`); `_open_settings` runs them afterwards — same pattern as Add app.
- **Autostart (v0.2.3.0):** Settings checkbox → `dock.set_start_with_windows(enabled)` → `win32.set_start_with_windows` (HKCU `…\CurrentVersion\Run`, value `App Panel`, `winreg` only — no admin). Target command from `_autostart_command()`: quoted `venv\Scripts\pythonw.exe main.py` when the venv exists (silent sign-in launch), else quoted `launch.bat` (bootstraps the venv). The registry is touched ONLY on toggle and import — never at startup — so a config flag alone can't surprise the user; the saved flag updates only on success (on failure the dialog reverts the checkbox and warns via `_warn`). Import applies the flag the same way and drops it (keeping the old value + warning) when the registry write fails. `_settings_from_raw` parses the flag leniently (strings `1/true/yes/on`, else truthiness) and takes the WHOLE config dict — wrap flags in `{"settings": …}` when calling it directly.

## Profiles & menus

- **Right-click on profile items:** Qt context menus activate with ANY mouse button on Windows, so `_ProfilesMenu` overrides `mousePressEvent`/`mouseReleaseEvent` and intercepts right-button events over actions whose `data()` is a str; the management menu opens via `QTimer.singleShot(0, ...)` from the event loop (dismissing the context chain inside the handler would be re-entrant), capturing `event.globalPos()` eagerly (QMouseEvent objects are recycled). `_poll_frozen()` is a depth-counting contextmanager; `_exec_menu` tracks `_open_menu` (the root menu) so `_manage_profile` can close it first.
- **Profiles data shape:** `config.json` gains `profiles: [{name, programs}]` + `active_profile`; legacy flat `programs` migrates into **General** on load (`load_profiles()`); saves mirror the active profile into `programs` for old versions. `self._entries` must stay the SAME list object as the active profile's `entries` (add/remove/drag mutate in place — `_remove_entry` uses `self._entries[:] =`). Add profile switches to it immediately; duplicate does NOT switch; rename collision warns and aborts; deleting the active profile falls back to General. Import **rebinds** `_entries` to the new active profile's list (like `_switch_profile`) — a `[:]` content-copy would orphan later edits (caught by `backup_test.py`).
- **Settings modal (v0.1.1.6/7, opacity v0.2.0.1):** panel menu → **Settings** → `_SettingsDialog` (topmost, centered on the dock's monitor, polling frozen). Bar-height slider 25–90% (default 50) → `dock.set_bar_height()` applies **live**; panel-opacity slider 20–100% (default 84 ≈ original hardcoded alpha 215/255) → `dock.set_panel_opacity()` applies **live** — only `_Panel`'s painted background alpha changes (`opacity_pct` attr); icons/pill/border keep their colors. Each slider has its own `QStyle.SP_BrowserReload` reset icon. Docking position radios from `dock_options()` (seam ones disabled) → `dock.set_dock_position(side, device)`. Persists on close only if `self._settings != original`. `load_settings` clamps/normalizes all values via `_settings_from_raw`. See `docs/docking.md`.
- **Icon tooltip (v0.1.1.5):** Qt tooltips render behind the always-on-top dock → custom `_HoverTip(QLabel)` (topmost, mouse-transparent): 400 ms hover, 8 px inside the dock's inward edge; text is `title` or `name`; cancelled on leave/retract/drag/hidden. Do NOT restore `setToolTip` on buttons.

## Layout & drag

- **Layout invariant:** `self._layout` is `[stretch, row0..rowN, stretch]` — item `i` lives at layout index `i+1` (`_move_item` assumes this). `_build_ui` adds BOTH stretches before `_rebuild_rows()`, which inserts rows at `count()-1` (above the trailing stretch); inserting before the leading stretch at startup broke `_move_item`'s indexing and centering (caught by `test_drag_reorder.py`).
- **Drag reorder (v0.1.1.3):** hand-rolled drag on `_AppButton` (not QDrag): ≥6 px move starts `_begin_drag`; row under cursor → `_move_item` pops/reinserts; widget reinserted at `target_index + 1`. Drag-end click swallowed; retract frozen mid-drag.

## Testing

- **Test gotcha:** hand-rolled minimal ICOs don't render in Qt (null pixmap) — write test icons with `QImage.save(path, "ICO")`. Live-edge probes must re-pin the cursor each tick.
- **Offscreen suites:** live in `%TEMP%\opencode\` (run with `venv\Scripts\python.exe`, `QT_QPA_PLATFORM=offscreen`): `hotzone_test.py` (56 checks; recipe in `docs/docking.md`), `profiles_test.py` (50), `backup_test.py` (35), `autostart_test.py` (30), `config_safety_test.py` (33), `test_drag_reorder.py`, `test_tooltip.py`, `opacity_test.py`. They stub `m.save_config` (and `m.QFileDialog` for backup tests) so the real `config.json` is never touched; `autostart_test.py` additionally swaps `win32.winreg` for an in-memory fake registry (and `m.os` for the no-venv command fallback) so the real Run key is never touched.