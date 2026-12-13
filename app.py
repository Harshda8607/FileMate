"""FileMate - Automated File Organization & Text Intelligence (Flask backend).

Safe sandbox: source folders are only read. All output is written inside ./workspace."""
import os
import re
from pathlib import Path
import threading
import webbrowser

from flask import Flask, jsonify, render_template, request, send_from_directory
from werkzeug.exceptions import HTTPException

from core import config
from core.config import ALL_CATEGORIES, INBOX_DIR, ORGANIZED_DIR, REPORT_DIR, WORKSPACE, load_settings, save_settings
from core.engine import job, load_history, remove_run_output
from core.organizer import build_plan, unique_path
from core.security import PathError, browse, get_allowed_roots, valid_root, validate_folder

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 500 * 1024 * 1024   # uploads; JSON bodies are tiny anyway
HOST, PORT = "127.0.0.1", 5000
INBOX = INBOX_DIR   # inside the project workspace
_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}


def clean_name(raw):
    """Safe file name: no folders, no control/illegal characters, never hidden."""
    name = os.path.basename(str(raw or "").replace("\\", "/"))
    name = re.sub(r'[\x00-\x1f<>:"|?*]', "_", name).strip(" .")[:150]
    if not name:
        return "file"
    if Path(name).stem.upper() in _RESERVED:
        name = "_" + name
    return name


def inbox_info():
    INBOX.mkdir(parents=True, exist_ok=True)
    count = sum(1 for e in INBOX.iterdir() if e.is_file())
    return {"path": str(INBOX), "count": count}


def err(message, code=400):
    return jsonify({"error": message}), code


@app.before_request
def guard():
    """Local-only protection: block DNS-rebinding and cross-site form posts."""
    if request.host.split(":")[0] not in ("127.0.0.1", "localhost"):
        return err("Forbidden host.", 403)
    if request.method == "POST" and request.headers.get("X-FileMate") != "1":
        return err("Forbidden request.", 403)


@app.after_request
def headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.errorhandler(HTTPException)
def http_error(e):
    return err(e.description, e.code)


@app.get("/")
def index():
    return render_template("index.html", app_name=config.APP_NAME, version=config.VERSION)


@app.get("/api/config")
def api_config():
    return jsonify({"version": config.VERSION, "categories": ALL_CATEGORIES,
                    "roots": [str(r) for r in get_allowed_roots()], "settings": load_settings(),
                    "workspace": str(WORKSPACE)})


@app.get("/api/inbox")
def api_inbox():
    return jsonify(inbox_info())


@app.post("/api/upload")
def api_upload():
    """Add files from the browser into workspace/inbox (never overwrites)."""
    if job.is_busy():
        return err("Wait for the current run to finish before adding files.", 409)
    files = [f for f in request.files.getlist("files") if f and f.filename]
    if not files:
        return err("Choose at least one file to add.")
    if len(files) > 200:
        return err("Add up to 200 files at a time.")
    try:
        INBOX.mkdir(parents=True, exist_ok=True)
        saved = []
        for f in files:
            dest = unique_path(INBOX / clean_name(f.filename))
            f.save(dest)
            saved.append(dest.name)
    except OSError as e:
        return err(f"Could not save files: {e.strerror or 'file error'}", 500)
    return jsonify({"added": len(saved), "names": saved[:20], **inbox_info()})


@app.post("/api/add-text")
def api_add_text():
    """Create a .txt/.log/.csv file in the Inbox from text typed in the dashboard."""
    if job.is_busy():
        return err("Wait for the current run to finish before adding files.", 409)
    data = request.get_json(silent=True) or {}
    content = data.get("content")
    if not isinstance(content, str) or not content.strip():
        return err("Type or paste some content first.")
    if len(content.encode("utf-8")) > 1024 * 1024:
        return err("Text is too large (limit 1 MB).")
    name = clean_name(data.get("name") or "note")
    if Path(name).suffix.lower() not in {".txt", ".log", ".csv"}:
        name += ".txt"
    try:
        INBOX.mkdir(parents=True, exist_ok=True)
        dest = unique_path(INBOX / name)
        dest.write_text(content, encoding="utf-8")
    except OSError as e:
        return err(f"Could not save file: {e.strerror or 'file error'}", 500)
    return jsonify({"added": 1, "names": [dest.name], **inbox_info()})


