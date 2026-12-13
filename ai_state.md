# AI Project State

## Project Overview

App Panel is a lightweight, auto-hiding secondary dock/launchbar for Windows 11 (Python + PySide6 + `ctypes` Win32). It hugs **the outer edge of a chosen monitor** and acts as a **curated launchbar** — never populated with arbitrary windows. Inner-seam positions are forbidden (v0.1.2.0); multi-screen support v0.2.0.0; profiles v0.2.1.0; JSON backup v0.2.2.0; Start with Windows v0.2.3.0; missing-title "!" badge v0.2.4.0 (removed v0.2.4.6); launch-cwd fix v0.2.4.1; Help modal v0.2.4.2; About modal v0.2.4.3; PID launch-tracking (titles optional for `.bat`) v0.2.4.5; Help-text rewrite v0.2.4.8; Store/UWP `shell:AppsFolder` launch + first-startup defaults revamp v0.2.4.9; single-instance guard v0.2.4.10; bundled Clock icon v0.2.4.11.

## Stack & Architecture

- Python 3.12, PySide6 (Qt 6), built-in `ctypes` Win32. No Rust/C++/VS Build Tools; installs from pre-compiled wheels. Dependency: `PySide6>=6.6,<7`.
- Entry: `launch.bat` (venv bootstrap + silent `pythonw` launch) → `main.py`.
- Flow: `config.json` → `load_profiles()` / `load_settings()` → `AppPanelDock(profiles, active_name)`. A 35 ms `QTimer` polls the cursor via Win32, driving a hidden→opening→visible→closing state machine. Icon click → launch-or-switch via `EnumWindows`/`QueryFullProcessImageNameW`.

### Files

- `main.py` — dock window, polling state machine, animation, launch/switch, active-pill, runtime add/remove, profiles submenu (`_ProfilesMenu`), Settings modal, backup export/import (`_build_backup`/`_parse_backup`), `--selftest`.
- `win32_utils.py` — ctypes helpers: monitor enumeration, virtual-screen metrics, cursor/mouse state, window/process/title enumeration, DWM dark mode, icons, launch, autostart registry (`set_start_with_windows`).
- `config.json` — user's live program list (gitignored runtime-only state; preserve it — never rewrite it manually). `config.json.example` — shipped template.
- `requirements.txt`, `launch.bat`, `venv/`.
- Docs: `docs/docking.md` (docking positions), `docs/gotchas.md` (detailed implementation gotchas + test recipes).

## Status & Constraints

- Verified. `main.py --selftest` passes at `0.2.4.11` (`__version__`). v0.2.4.9: defaults revamp (drop Paint + Windows Terminal, add Clock) + Store/UWP `shell:AppsFolder` launch (`os.startfile`; switch/running via `title`). v0.2.4.10: single-instance guard (session-local named mutex; second launch → native "already running" notice + exit) — verified live. v0.2.4.11: default Clock entry bundles the real app icon (`assets/clock.png`, 256 px `Square44x44Logo` extracted from the package's readable `Assets\`) — render verified offscreen (non-blank 32 px pixmap). Launch-tracking verified live. All 13 offscreen suites (`%TEMP%\opencode\`, counts in `docs/gotchas.md`) pass. `config.json` currently absent (user's first-startup test) → the dock shows `DEFAULT_ENTRIES`. One dock running (wrapper+worker pair — the venv `pythonw.exe` is a launcher stub, see `docs/gotchas.md`). No known blockers.

## Decisions & Gotchas

One-line summaries — detail in `docs/gotchas.md` / `docs/docking.md`:

