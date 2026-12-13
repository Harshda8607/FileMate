"""Folder-path validation. FileMate only works inside explicitly allowed roots
(your home folder by default) and never inside system directories."""
import os
from pathlib import Path

from .config import ORGANIZED_DIR, WORKSPACE, load_settings

BLOCKED_NAMES = {
    "appdata", "node_modules", "$recycle.bin", "system volume information",
    "windows", "program files", "program files (x86)", "programdata",
}
BLOCKED_POSIX = (
    "/etc", "/bin", "/sbin", "/usr", "/var", "/sys", "/proc", "/dev", "/boot",
    "/lib", "/lib64", "/root", "/opt", "/system", "/library", "/private", "/applications",
)


class PathError(ValueError):
    """Raised with a user-friendly message when a path is not acceptable."""


def _within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _system_path(p: Path) -> bool:
    low = str(p).replace("\\", "/").lower()
    if os.name == "nt":
        return any(part in {"windows", "program files", "program files (x86)", "programdata"}
                   for part in low.split("/"))
    return any(low == b or low.startswith(b + "/") for b in BLOCKED_POSIX)


def get_allowed_roots():
    candidates = [Path.home(), WORKSPACE]
    candidates += [Path(p) for p in os.environ.get("FILEMATE_ALLOWED_ROOTS", "").split(os.pathsep) if p.strip()]
    candidates += [Path(p) for p in load_settings().get("extra_roots", [])]
    roots = []
    for c in candidates:
        try:
            r = c.expanduser().resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if r.is_dir() and r not in roots:
            roots.append(r)
    return roots


def valid_root(raw: str) -> str:
    """Validate a user-supplied extra root (Settings page)."""
    try:
        p = Path(str(raw).strip().strip('"')).expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        raise PathError(f"'{raw}' does not exist.")
    if not p.is_dir():
        raise PathError(f"'{raw}' is not a folder.")
    if p == Path(p.anchor) or _system_path(p):
        raise PathError(f"'{raw}' is a system location and cannot be allowed.")
    if not os.access(p, os.R_OK | os.W_OK | os.X_OK):
        raise PathError(f"No read/write permission for '{raw}'.")
    return str(p)


def validate_folder(raw) -> Path:
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 1024 or "\0" in raw:
        raise PathError("Enter a valid folder path.")
    try:
        p = Path(raw.strip().strip('"')).expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        raise PathError("That folder does not exist or cannot be accessed.")
    if not p.is_dir():
        raise PathError("The selected path is a file. Choose a folder.")
    roots = get_allowed_roots()
    root = next((r for r in roots if _within(p, r)), None)
    if root is None:
        allowed = ", ".join(str(r) for r in roots) or "none"
        raise PathError(f"Access denied. FileMate can only work inside: {allowed}")
    if _within(p, ORGANIZED_DIR.resolve()):
        raise PathError("That folder holds FileMate's own output. Choose a different source folder.")
    if p == Path(p.anchor):
        raise PathError("A drive root cannot be organized.")
    if p == Path.home().resolve():
        raise PathError("Choose a sub-folder such as Downloads, not your whole home folder.")
    if any(part.lower() in BLOCKED_NAMES for part in p.relative_to(root).parts):
        raise PathError("System or application folders are not allowed.")
    if not os.access(p, os.R_OK | os.W_OK | os.X_OK):
        raise PathError("Permission denied. FileMate needs read and write access to this folder.")
    return p


def browse(raw: str) -> dict:
    roots = get_allowed_roots()
    if not raw:
        return {"path": "", "parent": None, "files": 0,
                "dirs": [{"name": str(r), "path": str(r)} for r in roots]}
    try:
        p = Path(raw).expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        raise PathError("Folder not found.")
    if not p.is_dir() or not any(_within(p, r) for r in roots):
        raise PathError("Access denied for this location.")
    dirs, files = [], 0
    try:
        with os.scandir(p) as it:
            for e in it:
                if e.name.startswith(".") or e.name.lower() in BLOCKED_NAMES:
                    continue
                try:
                    if e.is_dir(follow_symlinks=False):
                        dirs.append({"name": e.name, "path": e.path})
                    elif e.is_file(follow_symlinks=False):
                        files += 1
                except OSError:
                    continue
    except PermissionError:
        raise PathError("Permission denied for this folder.")
    dirs.sort(key=lambda d: d["name"].lower())
    return {"path": str(p), "parent": "" if p in roots else str(p.parent), "dirs": dirs, "files": files}
