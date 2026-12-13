# AI Project State

## Project Overview

App Panel is a lightweight, auto-hiding secondary dock/launchbar for Windows 11. It hugs **the outer edge of a chosen monitor** as a **curated launchbar** — never arbitrary windows. Inner-seam positions are forbidden. Current version **0.2.4.12** (per-version history in git log).

## Stack & Architecture

- Python 3.12, PySide6 (Qt 6) — pre-compiled wheels only; no Rust/C++/VS Build Tools. Dependency: `PySide6>=6.6,<7`.
- Entry: `launch.bat` (venv bootstrap + silent `pythonw` launch) → `main.py`.
- Flow: `config.json` → `load_profiles()` / `load_settings()` → `AppPanelDock(profiles, active_name)`. A 35 ms `QTimer` polls the cursor (hidden→opening→visible→closing); icon click → launch-or-switch via `EnumWindows`/`QueryFullProcessImageNameW`.

### Files

- `main.py` — dock window, animation, launch/switch, active-pill, runtime add/remove, profiles submenu, Settings modal, backup export/import, `--selftest`.
- `win32_utils.py` — ctypes helpers: monitors, virtual-screen metrics, cursor/mouse state, window/process/title enumeration, DWM dark mode, icons, launch, autostart registry.
- `config.json` — user's live program list (gitignored runtime state; preserve — never rewrite manually). `config.json.example` — shipped template.
- `requirements.txt`, `launch.bat`, `venv/`.
- Docs: `docs/docking.md` (positions), `docs/gotchas.md` (gotchas + test recipes).

## Status & Constraints

- Verified at 0.2.4.12: `main.py --selftest` passes; all 13 offscreen suites pass (counts in `docs/gotchas.md`).
- **v0.2.4.12 fix:** Delete profile / Import json confirmations never worked — `_confirm` compared `QMessageBox.exec()` against `Accepted`, but it returns the clicked `StandardButton` (Yes = 0x4000), so every confirm declined. Fixed (see Dialog results below); real-dialog regression tests added.
- Live `config.json`: 4 profiles, active Graphics. One dock running (wrapper+worker pair; venv `pythonw.exe` is a launcher stub — `docs/gotchas.md`). No known blockers.

## Decisions & Gotchas

One-line summaries — details in `docs/gotchas.md` / `docs/docking.md`:

- **DPI / monitors:** Win32 coords are physical px (DPI via `CreateDCW("DISPLAY", …)` DC, not `QScreen.name()`). `get_monitors()` grid-samples the virtual screen (NULL handles here); cache keyed by virtual-screen bbox → stale after same-bbox rearrangement until restart.
- **Docking position (device-based):** `dock_side` + `dock_device`; legacy `dock_screen` migrated on load; seam lockout, startup normalization, live re-anchoring, dynamic Settings radios.
- **Config durability:** atomic save (pid-suffixed `.tmp` → `os.replace`); unreadable `config.json` quarantined to `config.json.bak`, never overwritten; `save_config` read-modify-write, user-editable keys only, best-effort.
- **Profiles:** `profiles` + `active_profile`; legacy flat `programs` migrates to **General**; saves mirror the active profile into `programs`. `self._entries` must stay the SAME list object as the active profile's entries — rebind (never content-copy) when switching or importing. General can't be renamed/deleted; deleting the active profile falls back to General.
- **Dialog results:** `QMessageBox.exec()` returns the clicked `StandardButton`, not `Accepted` — `_confirm` compares `StandardButton.Yes` via `_exec_centered`; `_exec_centered_dialog` bool-normalizes plain dialogs.
- **Menus:** Qt context menus activate with ANY mouse button on Windows → `_ProfilesMenu` intercepts right-clicks; management menus open via `QTimer.singleShot(0, …)` (dismissing the chain inside a handler re-enters). Dialogs: topmost, centered on the dock's monitor, polling frozen.
- **Layout invariant:** `self._layout` = `[stretch, rows…, stretch]`; row `i` at layout index `i+1`; rows insert at `count()-1` (nothing pinned after the trailing stretch since the '!' badge was removed).
- **Title setting:** `_set_title` propagates titles to same-path entries in all profiles (`_propagate_title`); `_add_app` copies `title`/`match` from a same-path entry. Console prints must be ASCII (cp1252).
- **Drag reorder:** hand-rolled on `_AppButton` (not QDrag); ≥6 px starts a drag; drag-end click swallowed; retract frozen mid-drag.
- **Settings modal:** sliders/radios apply live via dock setters; persists on close only if changed; `_settings_from_raw` clamps/normalizes. Icon tooltips are a custom `_HoverTip` — never `setToolTip` (renders behind the topmost dock).
- **Backup:** Export = metadata + profiles/active/settings (`resolved` dropped). Import validates via `_parse_backup` (no named `profiles` list → reject, never defaults), confirms, replaces `_profiles[:]`, REBINDS `_entries`, applies settings live, persists. File pickers run after the settings dialog closes (request flags) — no nested modal loops.
- **Autostart:** Settings checkbox → `win32.set_start_with_windows` (HKCU Run, value `App Panel`). Registry touched only on toggle/import; saved flag updates only on success. `_settings_from_raw` takes the WHOLE config dict.
- **`.bat`/`.cmd` + Store/UWP:** bats run as `cmd.exe` → can't match by name; the dock tracks launched instances by PID (runtime only; switch order exe → tree → title → launch+record). `title` optional (needed for outside-panel launches / Windows Terminal consoles); fire-and-forget bats lose tracking. Store/UWP `shell:AppsFolder` entries launch via `os.startfile` (no PID; shared `ApplicationFrameHost.exe` window → match by `title`). Icon order, add-time naming, launch cwd: `docs/gotchas.md`.
- **Qt.Tool / painting:** dock stays out of Alt+Tab/taskbar; translucent background + per-side 12 px rounded corners via custom-painted `_Panel` (paint must reach EXCLUSIVE edges); no DWM acrylic.
- **Test gotchas:** hand-rolled minimal ICOs don't render in Qt — use `QImage.save(path, "ICO")`. Dialog-click tests: auto-clicker on its own `QTimer.singleShot` retry chain, never the triggering slot's stack; never stub `_confirm` (recipe in `docs/gotchas.md`).

## Immediate Next Actions

1. Retry Delete profile (right-click → Delete → Yes) — should delete and persist now; backup Import confirmation works too.
2. Optional: wider inner-edge strip; tray/exit control; per-monitor DPI re-check on display changes.
