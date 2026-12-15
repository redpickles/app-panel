"""App Panel -- a lightweight, auto-hiding edge dock for Windows 11.

A curated launchbar / app switcher that hugs a chosen edge of a chosen
monitor (primary or secondary, left or right — see ``config.json`` settings;
default: the right edge of the secondary monitor). It never populates with
arbitrary running windows: only the programs listed in ``config.json`` are
shown, and their order can be rearranged by dragging icons up or down
(persisted to ``config.json``). Programs are grouped into **profiles** —
independent app lists (the default ``General`` plus user-defined ones) that
can be switched between from the dock's right-click menu.

Run with ``launch.bat`` (or ``venv\\Scripts\\pythonw.exe main.py``).
"""

from __future__ import annotations

import json
import os
import sys
import time
from contextlib import contextmanager
from pathlib import PureWindowsPath

from PySide6.QtCore import (
    QEasingCurve,
    QAbstractAnimation,
    QFileInfo,
    QPoint,
    Property,
    QRect,
    QSize,
    QTimer,
    QPropertyAnimation,
    Qt,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFileIconProvider,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSlider,
    QStyle,
    QTextBrowser,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import win32_utils as win32

__version__ = "0.2.4.16"

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(_SCRIPT_DIR, "config.json")

# --- behavior tuning --------------------------------------------------------
POLL_INTERVAL_MS = 35          # cursor polling rate (30-40 ms band)
DWELL_SECONDS = 0.200          # hover time before the dock reveals
RETRACT_GRACE_SECONDS = 0.250  # time outside the dock before it hides
RETRACT_BUFFER_PX = 10         # extra margin around the dock while open
PANEL_WIDTH_LOGICAL = 72       # dock width in logical (DPI-independent) px
MIN_BAR_HEIGHT_PCT = 25        # slider minimum: dock height as % of monitor height
DEFAULT_BAR_HEIGHT_PCT = 50    # default dock height (% of monitor height)
MAX_BAR_HEIGHT_PCT = 90        # slider maximum: dock height as % of monitor height
MIN_PANEL_OPACITY_PCT = 20     # slider minimum: panel background opacity
DEFAULT_PANEL_OPACITY_PCT = 84  # default: the panel's original hardcoded alpha (215/255)
MAX_PANEL_OPACITY_PCT = 100    # slider maximum: panel background opacity
DOCK_SIDES = ("left", "right")           # which edge of the screen the dock hugs
DEFAULT_DOCK_SIDE = "right"
#: Legacy ``dock_screen`` values, still migrated to device names on load.
LEGACY_DOCK_SCREENS = ("primary", "secondary")
LEGACY_DEFAULT_SCREEN = "secondary"      # old default: right edge of the rightmost monitor
ICON_SIZE = 32                 # icon size in logical px
CORNER_RADIUS = 12             # panel corner radius, left side only
ANIMATION_MS = 180             # slide-in / slide-out duration
ACTIVE_POLL_MS = 1500          # "is this app running?" refresh interval
TOOLTIP_DELAY_MS = 400         # hover time before an icon tooltip appears
TIP_MAX_WIDTH_PX = 260         # tooltip text wraps beyond this width

PILL_ACTIVE = "background-color: #4cc2ff; border-radius: 2px;"
PILL_IDLE = "background: transparent;"

QSS = """
QToolButton {
    background: transparent;
    border: none;
    border-radius: 8px;
    padding: 4px;
}
QToolButton:hover {
    background-color: rgba(255, 255, 255, 0.12);
}
QToolButton:pressed {
    background-color: rgba(255, 255, 255, 0.20);
}
"""

#: The default profile's name. It always exists and can't be renamed or deleted.
DEFAULT_PROFILE_NAME = "General"

#: Fallback list used when config.json is missing or unreadable.
DEFAULT_ENTRIES = [
    {"name": "File Explorer", "exe": "explorer.exe"},
    {"name": "Notepad", "exe": "notepad.exe"},
    {"name": "Calculator", "exe": "calc.exe", "match": ["Calculator.exe"]},
    # Store/UWP app: launch via shell:AppsFolder; its window is hosted by
    # ApplicationFrameHost.exe (shared by every UWP app), so process-name
    # matching can't pick it out — the stable window title does. A shell:
    # path has no shell icon, so the entry bundles the app's real icon
    # (Square44x44Logo from the Clock package, 256 px) in assets/.
    {
        "name": "Clock",
        "exe": "shell:AppsFolder\\Microsoft.WindowsAlarms_8wekyb3d8bbwe!App",
        "title": "Clock",
        "icon": os.path.join(_SCRIPT_DIR, "assets", "clock.png"),
    },
]


def _note(message: str) -> None:
    """Best-effort console note (invisible under ``pythonw``, where stdout is None)."""
    if sys.stdout is not None:
        print(f"App Panel: {message}")


def _config_file_unusable(path: str) -> bool:
    """True when ``path`` exists but can't be read as a JSON object."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True
    return not isinstance(data, dict)


def _quarantine_corrupt_config(path: str) -> bool:
    """Move an unusable ``config.json`` aside to ``path + ".bak"``.

    Returns True when the file was moved (its contents survive in the
    backup), False when it could not be moved (locked, read-only, or the
    backup name is taken). Callers must not overwrite the file in that
    case.
    """
    try:
        os.replace(path, path + ".bak")
        return True
    except OSError:
        return False


def _read_config_data(path: str = CONFIG_PATH) -> dict:
    """Read ``config.json`` as a dict; empty dict when missing or unusable.

    A file that exists but can't be parsed as a JSON object (or can't be
    opened) is moved aside to ``config.json.bak`` so its contents survive
    instead of being silently replaced by defaults; when it can't be moved,
    ``save_config`` refuses to overwrite it.
    """
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        data = None
    if isinstance(data, dict):
        return data
    if _quarantine_corrupt_config(path):
        _note(f"{os.path.basename(path)} could not be read; moved to config.json.bak")
    else:
        _note(
            f"{os.path.basename(path)} could not be read and could not be moved "
            "aside; changes will not be saved to it"
        )
    return {}


def _normalize_entry(item) -> dict | None:
    """One config program item as a dock entry; None when it has no exe."""
    if not isinstance(item, dict):
        return None
    exe = str(item.get("exe", "")).strip()
    if not exe:
        return None
    return {
        "name": str(item.get("name") or os.path.basename(exe)),
        "exe": exe,
        "resolved": win32.resolve_exe(exe),
        "icon": str(item.get("icon", "")).strip(),
        "title": str(item.get("title", "")).strip(),
        "match": [str(m) for m in item.get("match", []) if m],
    }


def _sanitize_name(text: str) -> str:
    """Make ``text`` safe to use as an entry display name.

    Drops control characters (C0 range and DEL) and collapses whitespace
    runs into single spaces. Folder names on Windows can't contain most
    punctuation anyway, so this only guards against odd characters.
    """
    cleaned = "".join(ch for ch in text if ch >= " " and ch != "\x7f")
    return " ".join(cleaned.split())


def _default_name(path: str) -> str:
    """Derive the display name for a newly added entry from its path.

    ``.bat``/``.cmd`` launchers often have generic file names
    (``run.bat``, ``launch.bat``) that identify nothing, so for those the
    containing folder's name is used instead (sanitized). Every other
    program keeps its file base name. A launcher directly at a drive root
    has no folder name and falls back to the file base name.
    """
    base = os.path.splitext(os.path.basename(path))[0]
    if os.path.splitext(path)[1].lower() in (".bat", ".cmd"):
        w = PureWindowsPath(path)
        if w.drive.startswith("\\\\"):
            # UNC path: the share is part of the drive (\\server\share).
            folder = w.drive.rsplit("\\", 1)[-1]
        else:
            folder = w.parent.name  # "" at drive roots
        folder = _sanitize_name(folder)
        if folder:
            return folder
    return base


def _entry_path_key(entry: dict) -> str:
    """Normalized key identifying the program an entry launches.

    The resolved path when present, else the configured ``exe``, case-
    normalized. Shared by title propagation and duplicate-add detection, so
    both agree on what "the same app" means.
    """
    return os.path.normcase(entry.get("resolved") or entry.get("exe", ""))


def load_profiles(path: str = CONFIG_PATH) -> tuple[list[dict], str]:
    """Load the profiles from ``config.json`` as ``(profiles, active_name)``.

    Each profile is ``{"name": str, "entries": [dock entry, ...]}`` — its
    own independent app list. The default ``General`` profile always exists
    (it can't be renamed or deleted). Legacy configs without a ``profiles``
    key are migrated on load: the old flat ``programs`` list becomes the
    General profile (or the built-in default list when nothing is
    configured). The active profile is ``active_profile`` when it exists,
    otherwise General.
    """
    raw = _read_config_data(path)

    profiles: list[dict] = []
    data = raw.get("profiles")
    if isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", "")).strip()
            if not name:
                continue
            entries: list[dict] = []
            programs = item.get("programs")
            if isinstance(programs, list):
                for prog in programs:
                    entry = _normalize_entry(prog)
                    if entry is not None:
                        entries.append(entry)
            profiles.append({"name": name, "entries": entries})

    if not profiles:
        # Legacy config: migrate the flat programs list into General.
        entries: list[dict] = []
        legacy = raw.get("programs")
        if isinstance(legacy, list):
            for prog in legacy:
                entry = _normalize_entry(prog)
                if entry is not None:
                    entries.append(entry)
        if not entries:
            entries = [
                e for e in (_normalize_entry(p) for p in DEFAULT_ENTRIES) if e
            ]
        profiles = [{"name": DEFAULT_PROFILE_NAME, "entries": entries}]

    if not any(p["name"] == DEFAULT_PROFILE_NAME for p in profiles):
        profiles.insert(0, {"name": DEFAULT_PROFILE_NAME, "entries": []})

    active = str(raw.get("active_profile", "")).strip()
    if not any(p["name"] == active for p in profiles):
        active = DEFAULT_PROFILE_NAME
    return profiles, active


def load_config(path: str = CONFIG_PATH) -> list[dict]:
    """The active profile's normalized entries (compatibility helper)."""
    profiles, active = load_profiles(path)
    profile = next((p for p in profiles if p["name"] == active), profiles[0])
    return profile["entries"]


def _settings_from_raw(config: dict) -> dict:
    """Normalize the ``settings`` mapping of a config dict to valid values.

    Unknown or malformed values fall back to the defaults; ``bar_height_pct``
    and ``panel_opacity_pct`` are clamped to the sliders' allowed ranges;
    ``start_with_windows`` is a boolean (autostart at Windows sign-in).
    The dock position is
    ``dock_side`` + ``dock_device`` (a monitor device name like
    ``\\\\.\\DISPLAY2``); the legacy ``dock_screen`` key ("primary"/"secondary")
    is migrated to a device name on load. An unresolvable device stays empty
    here — the dock re-anchors it to a valid position at startup.
    """
    raw = config.get("settings")
    if not isinstance(raw, dict):
        raw = {}
    try:
        pct = int(raw.get("bar_height_pct", DEFAULT_BAR_HEIGHT_PCT))
    except (TypeError, ValueError):
        pct = DEFAULT_BAR_HEIGHT_PCT
    pct = min(MAX_BAR_HEIGHT_PCT, max(MIN_BAR_HEIGHT_PCT, pct))

    try:
        opacity = int(raw.get("panel_opacity_pct", DEFAULT_PANEL_OPACITY_PCT))
    except (TypeError, ValueError):
        opacity = DEFAULT_PANEL_OPACITY_PCT
    opacity = min(MAX_PANEL_OPACITY_PCT, max(MIN_PANEL_OPACITY_PCT, opacity))

    side = str(raw.get("dock_side", DEFAULT_DOCK_SIDE)).strip().lower()
    if side not in DOCK_SIDES:
        side = DEFAULT_DOCK_SIDE

    device = str(raw.get("dock_device", "")).strip()
    if not device:
        # Legacy config: resolve the old primary/secondary choice to a device.
        screen = str(raw.get("dock_screen", LEGACY_DEFAULT_SCREEN)).strip().lower()
        if screen not in LEGACY_DOCK_SCREENS:
            screen = LEGACY_DEFAULT_SCREEN
        if screen == "primary":
            monitor = win32.get_primary_monitor()
        else:
            monitor = win32.get_secondary_monitor() or win32.get_primary_monitor()
        device = monitor["device"] if monitor is not None else ""

    raw_start = raw.get("start_with_windows", False)
    if isinstance(raw_start, str):
        start_with_windows = raw_start.strip().lower() in ("1", "true", "yes", "on")
    else:
        start_with_windows = bool(raw_start)

    return {
        "bar_height_pct": pct,
        "panel_opacity_pct": opacity,
        "dock_side": side,
        "dock_device": device,
        "start_with_windows": start_with_windows,
    }


def load_settings(path: str = CONFIG_PATH) -> dict:
    """Load user settings from ``config.json``, normalized to valid values."""
    return _settings_from_raw(_read_config_data(path))


def find_monitor(device: str) -> dict | None:
    """The connected monitor with this device name, or None if not connected."""
    for monitor in win32.get_monitors():
        if monitor["device"] == device:
            return monitor
    return None


def dock_position_allowed(side: str, device: str) -> bool:
    """Whether a dock position (edge + monitor device) is allowed.

    Only **outer-edge** positions are allowed: the dock's flush edge must
    sit on the virtual desktop's outer boundary (``left`` for a left dock,
    ``right`` for a right dock). There the cursor is clamped at the edge,
    so the auto-hide hotzone is overshoot-proof — "slide to the edge"
    always triggers. At an inner seam the cursor can cross onto the neighbor
    screen, so any finite trigger zone costs pixel precision; those
    positions are disallowed. The check is geometry-based (virtual-desktop
    boundary), not label-based, so it stays correct for any number of
    monitors and any arrangement. A device that is no longer connected is
    not allowed (the dock re-anchors to a valid position). Fails open
    (allowed) when monitors or virtual-screen metrics can't be resolved,
    so a transient detection failure never locks the dock out.
    """
    monitors = win32.get_monitors()
    if not monitors:
        return True
    vs = win32.get_virtual_screen()
    if vs is None:
        return True
    monitor = find_monitor(device)
    if monitor is None:
        return False  # saved screen is no longer connected — re-anchor needed
    vx, _vy, vw, _vh = vs
    if side == "left":
        return monitor["left"] <= vx
    return monitor["right"] >= vx + vw


def default_dock_position() -> tuple[str, str]:
    """A valid outer-edge dock position ``(side, device)``.

    Delegates to :func:`win32_utils.default_dock_position` so the dock and
    ``reset_position.py`` (kill.bat failsafe) share one implementation:
    right edge of a monitor on the desktop's right boundary (primary
    preferred), then left edge of a monitor on the left boundary; falls
    back to the default side when nothing resolves.
    """
    return win32.default_dock_position(DEFAULT_DOCK_SIDE)


def _relation_label(monitor: dict, primary: dict | None) -> str:
    """How a non-primary monitor sits relative to the primary (geometry-based)."""
    if primary is None:
        return "Screen"
    px = (primary["left"] + primary["right"]) / 2.0
    py = (primary["top"] + primary["bottom"]) / 2.0
    mx = (monitor["left"] + monitor["right"]) / 2.0
    my = (monitor["top"] + monitor["bottom"]) / 2.0
    dx, dy = mx - px, my - py
    if abs(dx) >= abs(dy):
        return "Left of primary" if dx < 0 else "Right of primary"
    return "Above primary" if dy < 0 else "Below primary"


def monitor_label(monitor: dict, primary: dict | None, monitors: list[dict]) -> str:
    """Human-readable label for a monitor, derived from geometry.

    The primary is "Primary"; other monitors are described relative to it
    ("Left of primary", "Right of primary", "Above primary", "Below
    primary"). When several monitors share a description, the Windows
    display number is appended ("Left of primary (2)") to disambiguate —
    the same numbers Windows shows in its display settings.
    """
    if primary is not None and monitor["device"] == primary["device"]:
        return "Primary"
    base = _relation_label(monitor, primary)
    duplicates = [
        m for m in monitors
        if primary is None or m["device"] != primary["device"]
    ]
    if sum(1 for m in duplicates if _relation_label(m, primary) == base) > 1:
        tail = monitor["device"].rsplit("DISPLAY", 1)[-1]
        if tail.isdigit():
            return f"{base} ({tail})"
    return base


def dock_options() -> list[tuple[str, str, str, bool]]:
    """Dock positions offered in Settings: ``(side, device, label, allowed)``.

    One entry per connected monitor × edge, monitors listed left-to-right,
    top-to-bottom. Seam positions (flush edge facing another screen) are
    included with ``allowed=False`` — the dialog grays them out with an
    explanation instead of hiding them, so the restriction is visible.
    """
    monitors = win32.get_monitors()
    if not monitors:
        return []
    primary = win32.get_primary_monitor()
    vs = win32.get_virtual_screen()
    ordered = sorted(monitors, key=lambda m: (m["left"], m["top"]))
    options = []
    for monitor in ordered:
        label = monitor_label(monitor, primary, monitors)
        for side in DOCK_SIDES:
            if vs is None:
                allowed = True
            elif side == "left":
                allowed = monitor["left"] <= vs[0]
            else:
                allowed = monitor["right"] >= vs[0] + vs[2]
            options.append(
                (side, monitor["device"], f"{side.capitalize()} edge — {label}", allowed)
            )
    return options


def _clean_programs(entries: list[dict]) -> list[dict]:
    """Dock entries as config program items (user-editable keys only).

    The derived ``resolved`` path is dropped so the file stays clean and
    re-loadable.
    """
    out = []
    for e in entries:
        item = {"name": e["name"], "exe": e["exe"]}
        if e.get("icon"):
            item["icon"] = e["icon"]
        if e.get("title"):
            item["title"] = e["title"]
        if e.get("match"):
            item["match"] = e["match"]
        out.append(item)
    return out


def save_config(
    profiles: list[dict],
    active_profile: str = DEFAULT_PROFILE_NAME,
    settings: dict | None = None,
    path: str = CONFIG_PATH,
) -> None:
    """Persist the profiles and (optionally) settings to ``config.json``.

    Writes ``profiles`` (each with its own program list), ``active_profile``,
    and — for compatibility with older versions — ``programs`` mirroring the
    active profile. Only the user-editable program keys are written (the
    derived ``resolved`` path is dropped) so the file stays clean and
    re-loadable. Keys not managed here (including ``settings`` when not
    passed) are preserved from the existing file. Saving is best-effort: a
    failure here never crashes the dock, it just isn't persisted. The write
    is atomic — a per-process temp file is rendered first and then swapped
    into place with ``os.replace`` — and an existing file that can't be read
    as a JSON object is never overwritten.
    """
    data = _read_config_data(path)
    if not data and _config_file_unusable(path):
        # The file exists but can't be read (and couldn't be quarantined on
        # read) — never overwrite it; its data must survive.
        return

    data["profiles"] = [
        {"name": p["name"], "programs": _clean_programs(p["entries"])} for p in profiles
    ]
    data["active_profile"] = active_profile
    active = next((p for p in profiles if p["name"] == active_profile), None)
    data["programs"] = _clean_programs(active["entries"]) if active else []
    if settings is not None:
        data["settings"] = settings
    # Atomic write: render to a per-process temp file first, then swap it
    # into place. A crash mid-write can never leave a half-written file.
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _build_backup(
    profiles: list[dict],
    active_profile: str,
    settings: dict,
) -> dict:
    """All app data as a backup dict: profiles, active profile and settings.

    The shape mirrors the parts of ``config.json`` this app manages, so
    ``_parse_backup`` reads it back unchanged. ``app_panel_backup`` /
    ``version`` / ``exported_at`` are informational metadata for humans.
    """
    return {
        "app_panel_backup": True,
        "version": __version__,
        "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "profiles": [
            {"name": p["name"], "programs": _clean_programs(p["entries"])}
            for p in profiles
        ],
        "active_profile": active_profile,
        "settings": dict(settings),
    }


