"""App Panel -- a lightweight, auto-hiding edge dock for Windows 11.

A curated launchbar / app switcher that hugs a chosen edge of a chosen
monitor (primary or secondary, left or right — see ``config.json`` settings;
default: the right edge of the secondary monitor). It never populates with
arbitrary running windows: only the programs listed in ``config.json`` are
shown, and their order can be rearranged by dragging icons up or down
(persisted to ``config.json``).

Run with ``launch.bat`` (or ``venv\\Scripts\\pythonw.exe main.py``).
"""

from __future__ import annotations

import json
import os
import sys
import time

from PySide6.QtCore import (
    QEasingCurve,
    QAbstractAnimation,
    QFileInfo,
    QPoint,
    Property,
    QSize,
    QTimer,
    QPropertyAnimation,
    Qt,
)
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFileIconProvider,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QRadioButton,
    QSlider,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import win32_utils as win32

__version__ = "0.2.0.1"

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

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

#: Fallback list used when config.json is missing or unreadable.
DEFAULT_ENTRIES = [
    {"name": "File Explorer", "exe": "explorer.exe"},
    {"name": "Notepad", "exe": "notepad.exe"},
    {"name": "Calculator", "exe": "calc.exe", "match": ["Calculator.exe"]},
    {"name": "Windows Terminal", "exe": "wt.exe", "match": ["WindowsTerminal.exe"]},
    {"name": "Paint", "exe": "mspaint.exe"},
]


def _read_config_data(path: str = CONFIG_PATH) -> dict:
    """Read ``config.json`` as a dict; empty dict when missing or unreadable."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load_config(path: str = CONFIG_PATH) -> list[dict]:
    """Load and normalize the curated program list from ``config.json``."""
    raw = _read_config_data(path).get("programs", [])
    if not isinstance(raw, list):
        raw = []

    entries = []
    for item in raw:
        exe = str(item.get("exe", "")).strip()
        if not exe:
            continue
        entries.append(
            {
                "name": str(item.get("name") or os.path.basename(exe)),
                "exe": exe,
                "resolved": win32.resolve_exe(exe),
                "icon": str(item.get("icon", "")).strip(),
                "title": str(item.get("title", "")).strip(),
                "match": [str(m) for m in item.get("match", []) if m],
            }
        )
    return entries or DEFAULT_ENTRIES


def load_settings(path: str = CONFIG_PATH) -> dict:
    """Load user settings from ``config.json``, normalized to valid values.

    Unknown or malformed values fall back to the defaults; ``bar_height_pct``
    and ``panel_opacity_pct`` are clamped to the sliders' allowed ranges.
    The dock position is
    ``dock_side`` + ``dock_device`` (a monitor device name like
    ``\\\\.\\DISPLAY2``); the legacy ``dock_screen`` key ("primary"/"secondary")
    is migrated to a device name on load. An unresolvable device stays empty
    here — the dock re-anchors it to a valid position at startup.
    """
    raw = _read_config_data(path).get("settings")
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

    return {
        "bar_height_pct": pct,
        "panel_opacity_pct": opacity,
        "dock_side": side,
        "dock_device": device,
    }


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

    Preference: the right edge of a monitor sitting on the desktop's right
    boundary (the primary preferred among those), then the left edge of a
    monitor on the left boundary — the classic rightmost-edge dock on a
    typical horizontal layout. Falls back to the default side when nothing
    resolves.
    """
    monitors = win32.get_monitors()
    if not monitors:
        return (DEFAULT_DOCK_SIDE, "")
    primary = win32.get_primary_monitor()
    fallback = primary["device"] if primary is not None else monitors[0]["device"]
    vs = win32.get_virtual_screen()
    if vs is None:
        return (DEFAULT_DOCK_SIDE, fallback)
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
    return (DEFAULT_DOCK_SIDE, fallback)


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


