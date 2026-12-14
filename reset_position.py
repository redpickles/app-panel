"""Reset the dock position in ``config.json`` to the failsafe default.

Used by ``kill.bat`` when the dock is stranded off-screen or otherwise
unreachable: after the dock processes are killed, this rewrites ONLY
``settings.dock_side`` / ``settings.dock_device`` to a valid outer-edge
position (:func:`win32_utils.default_dock_position` — right edge of a
monitor on the desktop's right boundary, primary preferred, else the left
edge) so the next launch docks somewhere reachable. Every other key in
``config.json`` is preserved.

The write is atomic — a pid-suffixed temp file is rendered, flushed and
fsynced, then swapped in with ``os.replace`` — mirroring ``main.save_config``.
The file is never touched when anything is off: missing file, unreadable or
non-object JSON, a non-object ``settings`` value, or unresolvable monitors.
Console output is ASCII (cp1252 consoles).

Exit codes: 0 = config updated, already at the failsafe position, or no
config to reset; 1 = skipped/failed, with the reason printed.
"""

from __future__ import annotations

import json
import os
import sys

import win32_utils as win32

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(_SCRIPT_DIR, "config.json")


def _atomic_write_json(data: dict, path: str) -> None:
    """Write ``data`` to ``path`` atomically: temp file, then ``os.replace``.

    A crash mid-write can never leave a half-written config behind. Raises
    ``OSError`` on failure (the temp file is cleaned up either way).
    """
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
        raise


def reset_position(path: str = CONFIG_PATH) -> tuple[int, str]:
    """Return ``(exit_code, message)``; ``path`` is only written on success.

    Only ``settings.dock_side`` and ``settings.dock_device`` are rewritten;
    a missing ``settings`` object is created. A non-object ``settings`` is
    never overwritten (its data must survive).
    """
    if not os.path.exists(path):
        return 0, "No config.json - nothing to reset (a fresh config uses safe defaults)."

    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return 1, "config.json could not be read as JSON - left untouched."

    if not isinstance(data, dict):
        return 1, "config.json is not a JSON object - left untouched."

    settings = data.get("settings")
    if settings is None:
        settings = {}
        data["settings"] = settings
    if not isinstance(settings, dict):
        return 1, "settings is not an object - left untouched."

    side, device = win32.default_dock_position()
    if not device:
        return 1, "No monitors could be resolved - position left untouched."

    if settings.get("dock_side") == side and settings.get("dock_device") == device:
        return 0, f"Dock position is already the failsafe default ({side} edge, {device})."

    settings["dock_side"] = side
    settings["dock_device"] = device
    try:
        _atomic_write_json(data, path)
    except OSError:
        return 1, "Writing config.json failed - position left untouched."
    return 0, f"Dock position reset to failsafe: {side} edge of {device}."


def main() -> int:
    code, message = reset_position()
    print(message)
    return code


if __name__ == "__main__":
    sys.exit(main())