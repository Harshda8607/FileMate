"""File scanning, categorisation and collision-safe naming."""
import os
from collections import Counter
from pathlib import Path

from .config import ALL_CATEGORIES, EXT_TO_CATEGORY, IGNORED_FILES, OTHER, TEXT_EXTRACT_EXTS


def categorize(path: Path) -> str:
    return EXT_TO_CATEGORY.get(path.suffix.lower(), OTHER)


def scan_files(source: Path, recursive: bool = False):
    """Return files to process. Hidden files, symlinks and FileMate's own
    category folders are skipped, so re-running never re-processes organised files."""
    cats = set(ALL_CATEGORIES)
    found = []
    if not recursive:
        with os.scandir(source) as it:
            for e in it:
                if e.name.startswith(".") or e.name.lower() in IGNORED_FILES:
                    continue
                try:
                    if e.is_file(follow_symlinks=False):
                        found.append(Path(e.path))
                except OSError:
                    continue
    else:
        for dirpath, dirnames, filenames in os.walk(source, followlinks=False):
            at_root = Path(dirpath) == source
            dirnames[:] = [d for d in dirnames
                           if not d.startswith(".") and not (at_root and d in cats)]
            for fn in filenames:
                p = Path(dirpath, fn)
                if fn.startswith(".") or fn.lower() in IGNORED_FILES or p.is_symlink():
                    continue
                found.append(p)
    found.sort(key=lambda p: str(p).lower())
    return found


def unique_path(dest: Path) -> Path:
    """Never overwrite: 'report.pdf' -> 'report (1).pdf' -> 'report (2).pdf'."""
    if not os.path.lexists(dest):
        return dest
    n = 1
    while True:
        cand = dest.with_name(f"{dest.stem} ({n}){dest.suffix}")
        if not os.path.lexists(cand):
            return cand
        n += 1


def build_plan(source: Path, recursive: bool = False) -> dict:
    files = scan_files(source, recursive)
    counts, conflicts, seen = Counter(), 0, set()
    samples = []
    text_files = 0
    for f in files:
        cat = categorize(f)
        counts[cat] += 1
        key = (cat, f.name.lower())
        if key in seen:
            conflicts += 1
        seen.add(key)
        if f.suffix.lower() in TEXT_EXTRACT_EXTS:
            text_files += 1
        if len(samples) < 8:
            samples.append({"name": f.name, "category": cat})
    return {
        "total": len(files),
        "categories": {c: counts.get(c, 0) for c in ALL_CATEGORIES},
        "conflicts": conflicts,
        "text_files": text_files,
        "samples": samples,
    }