@app.get("/api/browse")
def api_browse():
    try:
        return jsonify(browse(request.args.get("path", "")))
    except PathError as e:
        return err(str(e), 400)


@app.post("/api/preview")
def api_preview():
    data = request.get_json(silent=True) or {}
    try:
        folder = validate_folder(data.get("path"))
        plan = build_plan(folder, bool(load_settings()["recursive"]))
    except PathError as e:
        return err(str(e))
    except PermissionError:
        return err("Permission denied while scanning this folder.", 403)
    plan.update(path=str(folder), output=str(ORGANIZED_DIR), recursive=bool(load_settings()["recursive"]),
                display_only=bool(load_settings()["display_only"]))
    return jsonify(plan)


@app.post("/api/start")
def api_start():
    data = request.get_json(silent=True) or {}
    if data.get("confirm") is not True:
        return err("Confirm the file operation before starting.")
    try:
        folder = validate_folder(data.get("path"))
    except PathError as e:
        return err(str(e))
    if not job.start(folder, load_settings()):
        return err("An automation run is already in progress.", 409)
    return jsonify({"started": True, "run_id": job.run_id})


@app.get("/api/status")
def api_status():
    return jsonify(job.snapshot())


@app.get("/api/results")
def api_results():
    return jsonify(job.results(mask=bool(load_settings()["mask_sensitive"])))


@app.get("/api/history")
def api_history():
    return jsonify(load_history())


@app.post("/api/history/<run_id>/remove")
def api_remove(run_id):
    if not re.fullmatch(r"\d{8}-\d{6}", run_id):
        return err("Invalid run id.")
    try:
        return jsonify(remove_run_output(run_id))
    except RuntimeError as e:
        return err(str(e), 409)


@app.get("/api/reports")
def api_reports():
    items = []
    for p in sorted(REPORT_DIR.glob("master_report_*.csv"), reverse=True):
        st = p.stat()
        items.append({"name": p.name, "size": st.st_size, "modified": st.st_mtime})
    return jsonify({"reports": items, "has_latest": (REPORT_DIR / "master_report.csv").exists()})


@app.get("/api/download/<name>")
def api_download(name):
    if name == "latest":
        name = "master_report.csv"
    if not re.fullmatch(r"master_report(?:_\d{8}-\d{6})?\.csv", name) or not (REPORT_DIR / name).is_file():
        return err("Report not found.", 404)
    return send_from_directory(REPORT_DIR, name, as_attachment=True, download_name=name)


@app.get("/api/settings")
def api_settings_get():
    return jsonify(load_settings())


@app.post("/api/settings")
def api_settings_set():
    data = request.get_json(silent=True) or {}
    s = load_settings()
    try:
        for k in ("display_only", "recursive", "mask_sensitive"):
            if k in data:
                s[k] = bool(data[k])
        if "max_text_mb" in data:
            s["max_text_mb"] = max(1, min(100, int(data["max_text_mb"])))
        if "extra_roots" in data:
            roots = data["extra_roots"]
            if not isinstance(roots, list) or len(roots) > 10:
                return err("Provide up to 10 folder paths.")
            s["extra_roots"] = [valid_root(r) for r in roots if str(r).strip()]
    except (PathError, ValueError) as e:
        return err(str(e))
    save_settings(s)
    return jsonify({"settings": s, "roots": [str(r) for r in get_allowed_roots()]})


if __name__ == "__main__":
    print(f"FileMate is running -> http://{HOST}:{PORT}  (press Ctrl+C to stop)")
    if os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        threading.Timer(1.0, lambda: webbrowser.open(f"http://{HOST}:{PORT}")).start()
    app.run(host=HOST, port=PORT, debug=False, threaded=True)