def _parse_backup(raw: dict) -> tuple[list[dict], str, dict | None] | None:
    """Validate parsed backup JSON; None when it isn't an App Panel backup.

    Expects the shape ``_build_backup`` writes. Profiles and entries are
    normalized exactly like a ``config.json`` load, the default ``General``
    profile is ensured, and an unknown active profile falls back to it.
    ``settings`` is None when the file carries none — the caller keeps its
    current settings. Any JSON without usable profile data is rejected, so
    an arbitrary file can never silently replace the panel with defaults.
    """
    data = raw.get("profiles")
    if not isinstance(data, list):
        return None
    profiles: list[dict] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        if not name:
            continue
        entries: list[dict] = []
        programs = item.get("programs")
        if isinstance(programs, list):
            for prog in programs:
                entry = _normalize_entry(prog)
                if entry is not None:
                    entries.append(entry)
        profiles.append({"name": name, "entries": entries})
    if not profiles:
        return None
    if not any(p["name"] == DEFAULT_PROFILE_NAME for p in profiles):
        profiles.insert(0, {"name": DEFAULT_PROFILE_NAME, "entries": []})
    active = str(raw.get("active_profile", "")).strip()
    if not any(p["name"] == active for p in profiles):
        active = DEFAULT_PROFILE_NAME
    settings = (
        _settings_from_raw(raw) if isinstance(raw.get("settings"), dict) else None
    )
    return profiles, active, settings


def _autostart_command() -> str:
    """Command line stored in the Windows startup (Run) entry.

    Prefers the venv's ``pythonw.exe`` so sign-in launches are silent (no
    console flash); falls back to ``launch.bat`` when the venv is missing,
    which bootstraps it on first run.
    """
    script_dir = os.path.dirname(os.path.abspath(__file__))
    pythonw = os.path.join(script_dir, "venv", "Scripts", "pythonw.exe")
    if os.path.exists(pythonw):
        return f'"{pythonw}" "{os.path.join(script_dir, "main.py")}"'
    return f'"{os.path.join(script_dir, "launch.bat")}"'


