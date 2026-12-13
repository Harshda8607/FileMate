"""Background job runner, processing history and cleanup.

SAFETY MODEL: source folders are only ever READ. Every file is copied into
<workspace>/organized/<run id>/<Category>/ inside the project, so nothing on
the rest of the computer is moved, renamed, overwritten or deleted."""
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path

from .config import (ALL_CATEGORIES, HISTORY_FILE, INDEX_FILE, MANIFEST_DIR, ORGANIZED_DIR, REPORT_DIR,
                     TEXT_EXTRACT_EXTS, load_settings, read_json, write_json)
from .extractor import T_DATE, T_EMAIL, T_MOBILE, T_TXN, extract_file, hash_file, mask_value
from .organizer import categorize, scan_files, unique_path
from .report import csv_rows, write_report

PACE = 0.015   # tiny pause per file so the live progress bar is visible on small folders
DISPLAY_LABEL = "Display only (no files written)"
_KEYS = {T_EMAIL: "emails", T_TXN: "txns", T_MOBILE: "mobiles", T_DATE: "dates"}


def _within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except (ValueError, OSError):
        return False


class Job:
    def __init__(self):
        self.lock = threading.RLock()
        self._reset()

    def _reset(self):
        self.state, self.run_id, self.source, self.output = "idle", None, "", ""
        self.total = self.processed = 0
        self.current, self.message, self.report_name = "", "", None
        self.t0, self.elapsed = None, 0.0
        self.stats = dict(scanned=0, organized=0, skipped=0, emails=0, txns=0, mobiles=0, dates=0, others=0, errors=0)
        self.file_rows, self.extractions, self.errors, self.categories = [], [], [], {}

    def is_busy(self):
        return self.state in ("scanning", "processing")

    def start(self, source: Path, settings: dict) -> bool:
        with self.lock:
            if self.is_busy():
                return False
            self._reset()
            self.state = "scanning"
            self.run_id = datetime.now().strftime("%Y%m%d-%H%M%S")
            self.source = str(source)
            self.output = str(ORGANIZED_DIR / self.run_id)
            self.t0 = time.perf_counter()
            threading.Thread(target=self._run, args=(source, dict(settings)), daemon=True).start()
            return True

    def _error(self, name, msg):
        with self.lock:
            self.stats["errors"] += 1
            if len(self.errors) < 200:
                self.errors.append({"file": name, "error": msg})

    # ------------------------------------------------------------------ worker
    def _run(self, source: Path, st: dict):
        display = bool(st.get("display_only", True))
        out_root = ORGANIZED_DIR / self.run_id
        if display:
            with self.lock:
                self.output = DISPLAY_LABEL
        used, seen_run = set(), {}

        def virtual_name(cat, name):
            p, cand, n = Path(name), name, 1
            while (cat, cand.lower()) in used:
                cand, n = f"{p.stem} ({n}){p.suffix}", n + 1
            used.add((cat, cand.lower()))
            return cand
        max_bytes = int(st["max_text_mb"]) * 1024 * 1024
        index = read_json(INDEX_FILE, {})
        new_hashes = []
        try:
            try:
                files = scan_files(source, bool(st["recursive"]))
            except PermissionError:
                raise RuntimeError("Permission denied while reading the folder.")
            with self.lock:
                self.total = len(files)
                self.stats["scanned"] = len(files)
                self.state = "processing"

            for src in files:
                with self.lock:
                    self.current = src.name
                ext, cat = src.suffix.lower(), categorize(src)
                row = {"File Name": src.name, "File Extension": ext or "(none)",
                       "Original Location": str(src), "Organized Location": "-",
                       "Processing Status": "", "category": cat,
                       "emails": [], "txns": [], "mobiles": [], "dates": []}
                dest = None            # file to read text from (source itself in display mode)
                try:
                    digest = hash_file(src)                       # read-only
                    dup_content = display and digest in seen_run  # display mode: still SHOW every file
                    if not display and digest in index:           # copy mode: same content already processed
                        row["Processing Status"] = "Skipped - already processed"
                        row["Organized Location"] = index[digest].get("location", "-")
                        with self.lock:
                            self.stats["skipped"] += 1
                    else:
                        if display:                               # virtual placement: nothing is written
                            vname = virtual_name(cat, src.name)
                            location = f"FileMate (virtual)/{cat}/{vname}"
                            dest = None if dup_content else src   # identical content: don't extract twice
                            seen_run[digest] = True
                            tag = "Organized (display only)"
                        else:                                     # copy into the project workspace
                            dest_dir = out_root / cat
                            dest_dir.mkdir(parents=True, exist_ok=True)
                            dest = unique_path(dest_dir / src.name)
                            shutil.copy2(src, dest)
                            location, vname = str(dest), dest.name
                            index[digest] = {"file": src.name, "run": self.run_id, "location": location}
                            new_hashes.append(digest)
                            tag = "Organized"
                        row["Organized Location"] = location
                        row["Processing Status"] = tag + (f" (renamed to {vname})" if vname != src.name else "")
                        if dup_content and ext in TEXT_EXTRACT_EXTS:
                            row["Processing Status"] += " | duplicate content, extraction skipped"
                        with self.lock:
                            self.stats["organized"] += 1
                            self.categories[cat] = self.categories.get(cat, 0) + 1
                except PermissionError:
                    dest = None
                    row["Processing Status"] = "Error: permission denied"
                    self._error(src.name, "Permission denied - file could not be read.")
                except OSError as e:
                    dest = None
                    row["Processing Status"] = f"Error: {e.strerror or 'file operation failed'}"
                    self._error(src.name, e.strerror or "File operation failed.")

                if dest and ext in TEXT_EXTRACT_EXTS:
                    try:
                        records, truncated = extract_file(dest, max_bytes)
                        with self.lock:
                            for rec in records:
                                key = _KEYS.get(rec["type"])
                                if key:
                                    row[key].append(rec["value"])
                                    self.stats[key] += 1
                                else:
                                    self.stats["others"] += 1
                                self.extractions.append({"file": src.name, "location": str(dest), **rec})
                        if truncated:
                            row["Processing Status"] += " | partially scanned (size limit)"
                    except (OSError, ValueError) as e:
                        row["Processing Status"] += " | extraction failed"
                        self._error(src.name, f"Could not read text: {e}")

                with self.lock:
                    self.file_rows.append(row)
                    self.processed += 1
                time.sleep(PACE)

            report = write_report(csv_rows(self.file_rows, bool(load_settings()["mask_sensitive"])), self.run_id)
            if not display:
                write_json(INDEX_FILE, index)
            if new_hashes:
                write_json(MANIFEST_DIR / f"{self.run_id}.json", {"hashes": new_hashes})
            with self.lock:
                s = self.stats
                self.elapsed = time.perf_counter() - self.t0
                self.report_name = report
                self.state = "completed"
                self.message = ("No files found in that folder." if not files else
                                f"Organized {s['organized']} of {len(files)} files"
                                + (f" ({s['skipped']} already processed)." if s["skipped"] else "."))
                self.current = ""
            self._save_history(source)
        except Exception as e:                      # noqa: BLE001 - surface any failure to the UI
            with self.lock:
                self.elapsed = time.perf_counter() - self.t0
                self.state, self.message = "failed", str(e) or "Processing failed."
                self.errors.append({"file": "-", "error": self.message})
                self.stats["errors"] += 1
            if not display:
                write_json(INDEX_FILE, index)

    def _save_history(self, source):
        s = self.stats
        entry = {"id": self.run_id, "time": datetime.now().isoformat(timespec="seconds"),
                 "source": str(source), "output": self.output, "scanned": s["scanned"],
                 "organized": s["organized"], "skipped": s["skipped"], "emails": s["emails"],
                 "txns": s["txns"], "mobiles": s["mobiles"], "dates": s["dates"], "errors": s["errors"],
                 "duration": round(self.elapsed, 2), "report": self.report_name,
                 "display_only": self.output == DISPLAY_LABEL,
                 "removable": s["organized"] > 0 and self.output != DISPLAY_LABEL, "removed": False}
        hist = read_json(HISTORY_FILE, [])
        hist.append(entry)
        write_json(HISTORY_FILE, hist[-200:])

    # ---------------------------------------------------------------- readers
    def snapshot(self):
        with self.lock:
            busy = self.is_busy()
            el = (time.perf_counter() - self.t0) if busy and self.t0 else self.elapsed
            pct = int(self.processed * 100 / self.total) if self.total else (100 if self.state == "completed" else 0)
            return {"state": self.state, "run_id": self.run_id, "source": self.source, "output": self.output,
                    "total": self.total, "processed": self.processed, "percent": pct,
                    "display_only": self.output == DISPLAY_LABEL, "current": self.current, "message": self.message, "elapsed": round(el, 2),
                    "stats": dict(self.stats), "errors": list(self.errors[:50]),
                    "report": self.report_name,
                    "has_report": (REPORT_DIR / "master_report.csv").exists()}

    def results(self, mask=True):
        with self.lock:
            files = []
            for r in reversed(self.file_rows[-300:]):
                files.append({k: r[k] for k in ("File Name", "File Extension", "Original Location",
                                                "Organized Location", "Processing Status", "category")})
            ext = [{"file": e["file"], "type": e["type"], "line": e["line"],
                    "value": mask_value(e["type"], e["value"]) if mask else e["value"]}
                   for e in self.extractions[:5000]]
            cats = {c: self.categories.get(c, 0) for c in ALL_CATEGORIES}
            return {"files": files, "extractions": ext, "categories": cats, "masked": mask,
                    "extraction_total": len(self.extractions), "output": self.output,
                    "display_only": self.output == DISPLAY_LABEL}


job = Job()


def load_history():
    return list(reversed(read_json(HISTORY_FILE, [])))


def remove_run_output(run_id: str):
    """Delete FileMate's OWN organized copies for one run. Your original files are never touched."""
    if job.is_busy():
        raise RuntimeError("Wait for the current run to finish first.")
    hist = read_json(HISTORY_FILE, [])
    entry = next((h for h in hist if h["id"] == run_id), None)
    if not entry or entry.get("removed"):
        raise RuntimeError("These copies were already removed.")
    out = ORGANIZED_DIR / run_id
    if out.is_dir() and _within(out, ORGANIZED_DIR) and out.resolve() != ORGANIZED_DIR.resolve():
        shutil.rmtree(out)
    manifest = read_json(MANIFEST_DIR / f"{run_id}.json", {})
    index = read_json(INDEX_FILE, {})
    for h in manifest.get("hashes", []):
        index.pop(h, None)            # lets these files be processed again later
    write_json(INDEX_FILE, index)
    entry["removed"] = True
    write_json(HISTORY_FILE, hist)
    return {"removed": True}
