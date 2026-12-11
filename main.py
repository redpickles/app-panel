"""App Panel -- a lightweight, auto-hiding edge dock for Windows 11.

A curated launchbar / app switcher that sticks to the outer right edge of
the rightmost monitor. It never populates with arbitrary running windows:
only the programs listed in ``config.json`` are shown, and their order can
be rearranged by dragging icons up or down (persisted to ``config.json``).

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
    QFileDialog,
    QFileIconProvider,
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import win32_utils as win32

__version__ = "0.1.1.5"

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


def save_config(entries: list[dict], path: str = CONFIG_PATH) -> None:
    """Persist the curated program list back to ``config.json``.

    Only the user-editable keys are written (the derived ``resolved`` path is
    dropped) so the file stays clean and re-loadable. Saving is best-effort:
    a failure here never crashes the dock, it just isn't persisted.
    """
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
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"programs": programs}, fh, indent=2)
            fh.write("\n")
    except OSError:
        pass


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

        self._panel = _Panel(self)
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
        """Place the tooltip just left of the dock, centred on its icon."""
        button = self._tip_button
        if button is None or not self.isVisible():
            return
        center_y = button.mapToGlobal(QPoint(0, 0)).y() + button.height() // 2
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
            save_config(self._entries)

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
        menu.addSeparator()
        menu.addAction("Close App Panel").triggered.connect(self._quit)
        return menu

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
        save_config(self._entries)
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
        save_config(self._entries)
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
        save_config(self._entries)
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
