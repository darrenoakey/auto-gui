"""
State manager for auto-gui.
Handles JSON state file management for process metadata and icon state.
"""
import json
import os
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Optional

from changes import note

_PROCESS_FIELDS = ("port", "is_html", "visible", "is_dead", "protocol")
_ICON_FIELDS = ("icon_path", "icon_status", "description")
_WEBSITE_FIELDS = ("url", "visible")


def get_project_root() -> Path:
    """Returns the absolute path to the auto-gui project directory."""
    return Path(__file__).parent.parent.absolute()


def get_state_path() -> Path:
    """Returns the path to the state file."""
    return get_project_root() / "local" / "state.json"


def get_icons_dir() -> Path:
    """Returns the path to the icons directory."""
    icons_dir = get_project_root() / "local" / "icons"
    icons_dir.mkdir(parents=True, exist_ok=True)
    return icons_dir


class StateError(Exception):
    """Raised when state file operations fail."""


def _load_state_file() -> dict:
    """Reads the state file from disk or returns default structure.

    Raises:
        StateError: If the file exists but cannot be read (permissions, corruption).
    """
    state_path = get_state_path()
    default_state = {"processes": {}, "websites": {}, "last_scan": None}

    if not state_path.exists():
        return default_state

    try:
        with open(state_path, "r") as f:
            data = json.load(f)
            if "processes" not in data:
                data["processes"] = {}
            if "websites" not in data:
                data["websites"] = {}
            if "last_scan" not in data:
                data["last_scan"] = None
            return data
    except PermissionError as e:
        raise StateError(
            f"Permission denied reading state file: {state_path}. "
            f"This may be a macOS sandbox issue. Try restarting with 'auto -q restart auto-gui'. "
            f"Original error: {e}"
        ) from e
    except json.JSONDecodeError as e:
        raise StateError(
            f"State file corrupted (invalid JSON): {state_path}. "
            f"Preserve the file and recover it from a verified backup. Original error: {e}"
        ) from e
    except OSError as e:
        raise StateError(
            f"Cannot read state file: {state_path}. Original error: {e}"
        ) from e


def _save_state_file(state_data: dict) -> None:
    """Publish a complete state file after it has been written to disk."""
    state_path = get_state_path()
    state_path.parent.mkdir(parents=True, exist_ok=True)
    staged = NamedTemporaryFile(mode="w", encoding="utf-8", dir=state_path.parent, prefix=".state-", delete=False)
    staged_path = Path(staged.name)
    try:
        with staged:
            json.dump(state_data, staged, indent=2)
            staged.flush()
            os.fsync(staged.fileno())
        os.replace(staged_path, state_path)
    finally:
        staged_path.unlink(missing_ok=True)


def load_state() -> dict:
    """Loads the complete state."""
    return _load_state_file()


def save_state(state: dict) -> None:
    """Saves the complete state."""
    _save_state_file(state)


def get_process(name: str) -> Optional[dict]:
    """Returns process state by name or None if not found."""
    state = load_state()
    return state["processes"].get(name)


def _types_for(before: dict, after: dict, groups: tuple[tuple[str, tuple[str, ...]], ...]) -> list[str]:
    """Change types whose fields differ. Empty means the dashboard did not move."""
    types = []
    for change_type, fields in groups:
        if any(before.get(field) != after.get(field) for field in fields):
            types.append(change_type)
    return types


def _note_each(types: list[str], name: str) -> None:
    for change_type in types:
        note(change_type, name=name)


def update_process(
    name: str,
    port: Optional[int] = None,
    is_html: Optional[bool] = None,
    visible: Optional[bool] = None,
    icon_path: Optional[str] = None,
    icon_status: Optional[str] = None,
    workdir: Optional[str] = None,
    description: Optional[str] = None,
    is_dead: Optional[bool] = None,
    protocol: Optional[str] = None,
) -> dict:
    """
    Updates or creates a process entry.
    Returns the updated process dict.
    """
    state = load_state()
    is_new = name not in state["processes"]

    if is_new:
        state["processes"][name] = {
            "name": name,
            "port": None,
            "is_html": False,
            "visible": True,
            "icon_path": None,
            "icon_status": "pending",
            "last_seen": None,
            "workdir": None,
            "description": None,
            "is_dead": False,
            "protocol": "http",
        }

    process = state["processes"][name]
    before = {field: process.get(field) for field in _PROCESS_FIELDS + _ICON_FIELDS}
    previous_workdir = process.get("workdir")

    if port is not None:
        process["port"] = port
    if is_html is not None:
        process["is_html"] = is_html
    if visible is not None:
        process["visible"] = visible
    if icon_path is not None:
        process["icon_path"] = icon_path
    if icon_status is not None:
        process["icon_status"] = icon_status
    if workdir is not None:
        process["workdir"] = workdir
    if description is not None:
        process["description"] = description
    if is_dead is not None:
        process["is_dead"] = is_dead
    if protocol is not None:
        process["protocol"] = protocol

    types = _types_for(
        before,
        process,
        (("processes", _PROCESS_FIELDS), ("icons", _ICON_FIELDS)),
    )
    if is_new and "processes" not in types:
        types.insert(0, "processes")
    workdir_changed = workdir is not None and previous_workdir != process.get("workdir")
    if not types and not workdir_changed and not is_new:
        return process

    process["last_seen"] = datetime.now().isoformat()

    save_state(state)
    _note_each(types, name)
    return process


