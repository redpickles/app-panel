# Docking position system (v0.2.0.0, device-based)

## Settings schema
- `settings.dock_side` — `"left"` or `"right"` (default `"right"`): which edge of the chosen monitor the dock hugs. The dock body stays inside the monitor; only its rounded corners move to the opposite edge.
- `settings.dock_device` — the monitor's Windows display device name (e.g. `\\.\DISPLAY2`). Any number of monitors is supported. Persisting by device keeps the dock on the same physical screen across re-arrangements and primary swaps.
- Legacy migration: `load_settings` converts `dock_screen` (`"primary"`/`"secondary"`) to the matching device and drops the old key. Empty/missing/unknown device re-anchors at startup. The live `config.json` on the dev machine still holds legacy `dock_screen` — it migrates on load; never rewrite it manually.

## Module helpers (`main.py`)
- `find_monitor(device)` — resolve a device name to a monitor dict (None when disconnected).
- `monitor_label(device)` — geometry-derived role label: `Primary`, `Left/Right/Above/Below of primary`; when labels collide (two screens to the left, etc.) the Windows display number is appended, e.g. `Left of primary (4)`.
- `dock_options()` — one entry per monitor × edge, sorted left-to-right: `(side, device, label, allowed)`. Drives the Settings radios.
- `dock_position_allowed(side, device)` — geometry-based seam lockout via `get_virtual_screen()`: left-dock allowed iff `monitor.left <= vx`; right-dock iff `monitor.right >= vx+vw`. Fails open when metrics or monitors are unresolvable (never locks a single-monitor dock out).
- `default_dock_position()` — right edge of a boundary monitor (primary preferred among candidates), else left edge. On the dev's 2-monitor layout this is right of `\\.\DISPLAY2` (the classic default).

## Enforcement
- `set_dock_position(side, device)` rejects forbidden combos and disconnected devices (no-op, no persist).
- `AppPanelDock.__init__` normalizes a saved seam/unknown position to `default_dock_position()` and persists.
- **Live re-anchoring:** `_poll` validity-checks the position every tick; when the docked screen vanished or its edge became a seam (unplug, arrangement change), `_reanchor()` moves to `default_dock_position()` + persists. Guarded so it never spams or strands the dock.

## Settings dialog
- Radios are generated from `dock_options()` — one per monitor × edge, monitors sorted left-to-right. Text: `{side.capitalize()} edge — {label}` (e.g. `Left edge — Primary`). Seam options are disabled with tooltip + explanatory note.
- Selecting an option → `dock.set_dock_position()` → `_resolve_monitor(device)` + `_apply_geometry()` recompute and reposition live (rounded corners follow, hotzone follows the docked edge, tooltip shows inward).
- Seam lockout rationale: at an inner seam the auto-hide trigger would need pixel-precise aiming (the cursor slides across the seam onto the neighbor screen). Outer-edge positions are overshoot-proof. The hotzone clamp stays as defense-in-depth.
- Left-dock hidden position briefly sits over the neighbor monitor (accepted).

## Known limitation
`win32_utils.get_monitors()` caches by virtual-screen bbox. A same-bbox rearrangement (e.g. swapping two same-resolution monitors) leaves the cache stale — seam lockout and re-anchoring inherit this until the bbox changes or the app restarts.

## Testing
Offscreen regression suite: `%TEMP%\opencode\hotzone_test.py` (56 checks) — hotzone probes per real monitor × edge, legacy migration, seam lockout on the real layout, simulated 3-screen (primary middle) and 4-screen (duplicate labels) layouts, fail-open. Patches `win32.get_monitors/get_primary_monitor/get_virtual_screen` and `m.save_config` (never touch the real config); restore in `finally`. Run legacy-migration checks BEFORE patching win32.

Backslash gotcha: consecutive backslashes in edit/write tool strings get mangled (`?`, stray PLACEHOLDER). Use `chr(92)` scripts for Windows device strings, or backslash-free fake device names (`"DISPLAY1"`) in tests — `monitor_label` only needs the digits after "DISPLAY".