- **DPI / monitors:** Win32 coords are physical px (DPI via `CreateDCW("DISPLAY", …)` DC, not `QScreen.name()`). `get_monitors()` grid-samples the virtual screen (NULL handles here); cache keyed by the virtual-screen bbox → stale after same-bbox rearrangement until restart.
- **Docking position (v0.2.0.0, device-based):** `dock_side` + `dock_device`; legacy `dock_screen` migrated on load; seam lockout, startup normalization, live re-anchoring, dynamic Settings radios. Details: `docs/docking.md`.
- **Config durability (v0.2.1.2):** atomic save (pid-suffixed `.tmp` → `os.replace`); unreadable `config.json` is quarantined to `config.json.bak`, never overwritten; `save_config` is read-modify-write, writes only user-editable keys, best-effort.
- **Profiles (v0.2.1.0):** `profiles` + `active_profile`; legacy flat `programs` migrates to **General**; saves mirror the active profile into `programs`. `self._entries` must stay the SAME list object as the active profile's entries — rebind (never content-copy) when switching or importing. General can't be renamed/deleted; rename collision aborts; deleting the active profile falls back to General.
- **Menus / dialogs:** Qt context menus activate with ANY mouse button on Windows → `_ProfilesMenu` intercepts right-clicks; management menus open via `QTimer.singleShot(0, …)`. Dialogs: topmost, centered on the dock's monitor, polling frozen. Help modal (v0.2.4.2; selectable text v0.2.4.7): `_HelpDialog` renders `_HELP_HTML` in a read-only `QTextBrowser` (text highlightable/copyable; `<p>`/`<br>`/`<b>` subset). Its sizeHint ignores the document, so `_help_text_height()` sets the height from a measured `QTextDocument` — detail in `docs/gotchas.md`.
- **Layout invariant:** `self._layout` = `[stretch, rows…, stretch]`; row `i` at layout index `i+1`; rows insert at `count()-1` (nothing pinned after the trailing stretch since the badge was removed in v0.2.4.6).
- **Title setting:** the red **!** badge was removed in v0.2.4.6 (titles optional since launch tracking, v0.2.4.5; Help covers when a title helps). `_set_title` propagates the title to same-path entries in all profiles (`_propagate_title`); `_add_app` copies `title`/`match` from a same-path entry (v0.2.4.4). Console prints must be ASCII (cp1252).
- **Drag reorder (v0.1.1.3):** hand-rolled on `_AppButton` (not QDrag); ≥6 px starts a drag; drag-end click swallowed; retract frozen mid-drag.
- **Settings modal:** sliders/radios apply live via dock setters; persists on close only if changed; `load_settings` clamps/normalizes via `_settings_from_raw`. Icon tooltips are a custom `_HoverTip` — never `setToolTip` (rendered behind the topmost dock).
- **Backup (v0.2.2.0):** Export = metadata + profiles/active/settings (`resolved` dropped). Import validates via `_parse_backup` (no named `profiles` list → reject, never defaults), confirms, replaces `_profiles[:]`, REBINDS `_entries`, applies settings live before adopting, normalizes disallowed positions, persists. File pickers run after the settings dialog closes (request flags) — no nested modal loops.
- **Autostart (v0.2.3.0):** Settings checkbox → `win32.set_start_with_windows` (HKCU Run, value `App Panel`; `_autostart_command()` prefers venv `pythonw.exe`). Registry touched only on toggle/import; saved flag updates only on success (failure reverts + warns); import restores it. `_settings_from_raw` takes the WHOLE config dict — tests wrap flags in `{"settings": …}`.
- **`.bat`/`.cmd` entries:** run as `cmd.exe` → can't match by name. v0.2.4.5: dock **tracks launched instances by PID** (`_launched` path→PID, runtime only; `win32.launch` returns PID; `get_process_tree`/`find_window_for_tree` from one snapshot; dead root → tracking deleted). Switch order: exe → tree → title → launch+record. `title` optional now (only needed for outside-panel launches / Windows Terminal consoles). Fire-and-forget bats lose tracking (known limitation). Icon order same-name `.ico` → `favicon.ico` → shell icon. Add app names these after the folder (`_default_name`, UNC via `PureWindowsPath.drive`). Launch sets cwd to the target's folder (v0.2.4.1) so relative bat paths resolve.
- **Qt.Tool / painting:** dock stays out of Alt+Tab/taskbar; translucent background + per-side 12 px rounded corners via custom-painted `_Panel` (paint must reach the EXCLUSIVE edges); no DWM acrylic.
- **Test gotcha:** hand-rolled minimal ICOs don't render in Qt — use `QImage.save(path, "ICO")`.

## Immediate Next Actions

1. Dock is running on the new code (single instance, Clock icon bundled). Try the Clock default: it should launch, then switch-to + light the running pill via its `title`.
2. Optional: wider inner-edge strip; tray/exit control; per-monitor DPI re-check on display changes.