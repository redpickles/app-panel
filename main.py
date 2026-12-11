"""App Panel -- a lightweight, auto-hiding edge dock for Windows 11.

A curated launchbar / app switcher that sticks to the outer right edge of
the rightmost monitor. It never populates with arbitrary running windows:
only the programs listed in ``config.json`` are shown, in a fixed order.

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
    Property,
    QSize,
    QTimer,
    QPropertyAnimation,
    Qt,
)
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QFileIconProvider,
    QHBoxLayout,
    QLabel,
    QMenu,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import win32_utils as win32

__version__ = "0.1.0.7"

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

# --- behavior tuning --------------------------------------------------------
POLL_INTERVAL_MS = 35          # cursor polling rate (30-40 ms band)
DWELL_SECONDS = 0.200          # hover time before the dock reveals
RETRACT_GRACE_SECONDS = 0.250  # time outside the dock before it hides
RETRACT_BUFFER_PX = 10         # extra margin around the dock while open
PANEL_WIDTH_LOGICAL = 72       # dock width in logical (DPI-independent) px
ICON_SIZE = 32                 # icon size in logical px
CORNER_RADIUS = 12             # panel corner radius, left side only
ANIMATION_MS = 180             # slide-in / slide-out duration
ACTIVE_POLL_MS = 1500          # "is this app running?" refresh interval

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


def load_config(path: str = CONFIG_PATH) -> list[dict]:
    """Load and normalize the curated program list from ``config.json``."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        raw = data.get("programs", [])
    except (OSError, ValueError):
        raw = DEFAULT_ENTRIES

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


def _get_slide(self) -> float:
    return self._slide


def _set_slide(self, value: float) -> None:
    self._slide = value
    self._position_window(value)


class _Panel(QWidget):
    """Dark translucent panel with 12 px rounded corners on the left side only.

    The right edge sits flush against the monitor edge, so only the two
    left corners are rounded. QSS can't do per-corner radii, so the panel
    paints its own background and border.
    """

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        r = CORNER_RADIUS
        rect = self.rect()
        path = QPainterPath()
        path.moveTo(rect.left() + r, rect.top())
        path.lineTo(rect.right(), rect.top())
        path.lineTo(rect.right(), rect.bottom())
        path.lineTo(rect.left() + r, rect.bottom())
        path.quadTo(rect.left(), rect.bottom(), rect.left(), rect.bottom() - r)
        path.lineTo(rect.left(), rect.top() + r)
        path.quadTo(rect.left(), rect.top(), rect.left() + r, rect.top())
        path.closeSubpath()

        painter.fillPath(path, QColor(28, 28, 30, 215))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 36), 1))
        painter.drawPath(path)


class AppPanelDock(QWidget):
    """The auto-hiding dock window itself."""

    # Animated slide position: 0.0 = fully hidden (off-screen right),
    # 1.0 = fully open (flush against the monitor edge).
    slide = Property(float, _get_slide, _set_slide)

    def __init__(self, entries: list[dict]):
        super().__init__()
        self._entries = entries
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
        self._items: list[tuple[QLabel, dict]] = []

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

        self._panel = _Panel(self)
        outer.addWidget(self._panel)

        layout = QVBoxLayout(self._panel)
        layout.setContentsMargins(8, 10, 8, 10)
        layout.setSpacing(6)
        layout.addStretch(1)

        for entry in self._entries:
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(4)

            # Active-state pill. Fixed size keeps the icon position locked
            # whether or not the app is currently running.
            pill = QLabel(row)
            pill.setFixedSize(3, 14)
            pill.setStyleSheet(PILL_IDLE)

            button = QToolButton(row)
            button.setIcon(self._icon_for(entry))
            button.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
            button.setToolButtonStyle(Qt.ToolButtonIconOnly)
            button.setAutoRaise(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setToolTip(entry["name"])
            button.clicked.connect(
                lambda _checked=False, e=entry: self._launch_or_switch(e)
            )

            row_layout.addStretch(1)
            row_layout.addWidget(pill)
            row_layout.addWidget(button)
            row_layout.addStretch(1)

            layout.addWidget(row)
            self._items.append((pill, entry))

        layout.addStretch(1)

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
    def _update_geometry(self, monitor: dict) -> None:
        """Recompute the dock rectangle from live monitor metrics."""
        if monitor["device"] != self._device:
            self._device = monitor["device"]
            self._dpr = win32.get_monitor_dpi(monitor["device"])

        height = monitor["bottom"] - monitor["top"]
        phys_h = height // 2  # middle 50% of the monitor height
        self._phys_w = round(PANEL_WIDTH_LOGICAL * self._dpr)
        self._phys_h = phys_h
        self._panel_top = monitor["top"] + (height - phys_h) // 2
        self._panel_bottom = self._panel_top + phys_h
        self._panel_left = monitor["right"] - self._phys_w
        self._panel_right = monitor["right"]

    def _position_window(self, slide: float) -> None:
        if not self._hwnd:
            return
        x = self._panel_right - int(round(slide * self._phys_w))
        win32.set_window_pos(self._hwnd, x, self._panel_top, self._phys_w, self._phys_h)

    # -- polling state machine ----------------------------------------------
    def _poll(self) -> None:
        monitor = win32.get_rightmost_monitor()
        if monitor is None:
            return
        self._update_geometry(monitor)

        if self._state == "hidden":
            self._poll_hidden(time.monotonic())
        elif self._state == "visible":
            self._poll_visible(time.monotonic())

    def _poll_hidden(self, now: float) -> None:
        x, y = win32.get_cursor_pos()
        in_hotzone = (
            x >= self._panel_right - win32.HOTZONE_PX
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
        self._state = "closing"
        self._retract_at = None
        self._animation.setDirection(QAbstractAnimation.Backward)
        self._animation.start()

    def _request_hide(self) -> None:
        self._retract()

    def _on_animation_finished(self) -> None:
        if self._slide <= 0.0:
            self.hide()
            self._state = "hidden"
        else:
            self._state = "visible"

    # -- launch / switch ------------------------------------------------------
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
            if any(entry.get("title") for _pill, entry in self._items)
            else set()
        )
        for pill, entry in self._items:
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
    def contextMenuEvent(self, event) -> None:
        """Right-click anywhere on the dock window opens the menu."""
        menu = self._build_context_menu()
        # Freeze the hover-retract logic so the dock doesn't slide away
        # while the menu is open.
        self._poll_timer.stop()
        menu.exec(event.globalPos())
        self._poll_timer.start()

    def _build_context_menu(self) -> QMenu:
        menu = QMenu(self._panel)
        menu.addAction("Close App Panel").triggered.connect(self._quit)
        return menu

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

    monitor = win32.get_rightmost_monitor()
    print(f"[{'PASS' if monitor else 'FAIL'}] rightmost monitor: {monitor}")
    ok = ok and monitor is not None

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