def _get_slide(self) -> float:
    return self._slide


def _set_slide(self, value: float) -> None:
    self._slide = value
    self._position_window(value)


class _Panel(QWidget):
    """Dark translucent panel with rounded corners opposite the docked edge.

    The flush edge sits against the monitor edge, so only the two corners
    on the inward side are rounded. QSS can't do per-corner radii, so the
    panel paints its own background and border. ``side`` selects the flush
    edge: ``"right"`` (dock hugs the monitor's right edge, left corners
    rounded) or ``"left"`` (hugs the left edge, right corners rounded).
    ``opacity_pct`` sets the background fill's opacity (Settings slider).
    """

    def __init__(self, parent=None, side: str = "right"):
        super().__init__(parent)
        self.side = side
        self.opacity_pct = DEFAULT_PANEL_OPACITY_PCT

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        r = CORNER_RADIUS
        rect = self.rect()
        # QRect.right()/bottom() are inclusive (width - 1). The path must run
        # to the exclusive edges, or the fill stops one column/row short and
        # the flush monitor edge shows a 1 px gap.
        right = rect.right() + 1
        bottom = rect.bottom() + 1
        path = QPainterPath()
        if self.side == "left":
            # Flush against the monitor's left edge: round the right corners.
            path.moveTo(rect.left(), rect.top())
            path.lineTo(right - r, rect.top())
            path.quadTo(right, rect.top(), right, rect.top() + r)
            path.lineTo(right, bottom - r)
            path.quadTo(right, bottom, right - r, bottom)
            path.lineTo(rect.left(), bottom)
            path.lineTo(rect.left(), rect.top())
        else:
            # Flush against the monitor's right edge: round the left corners.
            path.moveTo(rect.left() + r, rect.top())
            path.lineTo(right, rect.top())
            path.lineTo(right, bottom)
            path.lineTo(rect.left() + r, bottom)
            path.quadTo(rect.left(), bottom, rect.left(), bottom - r)
            path.lineTo(rect.left(), rect.top() + r)
            path.quadTo(rect.left(), rect.top(), rect.left() + r, rect.top())
        path.closeSubpath()

        # Panel background opacity (Settings slider); icons, pill and
        # border keep their own colors, so the dock stays readable.
        alpha = round(self.opacity_pct * 255 / 100)
        painter.fillPath(path, QColor(28, 28, 30, alpha))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 36), 1))
        painter.drawPath(path)


