# AI Project State

## Project Overview

App Panel is a lightweight, auto-hiding secondary dock/launchbar for Windows 11 (Python + PySide6 + `ctypes` Win32). It hugs **the outer edge of a chosen monitor** (any connected screen; default: right edge of the rightmost screen) and acts as a **curated launchbar** — never populated with arbitrary windows. Inner-seam positions are forbidden (v0.1.2.0); full multi-screen support in v0.2.0.0; **profiles** (switchable independent app lists) in v0.2.1.0; **JSON backup** (Settings → Export/Import json) in v0.2.2.0; **Start with Windows** (HKCU Run autostart) in v0.2.3.0.

## Stack & Architecture

- Python 3.12, PySide6 (Qt 6), built-in `ctypes` Win32. No Rust/C++/VS Build Tools; installs from pre-compiled wheels. Dependency: `PySide6>=6.6,<7`.
- Entry: `launch.bat` (venv bootstrap + silent `pythonw` launch) → `main.py`.
- Flow: `config.json` → `load_profiles()` / `load_settings()` → `AppPanelDock(profiles, active_name)`. A 35 ms `QTimer` polls the cursor via Win32, driving a hidden→opening→visible→closing state machine. Icon click → launch-or-switch via `EnumWindows`/`QueryFullProcessImageNameW`.

### Files

- `main.py` — dock window, polling state machine, animation, launch/switch, active-pill, runtime add/remove, profiles submenu (`_ProfilesMenu`), Settings modal, backup export/import (`_build_backup`/`_parse_backup`), `--selftest`.
- `win32_utils.py` — ctypes helpers: monitor enumeration, virtual-screen metrics, cursor/mouse state, window/process/title enumeration, DWM dark mode, icons, launch, autostart registry (`set_start_with_windows`).
- `config.json` — user's live program list (tracked in git; preserve it — never rewrite it manually). `config.json.example` — shipped template.
- `requirements.txt`, `launch.bat`, `venv/`.
- Docs: `docs/docking.md` (docking positions), `docs/gotchas.md` (detailed implementation gotchas + test recipes).

## Status & Constraints

- Verified. `main.py --selftest` passes at `0.2.3.0` (`__version__` single source). Offscreen suites in `%TEMP%\opencode\`, all passing: `hotzone_test.py` (56 checks), `profiles_test.py` (50), `backup_test.py` (35), `autostart_test.py` (30), `config_safety_test.py` (33), `test_drag_reorder.py`, `test_tooltip.py`, `opacity_test.py`. No known blockers.

## Decisions & Gotchas

One-line summaries — full detail in `docs/gotchas.md` (and `docs/docking.md` for docking):

- **DPI / monitors:** Win32 coords are physical px (DPI via a `CreateDCW("DISPLAY", …)` DC, not `QScreen.name()`). `get_monitors()` grid-samples the virtual screen (NULL handles here); its cache is keyed by the virtual-screen bbox → stale after a same-bbox rearrangement until restart.
- **Docking position (v0.2.0.0, device-based):** `dock_side` + `dock_device`; legacy `dock_screen` migrated on load; seam lockout, startup normalization, live re-anchoring, dynamic Settings radios. Details: `docs/docking.md`.
- **Config durability (v0.2.1.2):** atomic save (pid-suffixed `.tmp` → `os.replace`); unreadable `config.json` is quarantined to `config.json.bak` and never overwritten; `save_config` is read-modify-write, writes only user-editable keys, best-effort.
- **Profiles (v0.2.1.0):** `profiles` + `active_profile`; legacy flat `programs` migrates to **General**; saves mirror the active profile into `programs`. `self._entries` must stay the SAME list object as the active profile's entries — rebind (never content-copy) when switching or importing. General can't be renamed/deleted; rename collision aborts; deleting the active profile falls back to General.
- **Menus / dialogs:** Qt context menus activate with ANY mouse button on Windows → `_ProfilesMenu` intercepts right-clicks; management menus open via `QTimer.singleShot(0, …)`. Dialogs: topmost, centered on the dock's monitor, polling frozen.
- **Layout invariant:** `self._layout` = `[stretch, rows…, stretch]`; item `i` lives at layout index `i+1`; `_rebuild_rows` inserts at `count()-1`.
- **Drag reorder (v0.1.1.3):** hand-rolled on `_AppButton` (not QDrag); ≥6 px starts a drag; drag-end click swallowed; retract frozen mid-drag.
- **Settings modal:** sliders/radios apply live via dock setters; persists on close only if changed; `load_settings` clamps/normalizes via `_settings_from_raw`. Icon tooltips are a custom `_HoverTip` — never `setToolTip` (rendered behind the topmost dock).
- **Backup (v0.2.2.0):** Export writes `_build_backup` (metadata + profiles/active/settings; `resolved` dropped). Import validates via `_parse_backup` (rejects anything without a named `profiles` list — never falls back to defaults), confirms, replaces `_profiles[:]` in place, REBINDS `_entries`, applies imported settings live BEFORE adopting them, normalizes disallowed dock positions, then persists. File pickers run after the settings dialog closes (`_export_requested`/`_import_requested` flags) — no nested modal loops.
- **Autostart (v0.2.3.0):** Settings checkbox → `win32.set_start_with_windows` (HKCU Run value `App Panel`; `_autostart_command()` prefers venv `pythonw.exe`, else `launch.bat`). Registry touched only on toggle/import, never at startup; the saved flag updates ONLY on success (failure reverts the checkbox + warns). Import restores the flag too. `_settings_from_raw` takes the WHOLE config dict — tests must wrap the flag in `{"settings": …}`.
- **`.bat`/`.cmd` entries:** run as `cmd.exe` → `title` required for switch/active-pill; icon order same-name `.ico` → `favicon.ico` → shell icon.
- **Qt.Tool / painting:** dock stays out of Alt+Tab/taskbar; translucent background + per-side 12 px rounded corners via custom-painted `_Panel` (paint must reach the EXCLUSIVE edges); no DWM acrylic.
- **Test gotcha:** hand-rolled minimal ICOs don't render in Qt — use `QImage.save(path, "ICO")`; live-edge probes must re-pin the cursor each tick.

## Immediate Next Actions

1. Restart the dock (running instance is stale, pre-0.2.1.0) via right-click → Close App Panel → `launch.bat`; verify live: the **Profiles** submenu (switch/rename/duplicate/delete, General protections, centered add-profile dialog), the **Settings → Backup** section (Export/Import json) and the new **Settings → Start with Windows** checkbox (check → `HKCU\…\Run` gains an `App Panel` value pointing at `pythonw.exe main.py`; uncheck removes it; `config.json` gains `settings.start_with_windows`). Never rewrite the live `config.json` manually.
2. Optional: wider inner-edge strip; single-instance guard; tray/exit control; per-monitor DPI re-check on display changes.
3. Known limitation: `get_monitors()` cache stale after a same-bbox rearrangement until restart (details in `docs/docking.md`).