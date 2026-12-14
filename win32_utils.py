"""Win32 helpers for App Panel.

Pure ``ctypes`` bindings -- no compiled extensions, no Visual Studio Build
Tools required. Everything here runs against the standard Windows API
shipped with the OS.

All coordinates returned by these helpers are in **physical pixels** (the
process is per-monitor DPI aware because PySide6/Qt sets that at startup),
so they line up with ``EnumDisplayMonitors`` / ``GetCursorPos`` results.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import winreg
from ctypes import wintypes

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
dwmapi = ctypes.windll.dwmapi
gdi32 = ctypes.windll.gdi32

# --- constants -------------------------------------------------------------
SW_RESTORE = 9
SWP_NOACTIVATE = 0x0010
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_CLOAKED = 14

#: MONITORINFOF_PRIMARY flag bit in ``MONITORINFO.dwFlags``.
MONITORINFOF_PRIMARY = 1

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TH32CS_SNAPPROCESS = 0x00000002

VK_LBUTTON = 0x01
VK_RBUTTON = 0x02

#: Width (px) of the trigger strip along the docked monitor's flush edge.
HOTZONE_PX = 2


# --- structures -----------------------------------------------------------
class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_void_p),  # ULONG_PTR
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


# --- monitor / cursor helpers ---------------------------------------------
def get_rightmost_monitor() -> dict | None:
    """Return the bounding box of the rightmost monitor in physical pixels.

    Result keys: ``left``, ``top``, ``right``, ``bottom``, ``device``.
    Uses the virtual-screen metrics plus ``MonitorFromPoint`` /
    ``GetMonitorInfoW`` so no pixel coordinates are ever hardcoded.
    """
    SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
    SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79
    vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    if vw <= 0 or vh <= 0:
        return None

    best: dict | None = None
    seen: set[int] = set()
    # Sample the right edge at several heights so monitors of differing
    # heights are all considered; the one with the largest right wins.
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        point = wintypes.POINT(vx + vw - 1, vy + int(vh * frac))
        hmon = user32.MonitorFromPoint(point, 2)  # MONITOR_DEFAULTTONEAREST
        if not hmon or int(hmon) in seen:
            continue
        seen.add(int(hmon))
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if not user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            continue
        rect = info.rcMonitor
        if best is None or rect.right > best["right"]:
            best = {
                "left": rect.left,
                "top": rect.top,
                "right": rect.right,
                "bottom": rect.bottom,
                "device": info.szDevice,
            }
    return best


def get_monitor_dpi(device: str) -> float:
    """Physical DPI of the monitor identified by its device path.

    Returns ``dpi / 96`` (the scale factor Qt would report for that
    monitor), or 1.0 if the query fails.
    """
    LOGPIXELSX = 88
    hdc = gdi32.CreateDCW("DISPLAY", device, None, None)
    if not hdc:
        return 1.0
    try:
        dpi = gdi32.GetDeviceCaps(hdc, LOGPIXELSX)
        return dpi / 96.0 if dpi else 1.0
    finally:
        gdi32.DeleteDC(hdc)


_monitor_cache_key: tuple | None = None
_monitor_cache: list[dict] = []


def get_monitors() -> list[dict]:
    """Return every connected monitor, in physical pixels.

    Result keys per monitor: ``left``, ``top``, ``right``, ``bottom``,
    ``device``, ``primary`` (bool). Enumerates by sampling a grid of
    points across the virtual screen and resolving each with
    ``MonitorFromPoint`` / ``GetMonitorInfoW`` — ``EnumDisplayMonitors``
    delivered NULL handles on some machines, so it is not used. Results
    are cached until the virtual-screen metrics change; do not mutate the
    returned list.
    """
    global _monitor_cache_key, _monitor_cache
    SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
    SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79
    vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    if vw <= 0 or vh <= 0:
        return []
    key = (vx, vy, vw, vh)
    if key == _monitor_cache_key:
        return _monitor_cache

    monitors: dict[str, dict] = {}
    steps = 24  # grid resolution: any reasonably sized monitor is hit
    for i in range(steps):
        for j in range(steps):
            point = wintypes.POINT(
                vx + int(vw * (i + 0.5) / steps),
                vy + int(vh * (j + 0.5) / steps),
            )
            hmon = user32.MonitorFromPoint(point, 0)  # MONITOR_DEFAULTTONULL
            if not hmon:
                continue
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            if not user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                continue
            device = info.szDevice
            if device in monitors:
                continue
            rect = info.rcMonitor
            monitors[device] = {
                "left": rect.left,
                "top": rect.top,
                "right": rect.right,
                "bottom": rect.bottom,
                "device": device,
                "primary": bool(info.dwFlags & MONITORINFOF_PRIMARY),
            }
    _monitor_cache_key = key
    _monitor_cache = list(monitors.values())
    return _monitor_cache


def get_primary_monitor() -> dict | None:
    """The monitor flagged primary; falls back to the one anchored at (0, 0)."""
    monitors = get_monitors()
    if not monitors:
        return None
    for monitor in monitors:
        if monitor["primary"]:
            return monitor
    for monitor in monitors:
        if monitor["left"] == 0 and monitor["top"] == 0:
            return monitor
    return monitors[0]


def get_secondary_monitor() -> dict | None:
    """The non-primary monitor closest to the primary one ("second" screen).

    With exactly two monitors this is simply the other one. Returns None
    when only one monitor is connected.
    """
    monitors = get_monitors()
    primary = get_primary_monitor()
    if primary is None or len(monitors) < 2:
        return None

    def _center(monitor: dict) -> tuple[float, float]:
        return (
            (monitor["left"] + monitor["right"]) / 2.0,
            (monitor["top"] + monitor["bottom"]) / 2.0,
        )

    px, py = _center(primary)
    best: dict | None = None
    best_dist: float | None = None
    for monitor in monitors:
        if monitor is primary:
            continue
        mx, my = _center(monitor)
        dist = (mx - px) ** 2 + (my - py) ** 2
        if best_dist is None or dist < best_dist:
            best, best_dist = monitor, dist
    return best


def get_virtual_screen() -> tuple[int, int, int, int] | None:
    """Bounding box of the virtual screen: ``(left, top, width, height)``.

    Returns None if the metrics are unavailable. ``left`` / ``left + width``
    are the outermost x values of the desktop — the only places the cursor can
    be clamped against, which is what makes an outer-edge dock trigger
    overshoot-proof.
    """
    SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
    SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79
    vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    if vw <= 0 or vh <= 0:
        return None
    return vx, vy, vw, vh


def default_dock_position(default_side: str = "right") -> tuple[str, str]:
    """A valid outer-edge dock position ``(side, device)``.

    Preference: the right edge of a monitor sitting on the desktop's right
    boundary (the primary preferred among those), then the left edge of a
    monitor on the left boundary — the classic rightmost-edge dock on a
    typical horizontal layout. Falls back to ``default_side`` with the
    primary (or first) monitor when nothing resolves. Shared by the dock's
    startup re-anchoring and ``reset_position.py`` (kill.bat failsafe).
    """
    monitors = get_monitors()
    if not monitors:
        return (default_side, "")
    primary = get_primary_monitor()
    fallback = primary["device"] if primary is not None else monitors[0]["device"]
    vs = get_virtual_screen()
    if vs is None:
        return (default_side, fallback)
    vx, _vy, vw, _vh = vs
    for side in ("right", "left"):
        candidates = [
            m for m in monitors
            if (m["left"] <= vx if side == "left" else m["right"] >= vx + vw)
        ]
        if candidates:
            preferred = next(
                (
                    m for m in candidates
                    if primary is not None and m["device"] == primary["device"]
                ),
                candidates[0],
            )
            return (side, preferred["device"])
    return (default_side, fallback)


def get_cursor_pos() -> tuple[int, int]:
    """Physical-pixel cursor position."""
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def is_mouse_button_held() -> bool:
    """True while the left or right mouse button is physically held down.

    Used to suppress the dock while the user drags a scrollbar or selects
    text near the screen edge.
    """
    return bool(
        (user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)
        or (user32.GetAsyncKeyState(VK_RBUTTON) & 0x8000)
    )


def get_window_rect(hwnd) -> tuple[int, int, int, int]:
    """Physical-pixel bounds of a native window."""
    rect = wintypes.RECT()
    user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def set_window_pos(hwnd, x: int, y: int, w: int, h: int) -> None:
    """Move/resize a native window using physical pixel coordinates."""
    user32.SetWindowPos(
        ctypes.c_void_p(hwnd),
        ctypes.c_void_p(-1),  # HWND_TOPMOST
        x,
        y,
        w,
        h,
        SWP_NOACTIVATE,
    )


# --- window / process enumeration -----------------------------------------
def get_process_image_name(pid: int) -> str:
    """Full executable path for ``pid`` (empty string if unavailable)."""
    kernel32.OpenProcess.restype = wintypes.HANDLE
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buf))
        ok = kernel32.QueryFullProcessImageNameW(
            handle, 0, buf, ctypes.byref(size)
        )
        return buf.value if ok else ""
    finally:
        kernel32.CloseHandle(handle)


def iter_top_windows(exclude_hwnd=None) -> list[tuple[int, int, str]]:
    """Return ``(hwnd, pid, exe_path)`` for visible top-level windows.

    Skips the shell window, tool windows and DWM-cloaked (hidden UWP)
    windows so results behave like real, user-visible apps.
    """
    user32.GetShellWindow.restype = wintypes.HWND
    shell = user32.GetShellWindow()
    results: list[tuple[int, int, str]] = []
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        if shell and int(hwnd) == int(shell):
            return True
        if exclude_hwnd is not None and int(hwnd) == int(exclude_hwnd):
            return True
        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if ex_style & WS_EX_TOOLWINDOW:
            return True
        cloaked = wintypes.DWORD(1)
        dwmapi.DwmGetWindowAttribute(
            ctypes.c_void_p(hwnd), DWMWA_CLOAKED, ctypes.byref(cloaked), 4
        )
        if cloaked.value:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        results.append((int(hwnd), pid.value, get_process_image_name(pid.value)))
        return True

    user32.EnumWindows(enum_proc(_callback), 0)
    return results


def find_window_for_exe(candidates) -> int | None:
    """Find a visible window whose process matches one of ``candidates``.

    ``candidates`` is a string or list of executable paths/names; matching
    is done on the executable base name, case-insensitively.
    """
    if isinstance(candidates, str):
        candidates = [candidates]
    names = {os.path.basename(c).lower() for c in candidates if c}
    if not names:
        return None
    for hwnd, _pid, image in iter_top_windows():
        if image and os.path.basename(image).lower() in names:
            return hwnd
    return None


def get_window_title(hwnd) -> str:
    """Window text/title of ``hwnd`` (empty string on failure)."""
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(ctypes.c_void_p(hwnd), buf, len(buf))
    return buf.value


def find_window_for_title(title: str) -> int | None:
    """Find a visible top-level window whose title matches case-insensitively."""
    if not title:
        return None
    want = title.strip().lower()
    for hwnd, _pid, _image in iter_top_windows():
        if get_window_title(hwnd).strip().lower() == want:
            return hwnd
    return None


def list_window_titles() -> set[str]:
    """Lowercased titles of all visible top-level windows."""
    return {get_window_title(h).strip().lower() for h, _p, _i in iter_top_windows()}


def restore_and_focus(hwnd) -> None:
    """Un-minimize (if needed) and bring a window to the foreground."""
    h = ctypes.c_void_p(hwnd)
    if user32.IsIconic(h):
        user32.ShowWindow(h, SW_RESTORE)
    user32.BringWindowToTop(h)
    user32.SetForegroundWindow(h)


def _iter_processes() -> list[tuple[int, int, str]]:
    """``(pid, parent_pid, exe_name)`` for every running process, one snapshot.

    ``exe_name`` is lowercased. Shared by the running-name set and the
    process-tree helpers so parent/child data is gathered in a single pass.
    """
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == -1:
        return []
    rows: list[tuple[int, int, str]] = []
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
            while True:
                rows.append(
                    (
                        entry.th32ProcessID,
                        entry.th32ParentProcessID,
                        entry.szExeFile.lower(),
                    )
                )
                if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                    break
    finally:
        kernel32.CloseHandle(snapshot)
    return rows


def get_running_process_names() -> set[str]:
    """Set of lowercased executable file names currently running."""
    return {name for _pid, _ppid, name in _iter_processes()}


def get_process_tree(root_pid: int) -> set[int]:
    """``root_pid`` plus every process it transitively started.

    Returns an empty set when ``root_pid`` is no longer running. Parent/child
    links come from each process's recorded parent PID (one snapshot), so a
    batch launcher's ``cmd.exe`` and the apps it spawns are all included.
    """
    rows = _iter_processes()
    pids = {pid for pid, _ppid, _name in rows}
    if root_pid not in pids:
        return set()
    children: dict[int, list[int]] = {}
    for pid, ppid, _name in rows:
        children.setdefault(ppid, []).append(pid)
    tree = {root_pid}
    frontier = [root_pid]
    while frontier:
        nxt: list[int] = []
        for pid in frontier:
            for child in children.get(pid, ()):
                if child not in tree:
                    tree.add(child)
                    nxt.append(child)
        frontier = nxt
    return tree


def find_window_for_tree(root_pid: int) -> int | None:
    """First visible top-level window owned by ``root_pid``'s process tree.

    Lets the dock switch to the instance it launched even when the window's
    process — a child of the batch launcher's ``cmd.exe`` — shares a name with
    other programs, so no window title is needed.
    """
    tree = get_process_tree(root_pid)
    if not tree:
        return None
    for hwnd, pid, _image in iter_top_windows():
        if pid in tree:
            return hwnd
    return None


def apply_dwm_styles(hwnd) -> None:
    """Best-effort Windows 11 dark title bar for ``hwnd``.

    Older Windows builds simply ignore the unsupported attribute. The DWM
    acrylic backdrop (``DWMWA_SYSTEMBACKDROP_TYPE``) is deliberately NOT
    used: it paints a square tinted rectangle behind the window, whose
    square edges show through the panel's rounded corners against light
    backgrounds.
    """
    h = ctypes.c_void_p(hwnd)
    try:
        dark = wintypes.BOOL(1)
        dwmapi.DwmSetWindowAttribute(
            h,
            DWMWA_USE_IMMERSIVE_DARK_MODE,
            ctypes.byref(dark),
            ctypes.sizeof(dark),
        )
    except Exception:
        pass


# --- launch helpers ---------------------------------------------------------
def resolve_exe(name_or_path: str) -> str:
    """Resolve a config ``exe`` value to a launchable path.

    Supports absolute paths, bare names found on ``PATH`` (e.g. ``wt.exe``)
    and bare names that live in ``%SystemRoot%\\System32``.
    """
    path = os.path.expandvars(name_or_path)
    if os.path.isabs(path) and os.path.exists(path):
        return path
    found = shutil.which(path)
    if found:
        return found
    candidate = os.path.join(
        os.environ.get("SystemRoot", r"C:\Windows"), "System32", path
    )
    if os.path.exists(candidate):
        return candidate
    return path


def launch(exe_path: str) -> int | None:
    """Start ``exe_path`` detached; returns the child's PID, or None.

    The PID lets the dock remember the instance it started and — via the
    process tree — the windows it owns, so batch launchers can be switched to
    without a window title. Shortcut and ``shell:`` (Store/UWP) targets return
    None: ``os.startfile`` gives no handle to track.

    Non-shortcut targets run with their own folder as the working
    directory — what Explorer does on double-click. Batch files commonly
    use relative paths (``.\\python_embeded\\python.exe``) that only
    resolve from that folder; inheriting the dock's cwd broke them.
    """
    try:
        if exe_path.lower().endswith(".lnk") or exe_path.lower().startswith("shell:"):
            # CreateProcess can't follow shortcuts or shell: paths (Store/UWP
            # apps launch via shell:AppsFolder\<AUMID>); ShellExecute can.
            os.startfile(exe_path)
            return None
        kwargs = {"close_fds": True}
        cwd = os.path.dirname(exe_path)
        if cwd and os.path.isdir(cwd):
            kwargs["cwd"] = cwd
        return subprocess.Popen([exe_path], **kwargs).pid
    except OSError:
        return None


# --- Windows startup (autostart) ---------------------------------------------

#: Per-user startup key (HKCU Run) — no admin rights required.
AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

#: Value name under ``AUTOSTART_KEY`` for this app.
AUTOSTART_VALUE = "App Panel"


def set_start_with_windows(enabled: bool, target: str) -> bool:
    """Add/remove the HKCU Run entry that launches ``target`` at sign-in.

    ``target`` is the command line stored in the Run value (the caller quotes
    paths). Returns True on success — including the already-in-the-desired-
    state cases (disabling when no entry exists) — and False when the
    registry write or removal failed, so callers never claim an entry that
    isn't there.
    """
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_ALL_ACCESS
        )
    except FileNotFoundError:
        if not enabled:
            return True  # nothing to remove
        try:
            key = winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_ALL_ACCESS
            )
        except OSError:
            return False
    except OSError:
        return False
    try:
        if enabled:
            winreg.SetValueEx(key, AUTOSTART_VALUE, 0, winreg.REG_SZ, target)
        else:
            try:
                winreg.DeleteValue(key, AUTOSTART_VALUE)
            except FileNotFoundError:
                pass  # nothing to remove
        return True
    except OSError:
        return False
    finally:
        key.Close()


# --- single instance ----------------------------------------------------------

#: Named mutex (``Local`` namespace = this user session only) that keeps one
#: dock instance running. The handle stays open for the process lifetime and
#: the OS releases it on exit, so a killed or crashed dock never leaves a
#: stale lock behind.
SINGLE_INSTANCE_MUTEX = r"Local\AppPanelDock.SingleInstance"


def acquire_single_instance() -> bool:
    """Claim the single-instance mutex; False when a dock is already running.

    Call this before building any UI. A second instance should exit — after
    :func:`show_single_instance_notice`, if desired — instead of docking a
    second panel over the first (two panels at the same screen edge alternate
    on hover and look like flickering between the two lists).
    """
    ERROR_ALREADY_EXISTS = 183
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    handle = kernel32.CreateMutexW(None, False, SINGLE_INSTANCE_MUTEX)
    if not handle:
        return True  # best effort: run anyway if the mutex can't be created
    return kernel32.GetLastError() != ERROR_ALREADY_EXISTS


def show_single_instance_notice() -> None:
    """Tell the user why a second launch did nothing."""
    user32.MessageBoxW.argtypes = [
        wintypes.HWND,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.UINT,
    ]
    user32.MessageBoxW(
        None,
        "App Panel is already running.\nLook at the edge of your monitors.",
        "App Panel",
        0x40,  # MB_ICONINFORMATION
    )
