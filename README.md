# App Panel

A lightweight, ultra-fast, auto-hiding secondary dock/launchbar for Windows 11, built with **Python + PySide6** and the built-in `ctypes` Win32 API. No Rust, no C++ compiler, no Visual Studio Build Tools — everything installs from standard pre-compiled wheels.

The dock sticks to the **outer right edge of the rightmost monitor** and behaves like a curated launchbar / app switcher: it only ever shows the programs you list in `config.json`, in a fixed order. It never populates with arbitrary open windows.

## Features

- **Edge-triggered auto-hide** — a 2 px hotzone along the right monitor edge reveals the dock after a 200 ms hover dwell; it slides back out 250 ms after the cursor leaves (plus a 10 px buffer).
- **Anti-scrollbar / anti-close-button protection** — the trigger zone covers only the middle 50% of the monitor's height, and the dock never triggers while a mouse button is held down (scrollbar drags, window-control clicks).
- **Dynamic multi-monitor support** — monitor bounds are queried live via `EnumDisplayMonitors` / `GetMonitorInfoW`; nothing is hardcoded, and DPI scaling is handled.
- **Launch-or-switch** — clicking an icon restores and focuses the app if it's already running, otherwise launches it. A small accent pill marks running apps without moving any icon.
- **Right-click to exit** — right-clicking anywhere on the dock opens a small menu with **Close App Panel**, which quits the dock completely.
- **Windows 11 styling** — frameless, always-on-top, hidden from Alt+Tab and the taskbar (`Qt.Tool`), translucent dark panel with **12 px rounded corners on the left side only** (the right edge sits flush against the monitor edge) and a subtle inner border. No DWM acrylic backdrop: its square surface would show through the rounded corners against light backgrounds.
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
  "programs": [
    { "name": "File Explorer", "exe": "explorer.exe" },
    { "name": "Notepad", "exe": "notepad.exe" },
    { "name": "Calculator", "exe": "calc.exe", "match": ["Calculator.exe"] },
    { "name": "Windows Terminal", "exe": "wt.exe", "match": ["WindowsTerminal.exe"] }
  ]
}
```

| Field | Required | Description |
|---|---|---|
| `name` | no | Label shown as the icon tooltip. Defaults to the executable name. |
| `exe` | yes | Executable path or name. Absolute paths, bare names on `PATH` (e.g. `wt.exe`), and `%SystemRoot%\System32` names all work. |
| `icon` | no | Path to a custom icon file. When omitted, the dock looks for an icon **next to `exe`**: first an `.ico` with the same base name (`app.bat` → `app.ico`), then a generic `favicon.ico` in the same folder; if neither exists, it falls back to the native Windows icon of the executable. |
| `match` | no | Extra process names to consider when checking whether the app is already running. Use this for stub launchers (e.g. `calc.exe` actually starts `Calculator.exe`). |
| `title` | no | Window title used for switch-to-running and the running indicator when process names can't identify the app. Matched case-insensitively against visible window titles. Ideal for `.bat` launchers whose real process (`cmd.exe`, `python.exe`) is shared with other programs. |

### Scripts / batch files (`.bat`, `.cmd`)

Launching a `.bat`/`.cmd` works, and a `favicon.ico` next to it is used as the icon. However, a batch file runs as **`cmd.exe`** (or whatever it spawns), so the dock cannot identify "your script" by its `.bat` name. To make **click-again switches to the running instance instead of relaunching**, add a `match` entry naming the real process the script ends up running:

```json
{ "name": "My Tool", "exe": "C:\\Scripts\\mytool.bat", "match": ["python.exe"] }
```

Note: launching a `.bat` from the dock may open a console window, since the dock itself runs without one.

Icons are rendered in the exact order listed. Adding or removing entries changes the dock immediately on next launch.

## Behavior details

- **Trigger zone:** outermost 2 px of the right monitor, vertically limited to the dock's centered Y-range (middle 50% of the monitor height), so the top-right Close (X) button and upper/lower scrollbar areas stay unobstructed.
- **Dwell:** the cursor must stay inside the hotzone for 200 ms continuously; quick sweeps and flicks never open the dock.
- **Drag suppression:** while the left or right mouse button is held (`GetAsyncKeyState`), the dock never triggers.
- **Hidden state:** the window is fully hidden, so it never intercepts clicks meant for underlying scrollbars or window controls.
- **Retraction:** once open, the dock stays while the cursor is within the dock bounds (+10 px); 250 ms after leaving, it slides out and hides.
- **Active indicator:** a small accent pill appears next to icons whose process is running (checked every 1.5 s). Positions never change.
- **Exit:** right-click the dock (panel or its transparent margins) and choose **Close App Panel** to quit. The hover-retract timer is paused while the menu is open, so the dock won't slide away underneath it.

## Project layout

```
main.py          dock window, polling state machine, launch/switch logic
win32_utils.py   ctypes Win32 helpers (monitors, cursor, windows, DWM, icons)
config.json      curated program list
requirements.txt PySide6 (pre-compiled wheels only)
launch.bat       venv bootstrap + silent launcher
venv/            local virtual environment (created on first run)
```

## Troubleshooting

- **Dock doesn't appear:** make sure you have a dual-monitor setup with the secondary monitor on the **right** of the primary; the dock only attaches to the rightmost monitor.
- **Nothing happens on hover:** move the cursor to the very outer edge (last 2 px) of the right monitor, in its vertical middle, and hold still for ~200 ms.
- **Why no acrylic backdrop:** the DWM acrylic surface (`DWMWA_SYSTEMBACKDROP_TYPE`) paints a square tinted rectangle behind the window; its square edges show through the panel's rounded corners whenever the background behind the dock is light. The panel's own translucency provides the frosted look instead.
- **Self-test:** `venv\Scripts\python.exe main.py --selftest` verifies config loading, monitor detection, process enumeration and icon extraction without opening the dock.