def mark_process_invisible(name: str) -> None:
    """Marks a process as invisible (removed from auto entirely)."""
    state = load_state()
    process = state["processes"].get(name)
    if process is None or process.get("visible") is False:
        return
    process["visible"] = False
    save_state(state)
    note("processes", name=name)


def mark_process_dead(name: str) -> None:
    """Marks a process as dead (registered in auto but not running)."""
    state = load_state()
    process = state["processes"].get(name)
    if process is None or process.get("is_dead") is True:
        return
    process["is_dead"] = True
    save_state(state)
    note("processes", name=name)


def get_visible_html_processes() -> list[dict]:
    """Returns list of visible processes that serve HTML."""
    state = load_state()
    return [
        p for p in state["processes"].values()
        if p.get("visible", True) and p.get("is_html", False)
    ]


def update_last_scan() -> None:
    """Updates the last_scan timestamp."""
    state = load_state()
    state["last_scan"] = datetime.now().isoformat()
    save_state(state)


def get_last_scan() -> Optional[str]:
    """Returns the last scan timestamp or None."""
    state = load_state()
    return state.get("last_scan")


def add_website(name: str, url: str, loopback_only: bool = False) -> dict:
    """
    Adds a manual website entry.
    A loopback_only entry is listed and proxied only for clients on this machine.
    Returns the website dict.
    """
    state = load_state()
    state["websites"][name] = {
        "name": name,
        "url": url,
        "is_html": True,
        "visible": True,
        "icon_path": None,
        "icon_status": "pending",
        "is_website": True,
    }
    if loopback_only:
        state["websites"][name]["loopback_only"] = True
    save_state(state)
    note("websites", name=name)
    return state["websites"][name]


def remove_website(name: str) -> bool:
    """
    Removes a manual website entry.
    Returns True if removed, False if not found.
    """
    state = load_state()
    if name in state["websites"]:
        del state["websites"][name]
        save_state(state)
        note("websites", name=name)
        return True
    return False


def get_website(name: str) -> Optional[dict]:
    """Returns website by name or None if not found."""
    state = load_state()
    return state.get("websites", {}).get(name)


def update_website(
    name: str,
    url: Optional[str] = None,
    visible: Optional[bool] = None,
    icon_path: Optional[str] = None,
    icon_status: Optional[str] = None,
    description: Optional[str] = None,
) -> None:
    """Updates a website entry with provided values."""
    state = load_state()
    if name not in state["websites"]:
        return

    website = state["websites"][name]
    before = {field: website.get(field) for field in _WEBSITE_FIELDS + _ICON_FIELDS}
    if url is not None:
        website["url"] = url
    if visible is not None:
        website["visible"] = visible
    if icon_path is not None:
        website["icon_path"] = icon_path
    if icon_status is not None:
        website["icon_status"] = icon_status
    if description is not None:
        website["description"] = description

    types = _types_for(
        before,
        website,
        (("websites", _WEBSITE_FIELDS), ("icons", _ICON_FIELDS)),
    )
    if not types:
        return

    save_state(state)
    _note_each(types, name)


def list_websites() -> list[dict]:
    """Returns list of all websites."""
    state = load_state()
    return list(state.get("websites", {}).values())


def get_all_visible_items() -> list[dict]:
    """Returns list of all visible items (processes and websites), sorted alphabetically."""
    state = load_state()
    items = []

    # Add visible HTML processes
    for p in state["processes"].values():
        if p.get("visible", True) and p.get("is_html", False):
            items.append(p)

    # Add visible websites
    for w in state.get("websites", {}).values():
        if w.get("visible", True):
            items.append(w)

    # Sort alphabetically by name
    items.sort(key=lambda x: x.get("name", "").lower())

    return items
