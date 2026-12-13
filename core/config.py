"""Central configuration, category map and small JSON persistence helpers."""
import json
import os
import threading
from pathlib import Path

APP_NAME = "FileMate"
VERSION = "1.0.0"

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("FILEMATE_DATA_DIR", BASE_DIR / "data"))
REPORT_DIR = DATA_DIR / "reports"
MANIFEST_DIR = DATA_DIR / "manifests"
HISTORY_FILE = DATA_DIR / "history.json"
INDEX_FILE = DATA_DIR / "processed_index.json"
SETTINGS_FILE = DATA_DIR / "settings.json"
# Sandbox: FileMate writes ONLY inside this folder (default: <project>/workspace).
WORKSPACE = Path(os.environ.get("FILEMATE_WORKSPACE", BASE_DIR / "workspace"))
INBOX_DIR = WORKSPACE / "inbox"          # files added through the dashboard
ORGANIZED_DIR = WORKSPACE / "organized"  # organized COPIES, one sub-folder per run
for _d in (DATA_DIR, REPORT_DIR, MANIFEST_DIR, INBOX_DIR, ORGANIZED_DIR):
    _d.mkdir(parents=True, exist_ok=True)

CATEGORIES = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".tiff", ".tif", ".ico", ".heic"},
    "Documents": {".pdf", ".doc", ".docx", ".odt", ".rtf", ".ppt", ".pptx", ".odp", ".epub"},
    "Videos": {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v"},
    "Audio": {".mp3", ".wav", ".aac", ".flac", ".ogg", ".m4a", ".wma"},
    "Spreadsheets": {".xls", ".xlsx", ".xlsm", ".ods", ".csv", ".tsv"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".tgz", ".xz"},
    "Text Files": {".txt", ".log", ".md", ".json", ".xml", ".yml", ".yaml", ".ini"},
}
OTHER = "Other Files"
ALL_CATEGORIES = list(CATEGORIES) + [OTHER]
EXT_TO_CATEGORY = {ext: cat for cat, exts in CATEGORIES.items() for ext in exts}

TEXT_EXTRACT_EXTS = {".txt", ".log", ".csv"}
IGNORED_FILES = {"desktop.ini", "thumbs.db", ".ds_store"}

REPORT_COLUMNS = [
    "File Name", "File Extension", "Original Location", "Organized Location",
    "Extracted Email", "Transaction ID", "Mobile Number", "Date", "Processing Status",
]

DEFAULT_SETTINGS = {
    "display_only": True,     # show the organized result in the app; write NO files at all
    "recursive": False,       # also scan sub-folders
    "mask_sensitive": True,   # mask emails / phones / IDs in UI and CSV
    "max_text_mb": 10,        # max bytes scanned per text file
    "extra_roots": [],        # additional folders the app may access
}

_io_lock = threading.RLock()


def read_json(path, default):
    with _io_lock:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return default


def write_json(path, data):
    with _io_lock:
        tmp = Path(str(path) + ".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp, path)


def load_settings():
    s = dict(DEFAULT_SETTINGS)
    stored = read_json(SETTINGS_FILE, {})
    if isinstance(stored, dict):
        s.update({k: v for k, v in stored.items() if k in DEFAULT_SETTINGS})
    return s


def save_settings(s):
    write_json(SETTINGS_FILE, s)
