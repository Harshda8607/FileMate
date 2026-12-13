#!/usr/bin/env python3
"""Put back files that an EARLIER version of FileMate (v1.0) moved on your computer.

v1.0 saved a list of every move in <old FileMate folder>/data/manifests/*.json.
This tool reads those lists and moves each file back to where it came from.

  Preview only (changes nothing):  python tools/restore_previous_moves.py "C:\\path\\to\\old\\FileMate\\data\\manifests"
  Really restore:                  python tools/restore_previous_moves.py "C:\\path\\to\\old\\FileMate\\data\\manifests" --apply

Files are never overwritten: if the original name is taken again, '(1)' is added.
"""
import argparse
import json
import shutil
import sys
from pathlib import Path


def within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except (ValueError, OSError):
        return False


def unique(p: Path) -> Path:
    if not p.exists():
        return p
    n = 1
    while True:
        c = p.with_name(f"{p.stem} ({n}){p.suffix}")
        if not c.exists():
            return c
        n += 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("manifests", help="old FileMate data/manifests folder (or one .json file)")
    ap.add_argument("--apply", action="store_true", help="actually move files back (default is preview only)")
    a = ap.parse_args()
    target = Path(a.manifests)
    files = sorted(target.glob("*.json")) if target.is_dir() else [target]
    if not files:
        sys.exit("No manifest files found there.")
    restored = skipped = 0
    for mf in files:
        try:
            data = json.loads(mf.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print(f"! cannot read {mf.name}"); continue
        source = Path(data.get("source", ""))
        for m in reversed(data.get("moves", [])):
            cur, orig = Path(m["to"]), Path(m["from"])
            if not cur.is_file() or not (within(cur, source) and within(orig, source)):
                skipped += 1; continue          # already restored, missing, or outside the original folder
            dest = unique(orig)
            print(f"{'MOVE' if a.apply else 'would move'}: {cur}  ->  {dest}")
            if a.apply:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(cur), str(dest))
            restored += 1
    print(f"\n{'Restored' if a.apply else 'Would restore'} {restored} file(s); skipped {skipped}.")
    if not a.apply and restored:
        print("Run again with --apply to do it.")


if __name__ == "__main__":
    main()