def save_config(
    entries: list[dict],
    settings: dict | None = None,
    path: str = CONFIG_PATH,
) -> None:
    """Persist the curated program list (and optionally settings) to ``config.json``.

    Only the user-editable program keys are written (the derived ``resolved`` path
    is dropped) so the file stays clean and re-loadable. Keys not managed here
    (including ``settings`` when not passed) are preserved from the existing file.
    Saving is best-effort: a failure here never crashes the dock, it just isn't
    persisted.
    """
    data = _read_config_data(path)
    programs = []
    for e in entries:
        item = {"name": e["name"], "exe": e["exe"]}
        if e.get("icon"):
            item["icon"] = e["icon"]
        if e.get("title"):
            item["title"] = e["title"]
        if e.get("match"):
            item["match"] = e["match"]
        programs.append(item)
    data["programs"] = programs
    if settings is not None:
        data["settings"] = settings
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
            fh.write("\n")
    except OSError:
        pass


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

    def show_at(self, text: str, right_x: int, center_y: int) -> None:
        """Show ``text`` with its right edge at ``right_x`` and vertical
        centre at ``center_y`` (global logical coordinates)."""
        self.setText(text)
        fm = self.fontMetrics()
        self.setFixedSize(
            max(fm.horizontalAdvance(text) + 20, 48),
            max(fm.height() + 12, 26),
        )
        self.move(right_x - self.width(), center_y - self.height() // 2)
        self.show()
        self.raise_()

    def show_at_left(self, text: str, left_x: int, center_y: int) -> None:
        """Show ``text`` with its left edge at ``left_x`` and vertical
        centre at ``center_y`` (global logical coordinates)."""
        self.setText(text)
        fm = self.fontMetrics()
        self.setFixedSize(
            max(fm.horizontalAdvance(text) + 20, 48),
            max(fm.height() + 12, 26),
        )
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
        menu.addSeparator()
        menu.addAction("Remove from panel").triggered.connect(
            lambda: dock._remove_entry(self._entry)
        )
        dock._exec_menu(menu, event.globalPos())


class _SettingsDialog(QDialog):
    """Settings modal: bar-height slider, panel-opacity slider, docking position.

    All controls apply live through the dock (``set_bar_height`` /
    ``set_panel_opacity`` / ``set_dock_position``): the dock recomputes
    and repositions itself immediately, even though the hover-poll timer
    is frozen while the dialog is open. Values are written to
    ``config.json`` only after the dialog closes, and only when something
    actually changed.
    """

    def __init__(self, dock: "AppPanelDock", settings: dict, parent=None):
        super().__init__(parent)
        self._dock = dock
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

    def _update_label(self, value: int) -> None:
        self._value_label.setText(f"{value}%")

    def _update_opacity_label(self, value: int) -> None:
        self._opacity_label.setText(f"{value}%")


class AppPanelDock(QWidget):
    """The auto-hiding dock window itself."""

    # Animated slide position: 0.0 = fully hidden (off-screen right),
    # 1.0 = fully open (flush against the monitor edge).
    slide = Property(float, _get_slide, _set_slide)

    def __init__(self, entries: list[dict]):
        super().__init__()
        self._entries = entries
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
        self._dpr = 1.0
        self._device: str | None = None
        self._hwnd: int | None = None
        self._phys_w = 0
        self._phys_h = 0
        self._panel_left = self._panel_right = 0
        self._panel_top = self._panel_bottom = 0
        self._items: list[tuple[QWidget, QLabel, dict]] = []
        self._drag_entry: dict | None = None
        self._drag_button: _AppButton | None = None
        self._drag_start_ids: list[int] = []
        self._tip = _HoverTip()
        self._tip_text = ""
        self._tip_button: _AppButton | None = None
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
        self._layout.addStretch(1)

        for entry in self._entries:
            row, pill, _button = self._make_row(entry)
            self._layout.addWidget(row)
            self._items.append((row, pill, entry))

        self._layout.addStretch(1)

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
        if not hwnd and entry.get("title"):
            # .bat launchers run as cmd.exe/python.exe, so process matching can
            # miss (or false-positive); the app's window title is precise.
            hwnd = win32.find_window_for_title(entry["title"])
        if hwnd:
            win32.restore_and_focus(hwnd)
        else:
            win32.launch(entry["resolved"])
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
            pill.setStyleSheet(PILL_ACTIVE if active else PILL_IDLE)

    # -- context menu ---------------------------------------------------------
    def _exec_menu(self, menu: QMenu, pos) -> None:
        """Show ``menu`` at ``pos``, freezing hover-retract while it's open."""
        self._poll_timer.stop()
        menu.exec(pos)
        self._poll_timer.start()

    def contextMenuEvent(self, event) -> None:
        """Right-click anywhere on the dock window opens the menu."""
        self._exec_menu(self._build_context_menu(), event.globalPos())

    def _build_context_menu(self) -> QMenu:
        menu = QMenu(self._panel)
        menu.addAction("Add app").triggered.connect(self._add_app)
        menu.addAction("Settings").triggered.connect(self._open_settings)
        menu.addSeparator()
        menu.addAction("Close App Panel").triggered.connect(self._quit)
        return menu

    def _persist(self) -> None:
        """Save the current entries and settings to ``config.json``."""
        save_config(self._entries, settings=self._settings)

    def _open_settings(self) -> None:
        """Open the settings modal, centered on the dock's monitor.

        Like the Set Title prompt, it is raised above the topmost dock and
        hover-retract is frozen while it's open, so the dock can't retract
        underneath it (hiding the dock would also hide its owned dialog).
        Slider/radio changes apply in real time; the settings are
        persisted when the dialog closes, but only if something changed.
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

    # -- add / remove apps ------------------------------------------------------
    def _add_app(self) -> None:
        """Open a file picker and add the chosen program to the panel."""
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Add app",
            "",
            "Programs (*.exe *.bat *.cmd *.lnk);;All files (*.*)",
        )
        if not path:
            return
        entry = {
            "name": os.path.splitext(os.path.basename(path))[0],
            "exe": path,
            "resolved": win32.resolve_exe(path),
            "icon": "",
            "title": "",
            "match": [],
        }
        self._entries.append(entry)
        self._persist()
        self._append_row(entry)
        self._refresh_active_state()

    def _set_title(self, entry: dict) -> None:
        """Prompt for the entry's window title and persist it.

        The title lets the dock recognize the running instance of a launcher
        (typically a ``.bat``/``.cmd``) whose process can't be matched by name,
        so click-again switches to it instead of relaunching.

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
        self._persist()
        self._refresh_active_state()

    def _remove_entry(self, entry: dict) -> None:
        """Drop ``entry`` from the panel and persist the change."""
        for i, (row, _pill, e) in enumerate(self._items):
            if e is entry:
                self._layout.removeWidget(row)
                row.deleteLater()
                self._items.pop(i)
                break
        self._entries = [e for e in self._entries if e is not entry]
        self._persist()
        self._refresh_active_state()

    def _quit(self) -> None:
        app = QApplication.instance()
        if app is not None:
            app.quit()


def _selftest() -> int:
    """Headless-ish smoke test: ``python main.py --selftest``."""
    print(f"App Panel {__version__} self-test")
    ok = True

    entries = load_config()
    print(f"[{'PASS' if entries else 'FAIL'}] config: {len(entries)} programs")
    for entry in entries:
        print(f"    - {entry['name']} -> {entry['resolved']}")
    ok = ok and bool(entries)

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
    app = QApplication(sys.argv)
    app.setApplicationName("App Panel")
    app.setApplicationVersion(__version__)
    app.setQuitOnLastWindowClosed(False)

    dock = AppPanelDock(load_config())
    # The dock starts hidden; the poll timer reveals it on hover.
    return app.exec()


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(_selftest())
    sys.exit(main())
