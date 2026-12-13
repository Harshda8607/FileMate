# FileMate – Automated File Organization & Text Intelligence

A Flask web dashboard (runs on `http://127.0.0.1:5000`) that sorts files into category folders,
extracts emails, transaction IDs, mobile numbers, dates and other identifiers from TXT / LOG / CSV
files with regular expressions, and writes a master CSV report. The terminal is only used to start it.

## Setup
```bash
python -m venv venv
venv\Scripts\activate          # Windows      (macOS/Linux: source venv/bin/activate)
pip install -r requirements.txt
python app.py
```
The dashboard opens in your browser automatically. If not, go to http://127.0.0.1:5000.

## How to use
1. Add files: use **Add content** on the dashboard (drag & drop, or write text). They are saved in `workspace/inbox`
   inside this project. Or type / browse to any folder on your computer to **read** from it.
2. Press **Start Automation** → review the plan → tick the confirmation box → **Show organized view**.
3. Watch the live progress bar, statistics and tables. Download the **Master CSV** when finished.
4. The organized view appears in the dashboard and the master CSV. If you switch off "Display only" in Settings,
   copies are saved in `workspace/organized/<run-id>/<Category>/` (inside the project only).

## Project structure
```
app.py                 Flask routes (JSON API + page)
core/config.py         categories, settings, JSON helpers
core/security.py       folder validation (allowed roots, blocked system paths)
core/organizer.py      scanning, categorising, duplicate-safe naming
core/extractor.py      regex extraction, hashing, masking
core/report.py         master CSV with pandas + csv
core/engine.py         background job, history, undo
templates/ static/     HTML5 + CSS3 + JavaScript dashboard
tests/test_smoke.py    end-to-end test (python tests/test_smoke.py)
data/                  history.json, reports/ (created automatically)
workspace/             inbox/ and organized/ (the only place FileMate writes files)
tools/                 restore_previous_moves.py (undo for v1.0)
```

## Safety design: your laptop's files are never changed
- **Display only by default.** FileMate reads your files and *shows* how they would be organized inside the dashboard.
  No file is moved, copied, renamed or deleted, and nothing is written outside this project.
  (Optional: Settings → turn off "Display only" to also save copies inside `workspace/organized/`.)
- **Read-only sources.** Files in your folders are only read and copied. They are never moved, renamed,
  overwritten or deleted. All output is written inside the project's `workspace/` folder.
- **Confirmation step** with a full preview before anything is copied.
- **Restricted access.** Only your home folder (plus the workspace and folders you add in Settings) can be read.
  Drive roots, your whole home folder, `AppData`, `Windows`, `Program Files`, `/etc`, `/usr` etc. are refused.
  Symlinks and hidden files are skipped.
- **Privacy.** Emails, phones, transaction IDs and PAN numbers are masked in the dashboard and CSV by default
  (Settings → Mask sensitive data). History stores counts only, never extracted values.
- **No duplicate records.** Values are de-duplicated per file; files with identical content (SHA-256) are
  never processed twice, so re-running a folder adds nothing new.
- **Local-only server.** Binds to 127.0.0.1, rejects foreign Host headers and requests without the app header.
- CSV cells starting with `= + - @` are prefixed with `'` to prevent spreadsheet formula injection.

## Fixing changes made by the earlier version (v1.0)
v1.0 moved files into category folders (Images, Documents…) inside the folder you selected.
To put them back, run the restore tool (preview first, then apply):
```
python tools/restore_previous_moves.py "<old FileMate folder>\data\manifests"
python tools/restore_previous_moves.py "<old FileMate folder>\data\manifests" --apply
```

## Extracted data
Email · Transaction ID (TXN/TRX/UTR/TID…, "Transaction ID: …") · Mobile (Indian +91 and international)
· Dates (2026-12-12, 12/12/2026, 12 Dec 2026, December 12, 2026 → normalised to ISO)
· plus Order/Invoice IDs, Amounts, IP addresses, URLs and PAN numbers.

## Environment variables (optional)
`FILEMATE_WORKSPACE` where copies are written (default `./workspace`) · `FILEMATE_ALLOWED_ROOTS` extra allowed folders (path-separator list) · `FILEMATE_DATA_DIR` data location.