class _HoverTip(QLabel):
    """Topmost hover tooltip drawn beside a dock icon.

    Qt's built-in tooltip is an ordinary popup positioned below the icon --
    inside this always-on-top dock's own rectangle -- so it renders behind
    the topmost panel and is never visible. We draw our own topmost label
    and place it clear of the dock's left edge instead.
    """

    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAlignment(Qt.AlignCenter)
        self.setStyleSheet(
            "background-color: rgba(30, 30, 32, 245); color: #f2f2f2; "
            "border: 1px solid rgba(255, 255, 255, 50); border-radius: 6px;"
        )
        self.hide()

    def _fit(self, text: str) -> None:
        """Set ``text`` and resize the label for it (word-wrapped).

        Multi-line tips (e.g. the missing-title warning) wrap at
        ``TIP_MAX_WIDTH_PX``; single-line tips keep their natural width.
        """
        self.setText(text)
        self.setWordWrap(True)
        br = self.fontMetrics().boundingRect(
            QRect(0, 0, TIP_MAX_WIDTH_PX, 0), Qt.TextWordWrap, text
        )
        self.setFixedSize(max(br.width() + 20, 48), max(br.height() + 12, 26))

    def show_at(self, text: str, right_x: int, center_y: int) -> None:
        """Show ``text`` with its right edge at ``right_x`` and vertical
        centre at ``center_y`` (global logical coordinates)."""
        self._fit(text)
        self.move(right_x - self.width(), center_y - self.height() // 2)
        self.show()
        self.raise_()

    def show_at_left(self, text: str, left_x: int, center_y: int) -> None:
        """Show ``text`` with its left edge at ``left_x`` and vertical
        centre at ``center_y`` (global logical coordinates)."""
        self._fit(text)
        self.move(left_x, center_y - self.height() // 2)
        self.show()
        self.raise_()


class _AppButton(QToolButton):
    """Dock icon button.

    Left-click launches-or-switches; press-and-drag vertically reorders the
    icons (the dock reorders live under the cursor). Right-click opens a
    per-app context menu.
    """

    DRAG_THRESHOLD_PX = 6  # movement before a press becomes a reorder drag

    def __init__(self, entry: dict, parent=None):
        super().__init__(parent)
        self._entry = entry
        self._press_pos: QPoint | None = None
        self._dragging = False

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._press_pos = event.globalPos()
            self._dragging = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        dock = self.window()
        if not self._dragging and self._press_pos is not None:
            delta = event.globalPos() - self._press_pos
            if delta.manhattanLength() >= self.DRAG_THRESHOLD_PX and hasattr(
                dock, "_begin_drag"
            ):
                self._dragging = True
                dock._begin_drag(self, event.globalPos())
        if self._dragging:
            dock._update_drag(event.globalPos())
            return  # don't let the button treat this as a hover move
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging:
            # super() resets the button's pressed state and emits clicked;
            # the dock ignores that click while the drag is still active,
            # then the reorder is finalized.
            super().mouseReleaseEvent(event)
            self._dragging = False
            self._press_pos = None
            dock = self.window()
            if hasattr(dock, "_end_drag"):
                dock._end_drag()
            return
        self._press_pos = None
        super().mouseReleaseEvent(event)

    def enterEvent(self, event) -> None:
        dock = self.window()
        if hasattr(dock, "_schedule_tip"):
            dock._schedule_tip(self._entry, self)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        dock = self.window()
        if hasattr(dock, "_cancel_tip"):
            dock._cancel_tip()
        super().leaveEvent(event)

    def contextMenuEvent(self, event) -> None:
        dock = self.window()
        if not hasattr(dock, "_set_title"):
            return
        menu = QMenu(self)
        menu.addAction("Set Title").triggered.connect(
            lambda: dock._set_title(self._entry)
        )
        menu.addMenu(dock._build_copy_menu(self._entry))
        menu.addSeparator()
        menu.addAction("Remove from panel").triggered.connect(
            lambda: dock._remove_entry(self._entry)
        )
        dock._exec_menu(menu, event.globalPos())


class _ProfilesMenu(QMenu):
    """Profiles submenu: left-click switches profile, right-click manages.

    On Windows, context-menu items activate with *any* mouse button, so a
    plain right-click on a profile would trigger its action (switch to it)
    instead of opening the management menu. Right-button presses and
    releases over profile items are therefore intercepted here and
    forwarded to the dock, which shows Rename / Duplicate / Delete. The
    management menu is opened from the event loop (``QTimer.singleShot``),
    not from inside the menu's own event handler — dismissing the context
    chain and popping a new menu there would be re-entrant.
    """

    def __init__(self, dock: "AppPanelDock", parent=None):
        super().__init__(parent)
        self._dock = dock

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.RightButton:
            action = self.actionAt(event.pos())
            name = action.data() if action is not None else None
            if isinstance(name, str):
                event.accept()  # keep the menu from handling the right press
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.RightButton:
            action = self.actionAt(event.pos())
            name = action.data() if action is not None else None
            if isinstance(name, str):
                event.accept()
                pos = event.globalPos()  # events are recycled: capture eagerly
                QTimer.singleShot(
                    0,
                    lambda: self._dock._manage_profile(name, pos),
                )
                return
        super().mouseReleaseEvent(event)


class _SettingsDialog(QDialog):
    """Settings modal: bar-height slider, panel-opacity slider, docking
    position, Start with Windows checkbox, backup.

    All controls apply live through the dock (``set_bar_height`` /
    ``set_panel_opacity`` / ``set_dock_position``): the dock recomputes
    and repositions itself immediately, even though the hover-poll timer
    is frozen while the dialog is open. Values are written to
    ``config.json`` only after the dialog closes, and only when something
    actually changed.

    The **Export json** / **Import json** buttons only record the request and
    close the dialog (``_export_requested`` / ``_import_requested``); the dock
    runs the file pickers afterwards, outside the modal loop — the same
    pattern as **Add app**.
    """

    def __init__(self, dock: "AppPanelDock", settings: dict, parent=None):
        super().__init__(parent)
        self._dock = dock
        self._export_requested = False
        self._import_requested = False
        self.setWindowTitle("Settings")
        self.setMinimumWidth(360)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        # -- bar height ------------------------------------------------------
        title = QLabel("Bar height")
        title.setStyleSheet("font-weight: bold;")
        layout.addWidget(title)

        row = QHBoxLayout()
        row.setSpacing(8)

        self._slider = QSlider(Qt.Horizontal)
        self._slider.setRange(MIN_BAR_HEIGHT_PCT, MAX_BAR_HEIGHT_PCT)
        self._slider.setValue(settings["bar_height_pct"])
        self._slider.setToolTip(
            "Dock height as a percentage of the monitor's height"
        )
        row.addWidget(self._slider, 1)

        self._value_label = QLabel()
        self._value_label.setMinimumWidth(42)
        row.addWidget(self._value_label)

        reset = QToolButton()
        reset.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_BrowserReload)
        )
        reset.setToolTip(f"Reset bar height to default ({DEFAULT_BAR_HEIGHT_PCT}%)")
        reset.setAutoRaise(True)
        reset.setCursor(Qt.PointingHandCursor)
        reset.clicked.connect(
            lambda: self._slider.setValue(DEFAULT_BAR_HEIGHT_PCT)
        )
        row.addWidget(reset)

        layout.addLayout(row)
        self._update_label(settings["bar_height_pct"])
        self._slider.valueChanged.connect(self._on_slider_changed)

        # -- panel opacity ----------------------------------------------------
        opacity_title = QLabel("Panel opacity")
        opacity_title.setStyleSheet("font-weight: bold;")
        layout.addWidget(opacity_title)

        opacity_row = QHBoxLayout()
        opacity_row.setSpacing(8)

        self._opacity_slider = QSlider(Qt.Horizontal)
        self._opacity_slider.setRange(MIN_PANEL_OPACITY_PCT, MAX_PANEL_OPACITY_PCT)
        self._opacity_slider.setValue(settings["panel_opacity_pct"])
        self._opacity_slider.setToolTip(
            "Opacity of the dock's dark background panel"
        )
        opacity_row.addWidget(self._opacity_slider, 1)

        self._opacity_label = QLabel()
        self._opacity_label.setMinimumWidth(42)
        opacity_row.addWidget(self._opacity_label)

        opacity_reset = QToolButton()
        opacity_reset.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_BrowserReload)
        )
        opacity_reset.setToolTip(
            f"Reset panel opacity to default ({DEFAULT_PANEL_OPACITY_PCT}%)"
        )
        opacity_reset.setAutoRaise(True)
        opacity_reset.setCursor(Qt.PointingHandCursor)
        opacity_reset.clicked.connect(
            lambda: self._opacity_slider.setValue(DEFAULT_PANEL_OPACITY_PCT)
        )
        opacity_row.addWidget(opacity_reset)

        layout.addLayout(opacity_row)
        self._update_opacity_label(settings["panel_opacity_pct"])
        self._opacity_slider.valueChanged.connect(self._on_opacity_changed)

        # -- docking position --------------------------------------------------
        pos_title = QLabel("Docking position")
        pos_title.setStyleSheet("font-weight: bold;")
        layout.addWidget(pos_title)

        # One radio per (edge, monitor) combination across every connected
        # screen. Only outer-edge positions are selectable: a position whose
        # flush edge faces another screen (an inner seam) can't be triggered
        # without pixel-precise aiming, so it is grayed out with an
        # explanation. Works for any number of monitors and arrangement.
        self._dock_buttons: dict[tuple[str, str], QRadioButton] = {}
        self._dock_group = QButtonGroup(self)
        current = (settings["dock_side"], settings["dock_device"])
        for side, device, label, allowed in dock_options():
            btn = QRadioButton(label)
            self._dock_group.addButton(btn)
            btn.setEnabled(allowed)
            if not allowed:
                btn.setToolTip(
                    "Not available — this edge faces another screen, so the "
                    "auto-hide trigger can't be reached without pixel-precise "
                    "aiming."
                )
            if (side, device) == current:
                btn.setChecked(True)
            self._dock_buttons[(side, device)] = btn
            layout.addWidget(btn)

        if not all(btn.isEnabled() for btn in self._dock_buttons.values()):
            note = QLabel(
                "Grayed-out positions aren't available: the dock's edge would "
                "face another screen, where the auto-hide hotzone can't be "
                "reached without pixel-precise aiming."
            )
            note.setWordWrap(True)
            note.setStyleSheet("color: #9a9a9a;")
            layout.addWidget(note)

        # Connect only after the initial state is set, so building the dialog
        # never fires a (partial) change.
        for btn in self._dock_buttons.values():
            btn.toggled.connect(self._on_dock_choice)

        # -- startup --------------------------------------------------------------
        self._start_box = QCheckBox("Start with Windows")
        self._start_box.setToolTip(
            "Launch App Panel automatically when you sign in to Windows"
        )
        self._start_box.setChecked(settings["start_with_windows"])
        layout.addWidget(self._start_box)
        # Set the state before connecting, so building never fires a change.
        self._start_box.toggled.connect(self._on_start_with_windows)

        # -- backup -------------------------------------------------------------
        backup_title = QLabel("Backup")
        backup_title.setStyleSheet("font-weight: bold;")
        layout.addWidget(backup_title)

        backup_note = QLabel(
            "Save everything — all profiles, their apps and these settings — "
            "to a JSON file, or restore it from one."
        )
        backup_note.setWordWrap(True)
        backup_note.setStyleSheet("color: #9a9a9a;")
        layout.addWidget(backup_note)

        backup_row = QHBoxLayout()
        backup_row.setSpacing(8)
        export_btn = QPushButton("Export json")
        export_btn.setToolTip(
            "Write all profiles and settings to a JSON backup file"
        )
        export_btn.clicked.connect(self._on_export_clicked)
        backup_row.addWidget(export_btn)
        import_btn = QPushButton("Import json")
        import_btn.setToolTip(
            "Replace profiles and settings from a JSON backup file"
        )
        import_btn.clicked.connect(self._on_import_clicked)
        backup_row.addWidget(import_btn)
        backup_row.addStretch(1)
        layout.addLayout(backup_row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_slider_changed(self, value: int) -> None:
        self._update_label(value)
        self._dock.set_bar_height(value)

    def _on_opacity_changed(self, value: int) -> None:
        self._update_opacity_label(value)
        self._dock.set_panel_opacity(value)

    def _on_dock_choice(self, _checked: bool) -> None:
        for (side, device), btn in self._dock_buttons.items():
            if btn.isChecked():
                self._dock.set_dock_position(side, device)
                break

    def _on_start_with_windows(self, checked: bool) -> None:
        """Apply the autostart checkbox live; revert and warn on failure."""
        if self._dock.set_start_with_windows(checked):
            return
        # The registry change failed: restore the previous state and explain.
        self._start_box.blockSignals(True)
        self._start_box.setChecked(not checked)
        self._start_box.blockSignals(False)
        self._dock._warn(
            "Start with Windows",
            "The Windows startup entry couldn't be changed — the registry "
            "write failed.",
        )

    def _update_label(self, value: int) -> None:
        self._value_label.setText(f"{value}%")

    def _update_opacity_label(self, value: int) -> None:
        self._opacity_label.setText(f"{value}%")

    def _on_export_clicked(self) -> None:
        """Record the request and close; the dock exports after ``exec`` returns."""
        self._export_requested = True
        self.accept()

    def _on_import_clicked(self) -> None:
        """Record the request and close; the dock imports after ``exec`` returns."""
        self._import_requested = True
        self.accept()


#: The Help dialog's guide. Rendered by a read-only QTextBrowser so the
#: text can be highlighted and copied; kept to a small HTML subset
#: (<p>, <br>, <b>, plain ASCII) for consistency.
_HELP_HTML = """
<p><b>How the dock works</b><br>
Click an icon to launch an app; click it again to switch to its window when
it's already open. The small accent pill next to an icon lights up while the
app is running.</p>

<p><b>.exe apps — nothing to set up</b><br>
They are recognized by their process name, so launching, switching and the
running indicator work out of the box.</p>

<p><b>.bat / .cmd apps — no title needed</b><br>
A batch file runs as cmd.exe, which the dock can't tell apart from other
programs by name. So it remembers the instance <b>it</b> launched instead:
while that process (or a child it started) is alive, the icon shows as running
and click-again switches to its window. Batch apps work with no setup, like
the Windows taskbar.</p>

<p><b>When a title still helps</b><br>
Set one (right-click the icon, <b>Set Title</b>) when you launch the app
outside the panel, or when its window is a console hosted by Windows
Terminal — those aren't in the launched process tree. A stable name works
too, and it's worth setting up for browser-based apps like ComfyUI, whose
window is the server's console. Without it, the console's title is just the
command that launched it, which changes with every way you start it. So:
put <b>title ComfyUI</b> as the first line of the .bat to pin the window's
title, then set the same name via <b>Set Title</b> on the icon. The panel
matches that exact word, and click-again switches to the window — and
lights the pill — however the app was launched.</p>
"""


def _help_text_height(text_width: int) -> int:
    """Height needed to render all of ``_HELP_HTML`` at ``text_width``.

    A ``QTextBrowser``'s size hint ignores its document, so without this the
    guide would be clipped and need a scrollbar. Laying out a throwaway
    ``QTextDocument`` at the dialog's text width gives the height that shows
    everything (plus a small margin for rounding/font differences).
    """
    doc = QTextDocument()
    doc.setHtml(_HELP_HTML)
    doc.setTextWidth(text_width)
    return int(doc.size().height()) + 8


class _HelpDialog(QDialog):
    """Read-only guide shown from the context menu's Help item.

    Explains launch-or-switch, how batch launchers are tracked by PID, and
    when a window title still helps. The text can be highlighted and copied.
    Closes with the Close button or Escape; the dock shows it centered on its
    monitor, above the topmost dock (see ``AppPanelDock._open_help``).
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Help")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        side_margin = 16
        layout.setContentsMargins(side_margin, 14, side_margin, 14)
        layout.setSpacing(10)

        # QTextBrowser is read-only but lets the reader highlight and copy
        # the text (QLabel's rich text is not selectable). Selection is enabled
        # for both mouse and keyboard; frameless and transparent so it blends
        # with the dialog. documentMargin is zeroed so the viewport width equals
        # the content width, and the height is matched to the whole document so
        # the guide shows in full without a scrollbar.
        text = QTextBrowser()
        text.setHtml(_HELP_HTML)
        text.setReadOnly(True)
        text.setTextInteractionFlags(
            Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard
        )
        text.setFrameStyle(QFrame.NoFrame)
        text.document().setDocumentMargin(0)
        text.setStyleSheet("background: transparent; border: none;")
        text.setMinimumHeight(
            _help_text_height(self.minimumWidth() - 2 * side_margin)
        )
        layout.addWidget(text)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class AppPanelDock(QWidget):
    """The auto-hiding dock window itself."""

    # Animated slide position: 0.0 = fully hidden (off-screen right),
    # 1.0 = fully open (flush against the monitor edge).
    slide = Property(float, _get_slide, _set_slide)

    def __init__(self, profiles: list[dict], active_name: str = DEFAULT_PROFILE_NAME):
        super().__init__()
        # Profiles: each is {"name": str, "entries": [dock entry, ...]} — an
        # independent app list. ``_entries`` always *is* the active profile's
        # entry list (not a copy), so add/remove/reorder mutate it in place
        # and the change belongs to that profile.
        self._profiles = profiles or [{"name": DEFAULT_PROFILE_NAME, "entries": []}]
        active = self._profile_by_name(active_name) or self._profiles[0]
        self._active_name = active["name"]
        self._entries = active["entries"]
        self._settings = load_settings()
        # Restrict to an allowed outer-edge dock position: a saved seam
        # position or a screen that is no longer connected is normalized,
        # so the dock never boots into a forbidden spot.
        if not dock_position_allowed(
            self._settings["dock_side"], self._settings["dock_device"]
        ):
            self._settings["dock_side"], self._settings["dock_device"] = (
                default_dock_position()
            )
            self._persist()
        self._slide = 0.0
        self._state = "hidden"  # hidden | opening | visible | closing
        self._dwell_start: float | None = None
        self._retract_at: float | None = None
        self._open_menu: QMenu | None = None  # root context menu, while open
        self._menu_depth = 0  # nested menus/dialogs keep polling frozen
        self._dpr = 1.0
        self._device: str | None = None
        self._hwnd: int | None = None
        self._phys_w = 0
        self._phys_h = 0
        self._panel_left = self._panel_right = 0
        self._panel_top = self._panel_bottom = 0
        self._items: list[tuple[QWidget, QLabel, dict]] = []
        # Runtime launch tracking: path key -> PID of the instance the dock
        # started. Lets .bat/.cmd entries (which run as the shared cmd.exe) be
        # switched to and shown as running without a window title, by matching
        # windows owned by the launched process tree. Not persisted — it only
        # describes instances this session launched.
        self._launched: dict[str, int] = {}
        self._drag_entry: dict | None = None
        self._drag_button: _AppButton | None = None
        self._drag_start_ids: list[int] = []
        self._tip = _HoverTip()
        self._tip_text = ""
        self._tip_button: QWidget | None = None
        self._tip_timer = QTimer(self)
        self._tip_timer.setSingleShot(True)
        self._tip_timer.setInterval(TOOLTIP_DELAY_MS)
        self._tip_timer.timeout.connect(self._show_tip)

        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle("App Panel")
        self.setStyleSheet(QSS)

        self._build_ui()
        self.create()  # realise the native handle before first use
        self._hwnd = int(self.winId())

        self._animation = QPropertyAnimation(self, b"slide", self)
        self._animation.setDuration(ANIMATION_MS)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.setEasingCurve(QEasingCurve.OutCubic)
        self._animation.finished.connect(self._on_animation_finished)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(POLL_INTERVAL_MS)
        self._poll_timer.timeout.connect(self._poll)
        self._poll_timer.start()

        self._active_timer = QTimer(self)
        self._active_timer.setInterval(ACTIVE_POLL_MS)
        self._active_timer.timeout.connect(self._refresh_active_state)
        self._active_timer.start()
        self._refresh_active_state()

    # -- UI -----------------------------------------------------------------
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self._panel = _Panel(self, self._settings["dock_side"])
        self._panel.opacity_pct = self._settings["panel_opacity_pct"]
        outer.addWidget(self._panel)

        self._layout = QVBoxLayout(self._panel)
        self._layout.setContentsMargins(8, 10, 8, 10)
        self._layout.setSpacing(6)
        # Leading + trailing stretch; rows are inserted between them
        # (``_rebuild_rows`` inserts above the last stretch, so the
        # trailing one must exist before the first rebuild).
        self._layout.addStretch(1)
        self._layout.addStretch(1)
        self._rebuild_rows()

    def _rebuild_rows(self) -> None:
        """Recreate the icon rows for the active profile's entries.

        Used at startup and whenever the profile is switched or deleted:
        every row widget is dropped and rebuilt from ``self._entries``. Rows
        are inserted above the trailing stretch, and the active state is
        refreshed for the new profile.
        """
        for row, _pill, _entry in self._items:
            self._layout.removeWidget(row)
            row.deleteLater()
        self._items = []
        for entry in self._entries:
            row, pill, _button = self._make_row(entry)
            self._layout.insertWidget(self._layout.count() - 1, row)
            self._items.append((row, pill, entry))
        self._refresh_active_state()

    def _make_row(self, entry: dict) -> tuple[QWidget, QLabel, QToolButton]:
        """Build one icon row (active-state pill + icon button) for ``entry``."""
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(4)

        # Active-state pill. Fixed size keeps the icon position locked
        # whether or not the app is currently running.
        pill = QLabel(row)
        pill.setFixedSize(3, 14)
        pill.setStyleSheet(PILL_IDLE)

        button = _AppButton(entry, row)
        button.setIcon(self._icon_for(entry))
        button.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        button.setToolButtonStyle(Qt.ToolButtonIconOnly)
        button.setAutoRaise(True)
        button.setCursor(Qt.PointingHandCursor)
        # The hover tooltip is drawn by the dock (_HoverTip) so it can be
        # topmost and positioned clear of the dock; see _schedule_tip.
        button.clicked.connect(
            lambda _checked=False, e=entry: self._on_icon_clicked(e)
        )

        row_layout.addStretch(1)
        row_layout.addWidget(pill)
        row_layout.addWidget(button)
        row_layout.addStretch(1)
        return row, pill, button

    def _append_row(self, entry: dict) -> None:
        """Add an icon row at the end of the list (above the trailing stretch)."""
        row, pill, _button = self._make_row(entry)
        self._layout.insertWidget(self._layout.count() - 1, row)
        self._items.append((row, pill, entry))

    # -- hover tooltip --------------------------------------------------------
    def _schedule_tip(self, entry: dict, button: _AppButton) -> None:
        """Start the hover delay for ``entry``'s icon tooltip."""
        self._cancel_tip()
        self._tip_text = entry.get("title") or entry["name"]
        self._tip_button = button
        self._tip_timer.start()

    def _show_tip(self) -> None:
        """Place the tooltip just beside the dock, centred on its icon.

        The tooltip always sits on the inward side of the dock (opposite
        the flush edge), so it never leaves the dock's monitor.
        """
        button = self._tip_button
        if button is None or not self.isVisible():
            return
        center_y = button.mapToGlobal(QPoint(0, 0)).y() + button.height() // 2
        if self._settings["dock_side"] == "left":
            dock_right = self.mapToGlobal(QPoint(self.width(), 0)).x()
            self._tip.show_at_left(self._tip_text, dock_right + 8, center_y)
        else:
            dock_left = self.mapToGlobal(QPoint(0, 0)).x()
            self._tip.show_at(self._tip_text, dock_left - 8, center_y)

    def _cancel_tip(self) -> None:
        self._tip_timer.stop()
        self._tip_button = None
        self._tip.hide()

    # -- drag to reorder ------------------------------------------------------
    def _begin_drag(self, button: _AppButton, global_pos: QPoint) -> None:
        """Start a reorder drag for the pressed icon button."""
        self._cancel_tip()
        self._drag_entry = button._entry
        self._drag_button = button
        self._drag_start_ids = [id(e) for e in self._entries]
        button.setCursor(Qt.SizeAllCursor)
        self._update_drag(global_pos)

    def _update_drag(self, global_pos: QPoint) -> None:
        """Move the dragged icon to whichever row sits under the cursor.

        Rows are moved live as the cursor crosses them, so the drag feels
        direct; crossing back over a row moves the icon again.
        """
        if self._drag_entry is None:
            return
        target = None
        for row, _pill, entry in self._items:
            if entry is self._drag_entry:
                continue
            top = row.mapToGlobal(QPoint(0, 0)).y()
            if top <= global_pos.y() < top + row.height():
                target = entry
                break
        if target is not None:
            self._move_item(self._drag_entry, self._index_of(target))

    def _end_drag(self) -> None:
        """Finalize a reorder drag and persist the new order if it changed."""
        if self._drag_entry is None:
            return
        if self._drag_button is not None:
            self._drag_button.setCursor(Qt.PointingHandCursor)
        changed = [id(e) for e in self._entries] != self._drag_start_ids
        self._drag_entry = None
        self._drag_button = None
        self._drag_start_ids = []
        if changed:
            self._persist()

    def _index_of(self, entry: dict) -> int:
        for i, (_row, _pill, e) in enumerate(self._items):
            if e is entry:
                return i
        return -1

    def _move_item(self, entry: dict, target_index: int) -> None:
        """Move ``entry`` to ``target_index`` in the layout and entry lists.

        The row widget (and its active-state pill) travels with the entry, so
        the pill always stays glued to the same app. The layout is
        ``[stretch, row0..rowN, stretch]``; item ``i`` lives at layout index
        ``i + 1``.
        """
        idx = self._index_of(entry)
        if idx < 0 or idx == target_index:
            return
        row, pill, _e = self._items.pop(idx)
        self._entries.pop(idx)
        self._layout.removeWidget(row)
        self._items.insert(target_index, (row, pill, entry))
        self._entries.insert(target_index, entry)
        self._layout.insertWidget(target_index + 1, row)

    @staticmethod
    def _icon_for(entry: dict) -> QIcon:
        custom = entry.get("icon", "")
        if custom and os.path.isfile(custom):
            return QIcon(custom)
        # Auto-detect icons sitting next to the executable/batch file:
        # 1. same base name (app.bat -> app.ico), the most specific match
        # 2. a generic favicon.ico in the same folder
        target = entry.get("resolved") or entry.get("exe", "")
        folder = os.path.dirname(target)
        if folder:
            stem = os.path.splitext(os.path.basename(target))[0]
            same_name = os.path.join(folder, stem + ".ico")
            if os.path.isfile(same_name):
                return QIcon(same_name)
            favicon = os.path.join(folder, "favicon.ico")
            if os.path.isfile(favicon):
                return QIcon(favicon)
        try:
            return QIcon(QFileIconProvider().icon(QFileInfo(entry["resolved"])))
        except Exception:
            return QIcon()

    # -- geometry -----------------------------------------------------------
    def _resolve_monitor(self, device: str | None = None) -> dict | None:
        """The monitor the dock attaches to, per the ``dock_device`` setting.

        None when that screen is no longer connected — ``_poll`` re-anchors
        the dock to a valid position in that case.
        """
        if device is None:
            device = self._settings["dock_device"]
        return find_monitor(device)

    def _reanchor(self) -> None:
        """Move the dock to a valid position when the current one is gone.

        Triggers when the docked screen disappeared (unplugged / display
        arrangement changed) or its flush edge became an inner seam. Does
        nothing when no better position exists, so a transient detection
        failure never strands the dock.
        """
        side, device = default_dock_position()
        if not device or not dock_position_allowed(side, device):
            return
        if (
            side == self._settings["dock_side"]
            and device == self._settings["dock_device"]
        ):
            return  # already valid
        self._settings["dock_side"] = side
        self._settings["dock_device"] = device
        self._panel.side = side
        self._panel.update()
        self._persist()
        self._apply_geometry()

    def _update_geometry(self, monitor: dict) -> None:
        """Recompute the dock rectangle from live monitor metrics."""
        if monitor["device"] != self._device:
            self._device = monitor["device"]
            self._dpr = win32.get_monitor_dpi(monitor["device"])

        height = monitor["bottom"] - monitor["top"]
        pct = self._settings["bar_height_pct"]
        phys_h = max(1, round(height * pct / 100))
        self._phys_w = round(PANEL_WIDTH_LOGICAL * self._dpr)
        self._phys_h = phys_h
        self._panel_top = monitor["top"] + (height - phys_h) // 2
        self._panel_bottom = self._panel_top + phys_h
        if self._settings["dock_side"] == "left":
            self._panel_left = monitor["left"]
            self._panel_right = monitor["left"] + self._phys_w
        else:
            self._panel_right = monitor["right"]
            self._panel_left = monitor["right"] - self._phys_w

    def _position_window(self, slide: float) -> None:
        if not self._hwnd:
            return
        if self._settings["dock_side"] == "left":
            # Flush (slide 1): window starts at the left edge; hidden
            # (slide 0): shifted a full width further left, off the edge.
            x = self._panel_left - int(round((1.0 - slide) * self._phys_w))
        else:
            x = self._panel_right - int(round(slide * self._phys_w))
        win32.set_window_pos(self._hwnd, x, self._panel_top, self._phys_w, self._phys_h)

    def _apply_geometry(self) -> None:
        """Recompute the dock rectangle and reposition it live.

        Used for setting changes made from the (open) Settings dialog,
        where the hover-poll timer — the other caller of
        ``_update_geometry`` — is frozen.
        """
        monitor = self._resolve_monitor()
        if monitor is None:
            return
        self._update_geometry(monitor)
        if self.isVisible():
            self._position_window(self._slide)

    def set_bar_height(self, pct: int) -> None:
        """Apply a new bar height live: percent of the monitor's height.

        Called by the settings dialog while its slider moves; the dock's
        rectangle is recomputed and repositioned immediately so the change
        is visible in real time.
        """
        pct = min(MAX_BAR_HEIGHT_PCT, max(MIN_BAR_HEIGHT_PCT, int(pct)))
        if pct == self._settings["bar_height_pct"]:
            return
        self._settings["bar_height_pct"] = pct
        self._apply_geometry()

    def set_panel_opacity(self, pct: int) -> None:
        """Apply a new panel background opacity live (settings dialog slider).

        Only the panel's painted background changes — icons, the active
        pill and the border keep their own colors — so the dock stays
        readable even at low opacity. No geometry is affected; the value
        is persisted when the settings dialog closes.
        """
        pct = min(MAX_PANEL_OPACITY_PCT, max(MIN_PANEL_OPACITY_PCT, int(pct)))
        if pct == self._settings["panel_opacity_pct"]:
            return
        self._settings["panel_opacity_pct"] = pct
        self._panel.opacity_pct = pct
        self._panel.update()

    def set_dock_position(self, side: str, device: str) -> None:
        """Apply a new dock side/screen live (settings dialog radios).

        The dock re-hugs the chosen edge of the chosen monitor at once:
        the panel's rounded corners flip to the opposite side and the
        window is repositioned (hotzone and tooltip follow automatically
        on the next poll / hover). Seam positions and screens that are no
        longer connected are rejected (no-op).
        """
        side = side if side in DOCK_SIDES else DEFAULT_DOCK_SIDE
        if (
            side == self._settings["dock_side"]
            and device == self._settings["dock_device"]
        ):
            return
        if not dock_position_allowed(side, device):
            return  # seam position / screen gone — keep the current dock
        self._settings["dock_side"] = side
        self._settings["dock_device"] = device
        self._panel.side = side
        self._panel.update()
        self._apply_geometry()

    def set_start_with_windows(self, enabled: bool) -> bool:
        """Enable/disable autostart at Windows sign-in (settings checkbox).

        Writes or removes the HKCU Run entry pointing at the launcher —
        the venv's ``pythonw.exe`` when present (silent start), otherwise
        ``launch.bat`` (bootstraps the venv). The saved preference is only
        updated when the registry change succeeds, so the checkbox never
        claims an entry that isn't there. Returns False on a registry
        failure; the dialog reverts the checkbox and warns in that case.
        """
        if not win32.set_start_with_windows(enabled, _autostart_command()):
            return False
        self._settings["start_with_windows"] = bool(enabled)
        return True

    # -- polling state machine ----------------------------------------------
    def _poll(self) -> None:
        if not dock_position_allowed(
            self._settings["dock_side"], self._settings["dock_device"]
        ):
            # The docked screen vanished, or its flush edge became an inner
            # seam after a display-arrangement change: re-anchor live.
            self._reanchor()
            return
        monitor = self._resolve_monitor()
        if monitor is None:
            return
        self._update_geometry(monitor)

        if self._state == "hidden":
            self._poll_hidden(time.monotonic())
        elif self._state == "visible":
            self._poll_visible(time.monotonic())

    def _poll_hidden(self, now: float) -> None:
        x, y = win32.get_cursor_pos()
        # Trigger strip: the outermost 2 px at the dock's flush edge,
        # clamped to the docked monitor. The clamp matters at inner
        # boundaries: an unbounded strip spills onto the neighbor screen,
        # so the dock would trigger from anywhere there, then instantly
        # retract (the cursor sits outside the dock) and re-trigger --
        # an endless slide-in/slide-out loop.
        if self._settings["dock_side"] == "left":
            in_hotzone = (
                self._panel_left <= x <= self._panel_left + win32.HOTZONE_PX - 1
                and self._panel_top <= y <= self._panel_bottom
            )
        else:
            in_hotzone = (
                self._panel_right - win32.HOTZONE_PX
                <= x <= self._panel_right - 1
                and self._panel_top <= y <= self._panel_bottom
            )
        # Never trigger while a mouse button is held (scrollbar drags,
        # window-control clicks, text selection sweeps).
        if in_hotzone and not win32.is_mouse_button_held():
            if self._dwell_start is None:
                self._dwell_start = now
            elif now - self._dwell_start >= DWELL_SECONDS:
                self._reveal()
        else:
            self._dwell_start = None

    def _poll_visible(self, now: float) -> None:
        if self._drag_entry is not None:
            # Never retract while the user is mid-drag, even if the cursor
            # briefly leaves the dock bounds.
            self._retract_at = None
            return
        x, y = win32.get_cursor_pos()
        buf = RETRACT_BUFFER_PX
        inside = (
            self._panel_left - buf <= x <= self._panel_right + buf
            and self._panel_top - buf <= y <= self._panel_bottom + buf
        )
        if inside:
            self._retract_at = None
        else:
            if self._retract_at is None:
                self._retract_at = now + RETRACT_GRACE_SECONDS
            elif now >= self._retract_at:
                self._retract()

    # -- reveal / retract ----------------------------------------------------
    def _reveal(self) -> None:
        if self._state != "hidden":
            return
        self._state = "opening"
        self._dwell_start = None
        self._position_window(0.0)
        self.show()
        win32.apply_dwm_styles(self._hwnd)
        self._refresh_active_state()
        self._animation.setDirection(QAbstractAnimation.Forward)
        self._animation.start()

    def _retract(self) -> None:
        if self._state not in ("visible", "opening"):
            return
        self._cancel_tip()
        self._state = "closing"
        self._retract_at = None
        self._animation.setDirection(QAbstractAnimation.Backward)
        self._animation.start()

    def _request_hide(self) -> None:
        self._retract()

    def _on_animation_finished(self) -> None:
        if self._slide <= 0.0:
            self._cancel_tip()
            self.hide()
            self._state = "hidden"
        else:
            self._state = "visible"

    # -- launch / switch ------------------------------------------------------
    def _on_icon_clicked(self, entry: dict) -> None:
        """Handle an icon click, ignoring the click that ends a reorder drag."""
        if self._drag_entry is not None:
            return
        self._launch_or_switch(entry)

    def _launch_or_switch(self, entry: dict) -> None:
        candidates = [entry["resolved"], *entry["match"], entry["exe"]]
        hwnd = win32.find_window_for_exe(candidates)
        if not hwnd:
            # .bat launchers run as cmd.exe (shared with everything else), so
            # process-name matching can't pick out "your" instance. If the dock
            # started it, remember that process and switch to a window owned by
            # it or any child it spawned — no title needed.
            pid = self._launched.get(_entry_path_key(entry))
            if pid is not None:
                hwnd = win32.find_window_for_tree(pid)
        if not hwnd and entry.get("title"):
            # Fall back to the configured window title — covers apps launched
            # outside the dock, and console windows hosted by Windows Terminal
            # (which the launched process tree doesn't own).
            hwnd = win32.find_window_for_title(entry["title"])
        if hwnd:
            win32.restore_and_focus(hwnd)
        else:
            pid = win32.launch(entry["resolved"])
            if pid is not None:
                self._launched[_entry_path_key(entry)] = pid
        self._request_hide()

    def _refresh_active_state(self) -> None:
        running = win32.get_running_process_names()
        titles = (
            win32.list_window_titles()
            if any(entry.get("title") for _row, _pill, entry in self._items)
            else set()
        )
        for _row, pill, entry in self._items:
            names = {
                os.path.basename(entry["resolved"]).lower(),
                os.path.basename(entry["exe"]).lower(),
                *(m.lower() for m in entry["match"]),
            }
            active = bool(names & running) or (
                entry["title"].strip().lower() in titles
            )
            # Instances the dock launched are tracked by PID: a .bat/.cmd that
            # is still up (its cmd.exe or a child it spawned) counts as running
            # even without a title. Stop tracking once the instance is gone.
            key = _entry_path_key(entry)
            pid = self._launched.get(key)
            if pid is not None:
                if win32.get_process_tree(pid):
                    active = True
                else:
                    del self._launched[key]
            pill.setStyleSheet(PILL_ACTIVE if active else PILL_IDLE)

    # -- context menu ---------------------------------------------------------
    @contextmanager
    def _poll_frozen(self):
        """Freeze hover-retract polling for menus/dialogs opened from the dock.

        Nested scopes (a dialog from a menu, a menu from a menu) keep
        polling frozen until the outermost scope exits, so the dock never
        retracts — and hides its owned dialogs — underneath them.
        """
        self._menu_depth += 1
        self._poll_timer.stop()
        try:
            yield
        finally:
            self._menu_depth -= 1
            if self._menu_depth <= 0:
                self._menu_depth = 0
                self._poll_timer.start()

    def _exec_menu(self, menu: QMenu, pos) -> None:
        """Show ``menu`` at ``pos``, freezing hover-retract while it's open."""
        with self._poll_frozen():
            self._open_menu = menu
            menu.exec(pos)
            self._open_menu = None

    def contextMenuEvent(self, event) -> None:
        """Right-click anywhere on the dock window opens the menu."""
        self._exec_menu(self._build_context_menu(), event.globalPos())

    def _build_context_menu(self) -> QMenu:
        menu = QMenu(self._panel)
        menu.addAction("Add app").triggered.connect(self._add_app)
        menu.addMenu(self._build_profiles_menu())
        menu.addAction("Settings").triggered.connect(self._open_settings)
        menu.addAction("Help").triggered.connect(self._open_help)
        menu.addAction("About").triggered.connect(self._open_about)
        menu.addSeparator()
        menu.addAction("Close App Panel").triggered.connect(self._quit)
        return menu

    # -- profiles -------------------------------------------------------------
    def _profile_by_name(self, name: str) -> dict | None:
        return next((p for p in self._profiles if p["name"] == name), None)

    def _build_profiles_menu(self) -> _ProfilesMenu:
        """The Profiles submenu: one switchable item per profile, plus add.

        The active profile is check-marked. Left-clicking an item switches
        to it; right-clicking one opens Rename / Duplicate / Delete (see
        ``_ProfilesMenu`` and ``_manage_profile``).
        """
        menu = _ProfilesMenu(self, self._panel)
        # Label shown by the parent menu item ("Profile >"): QMenu's title
        # IS its menuAction() text, which is what the parent displays.
        menu.setTitle("Profile")
        for profile in self._profiles:
            action = QAction(profile["name"], menu)
            action.setData(profile["name"])
            action.setCheckable(True)
            action.setChecked(profile["name"] == self._active_name)
            action.triggered.connect(
                lambda _checked=False, n=profile["name"]: self._switch_profile(n)
            )
            menu.addAction(action)
        menu.addSeparator()
        add_action = QAction("+ Add profile", menu)
        add_action.triggered.connect(self._add_profile)
        menu.addAction(add_action)
        return menu

    def _switch_profile(self, name: str) -> None:
        """Switch the dock's app list to ``name``'s profile."""
        profile = self._profile_by_name(name)
        if profile is None or name == self._active_name:
            return
        self._active_name = name
        self._entries = profile["entries"]
        self._rebuild_rows()
        self._persist()

    def _unique_profile_name(self, base: str) -> str:
        """``base`` or, if that name is taken, ``base (2)``, ``base (3)``, …"""
        base = base.strip() or "Profile"
        if self._profile_by_name(base) is None:
            return base
        i = 2
        while self._profile_by_name(f"{base} ({i})") is not None:
            i += 1
        return f"{base} ({i})"

    def _manage_profile(self, name: str, pos) -> None:
        """Per-profile actions: Rename / Duplicate / Delete.

        The open context-menu chain stays visible underneath the manage
        menu (the profile list must not vanish when a profile is managed).
        Whichever menu hides first hides the other — ``aboutToHide`` links,
        not the private ``aboutToClose`` slot — so picking an action,
        pressing Escape, or clicking outside ends the whole interaction at
        once. Runs from the event loop (see ``_ProfilesMenu``).
        """
        menu = self._build_profile_menu(name)
        chain = self._open_menu
        if chain is not None:
            menu.aboutToHide.connect(chain.close)
            chain.aboutToHide.connect(menu.close)
        menu.exec(pos)

    def _build_profile_menu(self, name: str) -> QMenu:
        """Rename / Duplicate / Delete actions for the ``name`` profile.

        The default General profile can't be renamed or deleted, so those
        items are disabled with an explanation.
        """
        is_default = name == DEFAULT_PROFILE_NAME
        menu = QMenu(self._panel)
        rename = menu.addAction("Rename")
        rename.setEnabled(not is_default)
        if is_default:
            rename.setToolTip("The default profile can't be renamed.")
        rename.triggered.connect(
            lambda _checked=False, n=name: self._rename_profile(n)
        )
        duplicate = menu.addAction("Duplicate")
        duplicate.triggered.connect(
            lambda _checked=False, n=name: self._duplicate_profile(n)
        )
        menu.addSeparator()
        delete = menu.addAction("Delete")
        delete.setEnabled(not is_default)
        if is_default:
            delete.setToolTip("The default profile can't be deleted.")
        delete.triggered.connect(
            lambda _checked=False, n=name: self._delete_profile(n)
        )
        return menu

    def _add_profile(self) -> None:
        """Create an empty profile and switch to it right away."""
        raw = self._prompt_profile_name("Add Profile", "Profile name:")
        if not raw:
            return
        name = self._unique_profile_name(raw)
        self._profiles.append({"name": name, "entries": []})
        self._persist()
        self._switch_profile(name)

    def _rename_profile(self, name: str) -> None:
        """Rename a profile; the default General profile can't be renamed."""
        profile = self._profile_by_name(name)
        if profile is None or name == DEFAULT_PROFILE_NAME:
            return
        raw = self._prompt_profile_name("Rename Profile", "Profile name:", name)
        if not raw or raw == name:
            return
        if self._profile_by_name(raw) is not None:
            self._warn(
                "Rename Profile", f"A profile named '{raw}' already exists."
            )
            return
        profile["name"] = raw
        if self._active_name == name:
            self._active_name = raw
        self._persist()

    def _duplicate_profile(self, name: str) -> None:
        """Copy a profile (with its app list) to a new one, placed right after it."""
        profile = self._profile_by_name(name)
        if profile is None:
            return
        new_name = self._unique_profile_name(f"{name} (copy)")
        clone = {"name": new_name, "entries": [dict(e) for e in profile["entries"]]}
        index = next(i for i, p in enumerate(self._profiles) if p is profile)
        self._profiles.insert(index + 1, clone)
        self._persist()

    def _delete_profile(self, name: str) -> None:
        """Delete a profile after confirmation; the default General profile is safe."""
        profile = self._profile_by_name(name)
        if profile is None or name == DEFAULT_PROFILE_NAME:
            return
        if not self._confirm(
            "Delete Profile",
            f"Delete profile '{name}' and its app list? This can't be undone.",
        ):
            return
        self._profiles.remove(profile)
        if self._active_name == name:
            # Fall back to the default profile so the dock is never empty.
            self._active_name = DEFAULT_PROFILE_NAME
            self._entries = self._profile_by_name(DEFAULT_PROFILE_NAME)["entries"]
            self._rebuild_rows()
        self._persist()

    # -- dialogs --------------------------------------------------------------
    def _exec_centered(self, dialog: QDialog) -> int:
        """Run ``dialog`` above the dock, centered on its monitor, polling frozen.

        Same placement rules as the Settings dialog / Set Title prompt: the
        dock is always-on-top, so the dialog must be raised above it, and
        hover-retract stays frozen so the dock doesn't slide away (and hide
        its owned dialog) underneath it. Returns the raw ``exec()`` result
        code — interpret it per dialog type (see ``_exec_centered_dialog``
        and ``_confirm``).
        """
        anchor = self.mapToGlobal(QPoint(self.width() // 2, self.height() // 2))
        screen = QApplication.screenAt(anchor) or QApplication.primaryScreen()
        avail = screen.availableGeometry()
        dialog.adjustSize()
        # Center on the size adjustSize() settled on, not sizeHint(): the hint
        # can be narrower than the dialog (the Help dialog's QTextBrowser hints
        # ~288 px wide while the dialog is fixed at 460), which would offset the
        # centering. For dialogs that size to their content the two are equal.
        size = dialog.size()
        dialog.move(
            avail.center().x() - size.width() // 2,
            avail.center().y() - size.height() // 2,
        )
        with self._poll_frozen():
            return dialog.exec()

    def _exec_centered_dialog(self, dialog: QDialog) -> bool:
        """``_exec_centered`` normalized to a bool for plain dialogs.

        Only valid when ``exec()`` returns a ``QDialog.DialogCode``
        (``QInputDialog``, custom ``QDialog`` subclasses). ``QMessageBox``
        instead returns the clicked ``StandardButton`` value — compare it
        against that button via ``_exec_centered`` (see ``_confirm``).
        """
        return self._exec_centered(dialog) == QDialog.DialogCode.Accepted

    def _prompt_profile_name(self, title: str, label: str, value: str = "") -> str | None:
        """Ask for a profile name; returns the trimmed text, or None if cancelled/empty."""
        dialog = QInputDialog(self)
        dialog.setWindowTitle(title)
        dialog.setLabelText(label)
        dialog.setTextValue(value)
        dialog.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        if not self._exec_centered_dialog(dialog):
            return None
        return dialog.textValue().strip() or None

    def _confirm(self, title: str, text: str) -> bool:
        """Yes/No confirmation dialog, centered on the dock's monitor."""
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        box.setDefaultButton(QMessageBox.StandardButton.No)
        box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        # QMessageBox.exec() returns the clicked StandardButton value
        # (Yes = 0x4000), NOT QDialog::Accepted — comparing against
        # Accepted made every confirmation decline (delete/import silently
        # did nothing). Only a Yes click may confirm; No / Esc / closing
        # the window all decline.
        return self._exec_centered(box) == QMessageBox.StandardButton.Yes

    def _warn(self, title: str, text: str) -> None:
        """Informational warning dialog, centered on the dock's monitor."""
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self._exec_centered_dialog(box)

    def _persist(self) -> None:
        """Save the profiles, the active profile and settings to ``config.json``."""
        save_config(self._profiles, self._active_name, settings=self._settings)

    def _open_settings(self) -> None:
        """Open the settings modal, centered on the dock's monitor.

        Like the Set Title prompt, it is raised above the topmost dock and
        hover-retract is frozen while it's open, so the dock can't retract
        underneath it (hiding the dock would also hide its owned dialog).
        Slider/radio changes apply in real time; the settings are
        persisted when the dialog closes, but only if something changed.
        If the dialog's Export/Import button was clicked, the file picker
        runs right after the dialog closes (outside the modal loop).
        """
        original_settings = dict(self._settings)
        dialog = _SettingsDialog(self, original_settings, self)
        dialog.setWindowFlag(Qt.WindowStaysOnTopHint, True)

        # Center on the monitor that contains the dock so the dialog sits
        # fully on-screen and clear of the dock's right-edge strip.
        anchor = self.mapToGlobal(QPoint(self.width() // 2, self.height() // 2))
        screen = QApplication.screenAt(anchor) or QApplication.primaryScreen()
        avail = screen.availableGeometry()
        dialog.adjustSize()
        hint = dialog.sizeHint()
        dialog.move(
            avail.center().x() - hint.width() // 2,
            avail.center().y() - hint.height() // 2,
        )

        was_running = self._poll_timer.isActive()
        if was_running:
            self._poll_timer.stop()
        try:
            dialog.exec()
        finally:
            if was_running:
                self._poll_timer.start()

        if self._settings != original_settings:
            self._persist()

        # Backup actions run after the dialog has closed, so their file
        # pickers open outside the modal loop (same pattern as Add app).
        if dialog._export_requested:
            self._export_backup()
        elif dialog._import_requested:
            self._import_backup()

    def _open_help(self) -> None:
        """Open the Help modal: a short guide to titles and launch-or-switch."""
        dialog = _HelpDialog(self)
        dialog.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self._exec_centered_dialog(dialog)

    def _open_about(self) -> None:
        """Open the About modal: the app's title and current version.

        The version comes from ``__version__`` — the single source of truth.
        """
        box = QMessageBox(self)
        box.setWindowTitle("About")
        box.setText(f"App Panel\nVersion {__version__}")
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self._exec_centered_dialog(box)

    def _export_backup(self) -> None:
        """Write all app data (profiles, active profile, settings) to a JSON file.

        The file is a full backup: every profile with its app list, which
        profile is active, and the settings. Nothing is written unless a
        file was picked; a failed write warns instead of crashing the dock.
        """
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export json",
            "app-panel-backup.json",
            "JSON files (*.json);;All files (*.*)",
        )
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        data = _build_backup(self._profiles, self._active_name, self._settings)
        try:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
                fh.write("\n")
                fh.flush()
        except OSError as exc:
            self._warn(
                "Export failed",
                f"The backup file couldn't be written:\n{path}\n\n{exc}",
            )
            return
        _note(f"backup exported to {path}")

    def _import_backup(self) -> None:
        """Replace all profiles and settings from a JSON backup file.

        The file is validated first (anything without usable profile data is
        rejected, so an arbitrary JSON file can't wipe the panel) and the
        replacement is confirmed. On success the dock re-anchors to the
        imported settings (a forbidden or unknown position is normalized
        like at startup), rebuilds the icon rows and persists to
        ``config.json``.
        """
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import json",
            "",
            "JSON files (*.json);;All files (*.*)",
        )
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as fh:
                raw = json.load(fh)
        except (OSError, ValueError):
            raw = None
        parsed = _parse_backup(raw) if isinstance(raw, dict) else None
        if parsed is None:
            self._warn(
                "Import failed",
                "That file isn't a valid App Panel backup — expected a JSON "
                "file exported from Settings → Export json.",
            )
            return
        profiles, active_name, settings = parsed
        if settings is None:
            settings = dict(self._settings)
        if not dock_position_allowed(
            settings["dock_side"], settings["dock_device"]
        ):
            settings["dock_side"], settings["dock_device"] = (
                default_dock_position()
            )
        n_apps = sum(len(p["entries"]) for p in profiles)
        if not self._confirm(
            "Import JSON",
            f"Replace the current profiles and settings with this backup?\n\n"
            f"{len(profiles)} profile(s), {n_apps} app(s), "
            f"active profile '{active_name}'. This can't be undone.",
        ):
            return
        # Replace in place. ``_entries`` is rebound to the new active
        # profile's list, exactly like ``_switch_profile`` — add/remove/drag
        # then mutate the right list in place.
        self._profiles[:] = profiles
        active = self._profile_by_name(active_name) or self._profiles[0]
        self._active_name = active["name"]
        self._entries = active["entries"]
        self._rebuild_rows()
        # Apply the imported settings live, before ``_settings`` adopts them,
        # so the setters don't no-op on values that match the old settings.
        self.set_bar_height(settings["bar_height_pct"])
        self.set_panel_opacity(settings["panel_opacity_pct"])
        self.set_dock_position(settings["dock_side"], settings["dock_device"])
        # Restore the autostart preference too. If the registry write fails,
        # the imported flag is dropped (the old one is kept) and the user is
        # told — the setting must never claim an entry that isn't there.
        if not self.set_start_with_windows(settings["start_with_windows"]):
            settings["start_with_windows"] = self._settings["start_with_windows"]
            self._warn(
                "Import",
                "The Windows startup entry couldn't be updated, so the "
                "imported 'Start with Windows' preference was not applied.",
            )
        self._settings.clear()
        self._settings.update(settings)
        self._persist()
        _note(f"backup imported from {path}")

    # -- add / remove apps ------------------------------------------------------
    def _add_app(self) -> None:
        """Open a file picker and add the chosen program to the panel.

        The display name comes from the file's base name, except for
        ``.bat``/``.cmd`` launchers (often generically named, like
        ``launch.bat``), which get their containing folder's name instead —
        see :func:`_default_name`.

        When the same program is already listed in any profile (matched by
        :func:`_entry_path_key`, the same rule :meth:`_propagate_title`
        uses), the existing entry's ``title`` and ``match`` are copied over,
        so a duplicate launcher doesn't need its title set again.
        """
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Add app",
            "",
            "Programs (*.exe *.bat *.cmd *.lnk);;All files (*.*)",
        )
        if not path:
            return
        entry = {
            "name": _default_name(path),
            "exe": path,
            "resolved": win32.resolve_exe(path),
            "icon": "",
            "title": "",
            "match": [],
        }
        existing = self._find_same_path_entry(entry)
        if existing is not None:
            entry["title"] = existing.get("title", "")
            entry["match"] = list(existing.get("match", []))
        self._entries.append(entry)
        self._persist()
        self._append_row(entry)
        self._refresh_active_state()

    def _find_same_path_entry(self, entry: dict) -> dict | None:
        """The first entry in any profile launching the same program as ``entry``.

        Matched by :func:`_entry_path_key` (resolved path, falling back to
        ``exe``, case-normalized); None when nothing matches.
        """
        key = _entry_path_key(entry)
        if not key:
            return None
        for profile in self._profiles:
            for other in profile["entries"]:
                if _entry_path_key(other) == key:
                    return other
        return None

    def _set_title(self, entry: dict) -> None:
        """Prompt for the entry's window title and persist it.

        Titles are optional: the dock tracks instances it launches by process
        tree. A title only helps when the app is started outside the panel, or
        when its window is a console hosted by Windows Terminal (outside the
        launched tree), so click-again can still find it.

        The prompt is raised above the topmost dock and centered on the monitor
        that holds the dock, so it is never clipped by the screen edge or hidden
        behind the dock. Hover-retract is frozen while it is open, so the dock
        doesn't retract underneath it (hiding the dock would also hide its owned
        dialog).
        """
        dialog = QInputDialog(self)
        dialog.setWindowTitle("Set Title")
        dialog.setLabelText("Window title to match (launch-or-switch):")
        dialog.setTextValue(entry.get("title", ""))
        dialog.setTextEchoMode(QLineEdit.Normal)
        # Keep the prompt above the topmost dock rather than behind it.
        dialog.setWindowFlag(Qt.WindowStaysOnTopHint, True)

        # Center on the monitor that contains the dock so the dialog sits fully
        # on-screen and clear of the dock's right-edge strip.
        anchor = self.mapToGlobal(QPoint(self.width() // 2, self.height() // 2))
        screen = QApplication.screenAt(anchor) or QApplication.primaryScreen()
        avail = screen.availableGeometry()
        dialog.adjustSize()
        hint = dialog.sizeHint()
        dialog.move(
            avail.center().x() - hint.width() // 2,
            avail.center().y() - hint.height() // 2,
        )

        was_running = self._poll_timer.isActive()
        if was_running:
            self._poll_timer.stop()
        try:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
        finally:
            if was_running:
                self._poll_timer.start()
        if not accepted:
            return
        entry["title"] = dialog.textValue().strip()
        updated = self._propagate_title(entry)
        self._persist()
        self._refresh_active_state()
        if updated:
            _note(f"propagated title to {updated} same-path entries")

    def _propagate_title(self, entry: dict) -> int:
        """Give ``entry``'s title to every entry pointing at the same path.

        The same program listed in several profiles is the same window, so
        one title fits all of them: entries whose path key
        (:func:`_entry_path_key`) matches get their title replaced — in every
        profile, including the active one. Entries are mutated in place; the
        caller's persist writes them to ``config.json``. Returns how many
        entries were updated.
        """
        key = _entry_path_key(entry)
        if not key:
            return 0
        title = entry.get("title", "")
        updated = 0
        for profile in self._profiles:
            for other in profile["entries"]:
                if other is entry:
                    continue
                other_key = _entry_path_key(other)
                if other_key == key and other.get("title", "") != title:
                    other["title"] = title
                    updated += 1
        return updated

    def _remove_entry(self, entry: dict) -> None:
        """Drop ``entry`` from the panel and persist the change."""
        for i, (row, _pill, e) in enumerate(self._items):
            if e is entry:
                self._layout.removeWidget(row)
                row.deleteLater()
                self._items.pop(i)
                break
        # In-place: ``_entries`` is the active profile's own list.
        self._entries[:] = [e for e in self._entries if e is not entry]
        self._persist()
        self._refresh_active_state()

    def _build_copy_menu(self, entry: dict) -> QMenu:
        """The "Copy to profile" submenu: one item per profile.

        Picking a profile copies ``entry`` into it and switches to it (see
        :meth:`_copy_entry_to`). The active profile is grayed out — its list
        already contains ``entry``.
        """
        menu = QMenu("Copy to profile")
        for profile in self._profiles:
            action = QAction(profile["name"], menu)
            is_active = profile["name"] == self._active_name
            action.setEnabled(not is_active)
            if is_active:
                action.setToolTip("The active profile")
            action.triggered.connect(
                lambda _checked=False, n=profile["name"]: self._copy_entry_to(
                    entry, n
                )
            )
            menu.addAction(action)
        return menu

    def _copy_entry_to(self, entry: dict, profile_name: str) -> None:
        """Append a copy of ``entry`` to ``profile_name`` and switch to it.

        The copy is a standalone dict with its own ``match`` list, so later
        edits to one copy don't affect the other. If the target already
        lists the same program (same :func:`_entry_path_key`), the copy is
        refused with a warning — no duplicate icon, no switch.
        """
        profile = self._profile_by_name(profile_name)
        if profile is None or profile_name == self._active_name:
            return
        key = _entry_path_key(entry)
        if key and any(_entry_path_key(other) == key for other in profile["entries"]):
            self._warn(
                "Copy to profile",
                f"'{entry.get('name', '')}' is already in '{profile_name}'.",
            )
            return
        clone = dict(entry)
        clone["match"] = list(entry.get("match", []))
        profile["entries"].append(clone)
        self._persist()
        self._switch_profile(profile_name)

    def _quit(self) -> None:
        app = QApplication.instance()
        if app is not None:
            app.quit()


def _selftest() -> int:
    """Headless-ish smoke test: ``python main.py --selftest``."""
    print(f"App Panel {__version__} self-test")
    ok = True

    profiles, active = load_profiles()
    print(f"[{'PASS' if profiles else 'FAIL'}] profiles: {len(profiles)}")
    for profile in profiles:
        marker = "*" if profile["name"] == active else " "
        print(f"    [{marker}] {profile['name']}: {len(profile['entries'])} apps")
    ok = ok and bool(profiles)

    entries = next(p["entries"] for p in profiles if p["name"] == active)
    print(
        f"[{'PASS' if entries else 'WARN'}] active profile '{active}': "
        f"{len(entries)} programs"
    )
    for entry in entries:
        print(f"    - {entry['name']} -> {entry['resolved']}")

    settings = load_settings()
    print(
        f"[PASS] settings: bar height {settings['bar_height_pct']}% "
        f"(range {MIN_BAR_HEIGHT_PCT}-{MAX_BAR_HEIGHT_PCT}%), "
        f"panel opacity {settings['panel_opacity_pct']}% "
        f"(range {MIN_PANEL_OPACITY_PCT}-{MAX_PANEL_OPACITY_PCT}%), "
        f"dock at {settings['dock_side']} edge of {settings['dock_device']}"
    )

    monitors = win32.get_monitors()
    print(f"[{'PASS' if monitors else 'FAIL'}] monitors: {len(monitors)}")
    primary = win32.get_primary_monitor()
    for monitor in monitors:
        label = monitor_label(monitor, primary, monitors)
        print(
            f"    - {label}: {monitor['device']} "
            f"({monitor['right'] - monitor['left']}x{monitor['bottom'] - monitor['top']})"
        )
    ok = ok and bool(monitors)

    vs = win32.get_virtual_screen()
    print(f"[{'PASS' if vs else 'FAIL'}] virtual screen: {vs}")
    ok = ok and vs is not None

    # Docking positions: one option per connected screen × edge; only
    # outer-edge positions are selectable (seams are locked out).
    for side, device, label, allowed in dock_options():
        tag = "allowed" if allowed else "seam (not allowed)"
        print(f"[INFO] position '{label}' ({device}): {tag}")
    saved_allowed = dock_position_allowed(
        settings["dock_side"], settings["dock_device"]
    )
    print(
        f"[{'PASS' if saved_allowed else 'WARN'}] saved position "
        f"({settings['dock_side']}/{settings['dock_device']}) is "
        + ("allowed" if saved_allowed else "not allowed — normalized at startup")
    )

    x, y = win32.get_cursor_pos()
    print(f"[PASS] cursor position: ({x}, {y})")
    print(f"[INFO] mouse button held: {win32.is_mouse_button_held()}")

    names = win32.get_running_process_names()
    print(f"[{'PASS' if names else 'FAIL'}] running processes: {len(names)}")
    ok = ok and bool(names)

    app = QApplication.instance() or QApplication(sys.argv)
    for entry in entries:
        icon = AppPanelDock._icon_for(entry)
        status = "PASS" if not icon.isNull() else "WARN"
        print(f"[{status}] icon for {entry['name']}")

    hwnd = win32.find_window_for_exe("explorer.exe")
    print(f"[INFO] explorer window found: {hwnd}")

    print("Self-test complete.")
    return 0 if ok else 1


def main() -> int:
    # One dock per session: a second launch (e.g. launch.bat again while the
    # autostart instance is running) exits with a note instead of docking a
    # second panel that overlaps the first on hover.
    if not win32.acquire_single_instance():
        win32.show_single_instance_notice()
        return 0
    app = QApplication(sys.argv)
    app.setApplicationName("App Panel")
    app.setApplicationVersion(__version__)
    app.setQuitOnLastWindowClosed(False)

    profiles, active = load_profiles()
    dock = AppPanelDock(profiles, active)
    # The dock starts hidden; the poll timer reveals it on hover.
    return app.exec()


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(_selftest())
    sys.exit(main())
