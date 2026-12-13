"""End-to-end test of the safe sandbox: python tests/test_smoke.py"""
import hashlib, io, json, os, subprocess, sys, tempfile, time
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ["FILEMATE_DATA_DIR"] = str(tmp / "data")
os.environ["FILEMATE_WORKSPACE"] = str(tmp / "ws")
os.environ["FILEMATE_ALLOWED_ROOTS"] = str(tmp / "work")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app as fm  # noqa: E402

work = tmp / "work" / "Downloads"
work.mkdir(parents=True)
(work / "a.txt").write_text("Contact john.doe@example.com or call +91 98765 43210.\nTXN12345678 paid on 12/12/2026, Rs. 1,500.50")
(work / "b.log").write_text("Transaction ID: AB1234567 on 2026-03-05 by john.doe@example.com")
(work / "c.csv").write_text("name,email\nAmit,amit@test.in\n")
(work / "pic.jpg").write_bytes(b"\xff\xd8")
(work / "song.mp3").write_bytes(b"ID3")
(work / "weird.xyz").write_bytes(b"data")
(work / "Images").mkdir(); (work / "Images" / "pic.jpg").write_bytes(b"old")   # same name, different content


def snapshot(folder):
    return {str(p.relative_to(folder)): hashlib.md5(p.read_bytes()).hexdigest() for p in folder.rglob("*") if p.is_file()}


before = snapshot(work)
H = {"X-FileMate": "1"}
c = fm.app.test_client()


def run(path):
    assert c.post("/api/start", json={"path": str(path), "confirm": True}, headers=H).status_code == 200
    while c.get("/api/status").get_json()["state"] in ("scanning", "processing"):
        time.sleep(0.1)
    return c.get("/api/status").get_json()


assert c.get("/").status_code == 200
assert c.post("/api/preview", json={"path": "/etc"}, headers=H).status_code == 400
assert c.post("/api/preview", json={"path": str(work)}).status_code == 403            # missing header
plan = c.post("/api/preview", json={"path": str(work)}, headers=H).get_json()
assert plan["total"] == 6 and plan["text_files"] == 3, plan
assert c.post("/api/start", json={"path": str(work)}, headers=H).status_code == 400   # needs confirm

# ---- DEFAULT MODE: display only -> absolutely nothing is written/copied/moved ----
assert c.get("/api/settings").get_json()["display_only"] is True
d = run(work)
assert d["state"] == "completed" and d["display_only"] and d["stats"]["organized"] == 6, d
assert d["stats"]["emails"] == 3 and d["stats"]["txns"] == 2, d["stats"]
assert snapshot(work) == before, "ORIGINAL FILES WERE CHANGED!"
assert not any((tmp / "ws" / "organized").iterdir()), "display mode must not write copies"
rows = c.get("/api/results").get_json()["files"]
assert all(f["Organized Location"].startswith("FileMate (virtual)/") for f in rows), rows[:2]
d2 = run(work)                                         # viewing again gives the same result
assert d2["stats"]["organized"] == 6 and d2["stats"]["skipped"] == 0
assert not any((tmp / "ws" / "organized").iterdir())
assert c.get("/api/download/latest").status_code == 200
# ---- OPTIONAL MODE: copies, still only inside the project workspace ----
assert c.post("/api/settings", json={"display_only": False}, headers=H).status_code == 200
st = run(work)
print(st["stats"], st["message"])
assert st["state"] == "completed" and st["stats"]["organized"] == 6 and st["stats"]["errors"] == 0
assert st["stats"]["emails"] == 3 and st["stats"]["txns"] == 2, st["stats"]
assert snapshot(work) == before, "ORIGINAL FILES WERE CHANGED!"                       # the key guarantee
out = Path(st["output"])
assert out.parent == tmp / "ws" / "organized"
assert (out / "Images" / "pic.jpg").exists() and (out / "Text Files" / "a.txt").exists() and (out / "Other Files" / "weird.xyz").exists()
res = c.get("/api/results").get_json()
assert all("john.doe" not in e["value"] for e in res["extractions"])                   # masked
assert "File Name" in c.get("/api/download/latest").data.decode("utf-8-sig").splitlines()[0]

# re-run: same content is skipped, no duplicate records, nothing new copied
st2 = run(work)
assert st2["stats"]["organized"] == 0 and st2["stats"]["skipped"] == 6 and st2["stats"]["emails"] == 0, st2["stats"]
assert snapshot(work) == before

# remove this run's copies -> workspace cleaned, originals still intact, files can be processed again
rid = [h for h in c.get("/api/history").get_json() if h["organized"] == 6][0]["id"]
assert c.post(f"/api/history/{rid}/remove", headers=H).status_code == 200
assert not out.exists() and snapshot(work) == before
assert run(work)["stats"]["organized"] == 6

# selecting FileMate's own output as a source is refused
assert c.post("/api/preview", json={"path": str(tmp / "ws" / "organized")}, headers=H).status_code == 400

# add content: upload + write text land in workspace/inbox only
r = c.post("/api/upload", data={"files": [(io.BytesIO(b"hi a@b.com"), "../evil/up.txt"), (io.BytesIO(b"x"), "up.txt"), (io.BytesIO(b"\xff"), "p.png")]},
           headers=H, content_type="multipart/form-data").get_json()
inbox = tmp / "ws" / "inbox"
assert r["added"] == 3 and Path(r["path"]) == inbox and (inbox / "up.txt").exists() and (inbox / "up (1).txt").exists(), r
assert not (tmp / "ws" / "evil").exists() and not (tmp / "evil").exists()
assert c.post("/api/upload", headers=H, data={}, content_type="multipart/form-data").status_code == 400
t = c.post("/api/add-text", json={"name": "pay", "content": "TXN55555555 call 9876543210"}, headers=H).get_json()
assert t["names"] == ["pay.txt"] and t["count"] == 4, t
assert c.post("/api/add-text", json={"content": " "}, headers=H).status_code == 400
st = run(inbox)
assert st["stats"]["organized"] == 4 and st["stats"]["txns"] == 1, st["stats"]
assert (inbox / "pay.txt").exists()                                                    # inbox originals untouched too

# restore tool for files moved by the OLD v1.0 (dry-run first, then --apply)
old = tmp / "old"; (old / "Images").mkdir(parents=True)
(old / "Images" / "x.jpg").write_bytes(b"1")
mf = tmp / "manifests"; mf.mkdir()
(mf / "20260101-000000.json").write_text(json.dumps({"source": str(old), "moves": [{"from": str(old / "x.jpg"), "to": str(old / "Images" / "x.jpg")}]}))
tool = [sys.executable, str(ROOT / "tools" / "restore_previous_moves.py"), str(mf)]
subprocess.run(tool, check=True, capture_output=True); assert not (old / "x.jpg").exists()   # dry-run changes nothing
subprocess.run(tool + ["--apply"], check=True, capture_output=True); assert (old / "x.jpg").exists()
print("ALL TESTS PASSED")
