# App Panel

A lightweight, ultra-fast, auto-hiding secondary dock/launchbar for Windows 11, built with **Python + PySide6** and the built-in `ctypes` Win32 API. No Rust, no C++ compiler, no Visual Studio Build Tools — everything installs from standard pre-compiled wheels.

The dock hugs **the outer edge of a chosen monitor** (default: the right edge of the rightmost screen) and behaves like a curated launchbar / app switcher: it only ever shows the programs you list in `config.json`, grouped into switchable **profiles**. It never populates with arbitrary open windows. It works with **any number of monitors and any arrangement**; positions whose flush edge faces another screen (inner seams) are not selectable — see **Docking position** below.

## Features

- **Edge-triggered auto-hide** — a 2 px hotzone along the dock's edge of the chosen screen reveals the dock after a 200 ms hover dwell; it slides back out 250 ms after the cursor leaves (plus a 10 px buffer).
- **Anti-scrollbar / anti-close-button protection** — the trigger zone covers only the dock's centered vertical range (default: middle 50% of the monitor's height, adjustable via **Settings**), and the dock never triggers while a mouse button is held down (scrollbar drags, window-control clicks).
- **Dynamic multi-monitor support** — monitor bounds are queried live via `MonitorFromPoint` / `GetMonitorInfoW`; nothing is hardcoded, and DPI scaling is handled. Any number of screens works: **Settings** offers a left/right-edge option for **every connected monitor**, and the dock re-anchors itself automatically if a screen is unplugged or the display arrangement changes.
- **Launch-or-switch** — clicking an icon restores and focuses the app if it's already running, otherwise launches it. A small accent pill marks running apps without moving any icon.
- **Drag to reorder** — press an icon and drag it up or down to rearrange the dock; the icon moves live under the cursor and the new order is written back to `config.json` immediately. A plain click (movement under 6 px) still launch-or-switches, and the dock never retracts mid-drag.
- **Profiles** — programs are grouped into independent app lists called **profiles**: the default **General** (which can't be renamed or deleted) plus any number you add. The right-click menu's **Profile** submenu lists them with a check mark on the active one — **left-click** switches the dock to that profile's apps, **right-click** a profile for **Rename / Duplicate / Delete** (deletion asks for confirmation). **+ Add profile** starts a new, initially blank profile and switches to it immediately, so you can fill it right away. Everything persists to `config.json`.
- **Adjustable bar height** — right-click the dock → **Settings** opens a modal with a **Bar height** slider (25%–90% of the screen height, default 50%) that resizes the dock **in real time** as you drag, plus a reset icon (↻) that restores the default. The choice persists to `config.json`.
- **Adjustable panel opacity** — the same **Settings** modal has a **Panel opacity** slider (20%–100%, default 84% — the original hardcoded translucency) that changes the dock's dark background opacity **in real time** as you drag, with its own reset icon (↻). Icons, the active pill and the border keep their own colors, so the dock stays readable at any opacity. The choice persists to `config.json`.
- **Docking position** — the same **Settings** modal lets you pick **where the bar docks**: one option per connected monitor × edge (e.g. *Left edge — Primary*, *Right edge — Primary*, *Left edge — Right of primary*, …), labeled by each screen's geometric role relative to the primary. Options whose flush edge faces another screen (inner seams) are **grayed out and can't be selected**: at a seam the auto-hide trigger would need pixel-precise aiming, because the cursor can slide across the seam onto the neighbor screen. Outer-edge positions are overshoot-proof — "slide the mouse to the edge" always triggers. With three screens and the primary in the middle, only the left screen's left edge and the right screen's right edge are selectable. Changes apply in real time; the dock re-hugs the chosen edge instantly (rounded corners, hotzone and tooltip follow it). The default (right edge of the rightmost screen) matches the classic right-edge dock.
- **Start with Windows** — the **Settings** modal has a **Start with Windows** checkbox that adds or removes a per-user startup entry (`HKCU\…\Run`, no admin needed) so App Panel launches automatically when you sign in. The entry runs the venv's `pythonw.exe` (silent, no console flash) when the venv exists, or `launch.bat` otherwise (which bootstraps the venv on first run). The preference persists to `config.json`, is restored by **Import json**, and a failed registry write reverts the checkbox with a warning instead of claiming an entry that isn't there.
- **Backup (Export / Import json)** — the **Settings** modal has a **Backup** section: **Export json** writes everything to a JSON file you choose — all profiles with their apps, the active profile and the settings; **Import json** restores from such a file after confirmation. Import validates the file first (any JSON without profile data is rejected, so it can never wipe the panel), applies the imported settings live, and persists everything to `config.json`.
- **Right-click menu** — right-clicking the dock opens a menu with **Add app** (browse for an `.exe`/`.bat`/`.cmd`/`.lnk` and add it to the active profile), **Profile** (switch / rename / duplicate / delete profiles), **Settings** (bar height, panel opacity, docking position, Start with Windows, backup), **Help** (a short in-app guide: how launch-or-switch works, how batch launchers are tracked, and when a title still helps), **About** (app title and version), and **Close App Panel**; right-clicking an individual icon offers **Set Title**, **Copy to profile** (copy the app into another profile and switch to it), and **Remove from panel**. Changes are written back to `config.json` immediately, no restart needed.
- **Windows 11 styling** — frameless, always-on-top, hidden from Alt+Tab and the taskbar (`Qt.Tool`), translucent dark panel with **12 px rounded corners on the side opposite the docked edge** (the docked edge sits flush against the monitor edge) and a subtle inner border. No DWM acrylic backdrop: its square surface would show through the rounded corners against light backgrounds.
- **Fully isolated** — runs inside a local `venv` created automatically on first run; launched with `pythonw.exe` so no console window appears.

## Setup

Double-click **`launch.bat`**. On the first run it:

1. Creates `venv\` in the project root (`python -m venv venv`).
2. Installs `requirements.txt` (PySide6) into it.
3. Starts `main.py` silently with `venv\Scripts\pythonw.exe`.

Subsequent runs skip straight to step 3. Python 3.10+ must be on `PATH` for the first run.

To run manually:

```bat
venv\Scripts\pythonw.exe main.py
```

## Configuration (`config.json`)

```json
{
  "profiles": [
    {
      "name": "General",
      "programs": [
        { "name": "File Explorer", "exe": "explorer.exe" },
        { "name": "Notepad", "exe": "notepad.exe" },
        { "name": "Calculator", "exe": "calc.exe", "match": ["Calculator.exe"] },
        { "name": "Clock", "exe": "shell:AppsFolder\\Microsoft.WindowsAlarms_8wekyb3d8bbwe!App", "title": "Clock" }
      ]
    },
    { "name": "Work", "programs": [] }
  ],
  "active_profile": "General",
  "settings": {
    "bar_height_pct": 50,
    "panel_opacity_pct": 84,
    "dock_side": "right",
    "dock_device": "\\\\.\\DISPLAY2",
    "start_with_windows": false
  }
}
```

The device name is the monitor's Windows display device (as shown by `GetMonitorInfoW`, e.g. `\\.\DISPLAY2`). Easiest way to get it: pick the position in **Settings** and let the app write it. Older configs are migrated automatically on load: a flat `programs` list becomes the **General** profile, and legacy `dock_screen` (`"primary"`/`"secondary"`) becomes a device name. Every save also keeps writing `programs` as a mirror of the active profile, so older versions of the app can still read the file.

Saving is atomic and never destroys your data: the file is rendered to a temporary copy first and swapped into place, so a crash mid-save can't leave a half-written `config.json` behind. A `config.json` that exists but can't be parsed is moved aside to `config.json.bak` instead of being silently replaced, and the app never overwrites a config file it can't read.

### Settings

| Field | Default | Description |
|---|---|---|
| `settings.bar_height_pct` | `50` | Dock height as a percentage of the monitor's height. Valid range **25–90**; out-of-range or malformed values are clamped to the nearest bound. Set it via right-click → **Settings** (slider + reset icon) or by editing `config.json`. |
| `settings.panel_opacity_pct` | `84` | Opacity of the dock's dark background panel — icons, the active pill and the border keep their own colors, so the dock stays readable at any opacity. Valid range **20–100**; out-of-range or malformed values are clamped to the nearest bound. Set it via right-click → **Settings** (slider + reset icon) or by editing `config.json`. |
| `settings.dock_side` | `"right"` | Which edge of the chosen monitor the dock hugs: `"left"` or `"right"`. The dock body stays inside the monitor; only its rounded corners move to the opposite edge. Set it via right-click → **Settings**. Only **outer-edge** positions are allowed: a combination whose flush edge faces another screen (an inner seam) is rejected in **Settings** (grayed out), and a forbidden position saved in `config.json` is normalized to an allowed one at startup. On a single-monitor setup both edges are outer edges, so all positions are allowed. |
| `settings.dock_device` | *(no default — computed)* | Which monitor the dock attaches to, by Windows display device name (e.g. `\\.\DISPLAY2`). Any number of monitors is supported; the **Settings** dialog offers every connected screen × edge. A device that is no longer connected (unplugged / arrangement changed) triggers automatic re-anchoring to a valid position. Legacy `dock_screen` (`"primary"`/`"secondary"`) values are migrated automatically on load. |
| `settings.start_with_windows` | `false` | Launch App Panel automatically at Windows sign-in. Toggling it in **Settings** writes/removes the per-user `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` entry named `App Panel` (no admin rights needed). The entry points at the venv's `pythonw.exe` (silent) or `launch.bat` as fallback. Editing this key in `config.json` alone does not change the registry — use the checkbox so both stay in sync. |

### Profiles

| Field | Default | Description |
|---|---|---|
| `profiles` | *(built — General with the default program list)* | List of profiles; each is `{"name": str, "programs": [program, ...]}` — an independent app list with its own icons and order. The **General** profile always exists (it's inserted first when missing) and can't be renamed or deleted. Manage profiles from the dock's right-click → **Profile** submenu. |
| `active_profile` | `"General"` | Name of the profile whose apps the dock currently shows. Unknown or missing values fall back to **General**. The dock rewrites it whenever you switch. |

### Programs

Program entries live inside a profile's `programs` list (see **Profiles** above). Fields:

| Field | Required | Description |
|---|---|---|
| `name` | no | Display label. Omitted → falls back to the executable's file name. Shown as the icon tooltip when `title` is not set. **Add app** names `.bat`/`.cmd` entries after their containing folder instead of the file name (batch files are often generically named, e.g. `launch.bat`). |
| `exe` | yes | Executable path or name. Absolute paths, bare names on `PATH` (e.g. `wt.exe`), `%SystemRoot%\System32` names, and Store/UWP `shell:AppsFolder\<AUMID>` entries all work. |
| `icon` | no | Path to a custom icon file. When omitted, the dock looks for an icon **next to `exe`**: first an `.ico` with the same base name (`app.bat` → `app.ico`), then a generic `favicon.ico` in the same folder; if neither exists, it falls back to the native Windows icon of the executable. |
| `match` | no | Extra process names to consider when checking whether the app is already running. Use this for stub launchers (e.g. `calc.exe` actually starts `Calculator.exe`). |
| `title` | no | Window title used for switch-to-running, the running indicator, and the icon's tooltip. Matched case-insensitively against visible window titles. **Optional** for `.bat`/`.cmd` entries — the dock tracks instances it launches by process tree, so click-again switches without a title. A title only matters when the app is started outside the panel or its window is a console hosted by Windows Terminal. Set it via the icon's right-click → **Set Title**, or edit `config.json`. |

### Scripts / batch files (`.bat`, `.cmd`)

Launching a `.bat`/`.cmd` works, and a same-name `.ico` (or `favicon.ico`) next to it is used as the icon. A batch file runs as **`cmd.exe`**, which the dock can't tell apart from other programs by name — so instead it **remembers the instance it launched**: the launcher's PID is recorded, and while that process (or any child it spawned) is alive, the icon shows as running and click-again switches to a window owned by the tree. No setup needed, like the Windows taskbar.

A `title` is optional and still helps in two cases: when you start the app **outside** the panel (nothing was recorded), or when its window is a **console hosted by Windows Terminal** (the terminal process is outside the launched tree). Set it in `config.json`, or from the dock via the icon's right-click → **Set Title**:

```json
{ "name": "My Tool", "exe": "C:\\Scripts\\mytool.bat", "title": "My Tool" }
```

For browser-style apps — ComfyUI, and anything else whose `.bat` opens a server console — it pays to pin the title: `title MyApp` as the first line of the batch file gives the console one fixed name (its default title is the launch command, which changes with however you start the app), and the same title in the panel lets the dock find the window however the app was launched.

A `match` entry naming the real target process also works, but be careful with generic names (`python.exe`, `cmd.exe`) that other programs use too:

```json
{ "name": "My Tool", "exe": "C:\\Scripts\\mytool.bat", "match": ["mytool.exe"] }
```

If the same launcher is already listed in another profile, **Add app** copies that entry's `title` and `match` automatically, so a duplicate doesn't need the title set again.

Note: launching a `.bat` from the dock may open a console window, since the dock itself runs without one. Batch files run with **their own folder as the working directory** (same as double-clicking in Explorer), so relative paths inside them — e.g. ComfyUI portable's `run_nvidia_gpu.bat` calling `.\python_embeded\python.exe` — resolve correctly.

**Browser-based apps** (ComfyUI and the like) show their UI in the browser. When launched from the dock, the browser window is a child of the launcher and click-again finds it via the process tree. If the browser was already open, its window is outside the tree — give the bat's console window a stable title (`title ComfyUI` as the first line of the `.bat`, same title in the panel) so click-again can still focus it.

A batch entry with no `title` works fine — launch tracking covers instances started from the dock. The dock's **Help** item (right-click → **Help**) shows a short version of this guide in-app.

### Store / UWP apps

Store apps (Clock, Paint, Terminal, …) have no launchable `.exe` — on a clean Windows 11 the only `mspaint.exe` is a 0-byte execution-alias stub whose icon won't resolve. Launch one by pointing `exe` at its AppsFolder entry: `shell:AppsFolder\<PackageFamilyName>!App`; the dock routes `shell:` paths through `ShellExecute`. Their window is hosted by `ApplicationFrameHost.exe`, which every UWP app shares, so process-name matching can't single one out — set `title` to the app's stable window title (e.g. `Clock`) so click-again and the running pill match it by title. A `shell:` path has no shell icon, so such an entry shows a generic icon unless you give it a custom `icon` — the default **Clock** entry does exactly that, bundling the app's real icon in `assets/clock.png`.

Icons are rendered in the order listed in the active profile's `programs` list. You can also reorder them by dragging icons up or down in the dock, or add/remove entries at runtime via the right-click menu (**Add app** / **Remove from panel**); all changes are saved to `config.json` immediately and take effect without a restart.

## Behavior details

- **Single instance:** only one dock runs per user session. Launching again (e.g. `launch.bat` while the Start-with-Windows instance is already running) shows a short "already running" notice and exits, so a second panel can never overlap the first on hover. The guard is a session-local named mutex; it is released automatically when a process exits or is killed.
- **Trigger zone:** outermost 2 px of the docked monitor's flush edge, clamped to that monitor, and vertically limited to the dock's centered Y-range (its configured height percentage of the monitor — default 50%), so the top-right Close (X) button and upper/lower scrollbar areas stay unobstructed. Seam positions (flush edge facing another screen) are not selectable, because there the trigger would require pixel-precise aiming — the cursor can slide across the seam onto the neighbor screen; the clamp remains as defense-in-depth.
- **Re-anchoring:** if the docked screen disappears (unplugged, or its edge became an inner seam after a display-arrangement change), the dock automatically moves to a valid outer-edge position (right edge of the rightmost screen preferred) — no restart needed.
- **Dwell:** the cursor must stay inside the hotzone for 200 ms continuously; quick sweeps and flicks never open the dock.
- **Drag suppression:** while the left or right mouse button is held (`GetAsyncKeyState`), the dock never triggers.
- **Hidden state:** the window is fully hidden, so it never intercepts clicks meant for underlying scrollbars or window controls.
- **Retraction:** once open, the dock stays while the cursor is within the dock bounds (+10 px); 250 ms after leaving, it slides out and hides.
- **Active indicator:** a small accent pill appears next to icons whose process is running (checked every 1.5 s). Positions never change. Instances the dock launched are tracked by process tree, so batch entries count as running (and switch on click-again) without a title. The pill travels with its icon when you reorder.
- **Drag reorder:** pressing an icon and moving it ≥ 6 px starts a drag (the cursor changes to a move cursor); the icon jumps to whichever row the cursor crosses. Releasing saves the new order to `config.json`; the click that ends the drag never launches the app. The dock stays open while dragging even if the cursor briefly leaves its bounds.
- **Icon tooltip:** hovering an icon for ~400 ms shows a small label to the left of the dock with the entry's configured title (falling back to its display name). The tooltip is a custom topmost label — the dock itself is always-on-top, which would hide a standard Qt tooltip behind the panel. It disappears when you move away, retract, or start a drag.
- **Add / remove / set title:** right-click the dock → **Add app** opens a file picker (defaults to programs; choose any file) and appends the chosen program to the end of the active profile. The new entry's display `name` is the file's base name — except for `.bat`/`.cmd` launchers, which get the containing folder's name (sanitized), since batch files are often generically named like `launch.bat`. Right-click an icon → **Set Title** prompts for the window title (optional for `.bat`/`.cmd` launchers — launch tracking covers instances started from the dock; a title only helps when the app is started outside the panel or has a Windows Terminal console window), **Remove from panel** deletes the entry, or **Copy to profile** lists every profile (the active one grayed out) — picking one appends a standalone copy of the entry to that profile and switches the dock to it; if the target already lists the same program, a warning is shown instead and nothing changes. All persist to `config.json` right away. Note: **Add app** copies the `title` and `match` of an existing entry that points at the same path — in any profile — so a duplicate launcher is ready to use right away. A batch launcher with nothing to copy from works without a title (the dock tracks instances it launches); setting a `title` still helps for apps started outside the panel — see **Scripts / batch files**. Setting a title also replaces the `title` of every other entry that points at the same path — across all profiles — so one fix covers the same app everywhere.
- **Profiles:** right-click the dock → **Profile** lists every profile, the active one check-marked. **Left-click** a profile switches the dock to its app list (icons rebuild, the choice persists). **Right-click a profile** opens **Rename / Duplicate / Delete** alongside the open menus — the menu chain stays visible underneath, and closing either one (picking an item, pressing Escape, or clicking outside) closes both together; on the default **General** profile, Rename and Delete are grayed out with tooltips explaining why. **+ Add profile** prompts for a name (a taken name gets a ` (2)`-style suffix), creates an empty profile and switches to it immediately. Rename pre-fills the current name, warns and aborts on a collision, and keeps the active profile active. Duplicate copies the app list into a new profile placed right after the source, without switching. Individual apps can also be moved between profiles with **Copy to profile** on an icon (see **Add / remove / set title** above). Delete asks for confirmation; deleting the active profile falls back to **General**. Profile dialogs appear above the always-on-top dock, centered on its monitor, with hover-retract frozen while they're open.
- **Settings (bar height):** right-click the dock → **Settings** opens a modal with a **Bar height** slider spanning 25%–90% of the monitor's height (default 50%). Dragging the slider resizes the dock **live**, while the dialog is open; the hover-retract timer is paused so the dock stays visible behind it. The ↻ icon resets to the default. The value is written to `config.json` when the dialog closes, but only if it changed.
- **Settings (panel opacity):** the same modal has a **Panel opacity** slider (20%–100%, default 84% — the original hardcoded translucency) that changes the background fill's opacity **live** as you drag. Only the painted background changes; icons, the active pill and the border keep their colors. The ↻ icon resets to the default, and the value persists with the rest of the settings when the dialog closes.
- **Settings (Start with Windows):** the checkbox manages the per-user startup entry (`HKCU\…\Run`, value `App Panel`) — checking it writes an entry that runs `venv\Scripts\pythonw.exe main.py` (silent at sign-in), or `launch.bat` when the venv is missing (bootstraps it). Unchecking removes the entry. The change applies immediately and persists with the rest of the settings; if the registry write fails, the checkbox reverts and a warning explains why. The saved flag is only updated when the registry change succeeds, so it never claims an entry that isn't there. Note: the entry is only managed when the checkbox is toggled — moving the app folder afterwards requires re-toggling (or re-checking) to update the path.
- **Backup (Export / Import json):** the Settings modal's **Backup** section offers **Export json** (save picker — a `.json` suffix is added automatically; a failed write warns instead of crashing) and **Import json** (open picker). Import parses and validates the file first — anything without a `profiles` list of named profiles is rejected with an error dialog, so an arbitrary JSON file can never replace your panel with defaults — then asks for confirmation showing the profile/app counts and the active profile name. On confirmation the dock replaces its profiles, rebuilds the icons, applies the imported bar height / opacity / dock position / Start-with-Windows preference **live** (a position not available on this machine — an inner seam or a disconnected screen — is normalized like at startup; a file without a `settings` section keeps the current settings; a failed startup-entry write keeps the old preference and warns) and writes `config.json`. Exported files carry `app_panel_backup` / `version` / `exported_at` metadata plus `profiles`, `active_profile` and `settings`; program entries keep exactly the `config.json` fields (`name`, `exe`, `icon`, `title`, `match`).
- **Help:** right-click the dock → **Help** opens a small read-only modal with the short version of the guidance above (the text can be highlighted and copied, e.g. with the mouse or Ctrl+A / Ctrl+C): `.exe` apps need no setup (matched by process name); `.bat`/`.cmd` entries need no title either — the dock tracks the instance it launched by process tree, so click-again switches to it while it runs; a title still helps when the app is started outside the panel or its window is a console hosted by Windows Terminal, and a stable name makes that reliable — `title MyApp` as the first line of the .bat pins the window's title and **Set Title** on the icon records the same name, so the dock can find the window however the app was launched. Closes with **Close** or Escape.
- **About:** right-click the dock → **About** shows a small modal with the app's title and current version. Closes with **OK** or Escape.
- **Exit:** right-click the dock (panel or its transparent margins) and choose **Close App Panel** to quit. The hover-retract timer is paused while any menu is open, so the dock won't slide away underneath it.

## Project layout

```
main.py          dock window, polling state machine, launch/switch logic
win32_utils.py   ctypes Win32 helpers (monitors, cursor, windows, DWM, icons)
assets/clock.png bundled Clock app icon (used by the default Clock entry)
config.json      profiles, app lists, settings
requirements.txt PySide6 (pre-compiled wheels only)
launch.bat       venv bootstrap + silent launcher
kill.bat         emergency stop — force-kills the dock when it's unreachable
reset_position.py failsafe dock-position reset used by kill.bat
venv/            local virtual environment (created on first run)
```

## Troubleshooting

- **Dock doesn't appear:** check the docking position in **Settings** (right-click the dock) — the dock attaches to the chosen edge of the chosen monitor; seam options are grayed out, and the dock re-anchors automatically if the current screen goes away (default: right edge of the rightmost screen).
- **Dock unreachable (off-screen or stranded):** run **`kill.bat`** in the project folder. It (1) force-stops exactly the dock's processes — the venv wrapper + worker pair — and nothing else (other Python apps are never touched), then (2) resets the dock position in `config.json` to the failsafe default (the right edge of the rightmost monitor, falling back to the left edge) so the next launch docks somewhere reachable. Only `settings.dock_side` / `settings.dock_device` change; every other setting and program list is preserved, and the write is atomic. The single-instance lock is released when the processes die, so `launch.bat` can start it again immediately.
- **Nothing happens on hover:** move the cursor to the very outer edge (last 2 px) of the *docked* monitor's flush edge — e.g. the right edge when docked right — within the dock's vertical range, and hold still for ~200 ms.
- **Why no acrylic backdrop:** the DWM acrylic surface (`DWMWA_SYSTEMBACKDROP_TYPE`) paints a square tinted rectangle behind the window; its square edges show through the panel's rounded corners whenever the background behind the dock is light. The panel's own translucency provides the frosted look instead.
- **Self-test:** `venv\Scripts\python.exe main.py --selftest` verifies config loading, monitor detection, process enumeration and icon extraction without opening the dock.
