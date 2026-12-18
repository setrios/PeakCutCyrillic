"""Review: every clip is New until the person keeps it (Approved), in the Review feed or on its form. Clips made before
Review existed are New. Only its owner can change it. Runs against the code directly, with its own empty data folder."""
import os, sys, tempfile
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-review-"); os.environ["DATABASE_URL"] = ""
sys.path.insert(0, ".")
from pathlib import Path   # noqa: E402
from studio import account, auth, ctx, db, jobs, trash   # noqa: E402
db.init()
fails = []


def check(n, ok, x=""):
    print(("PASS " if ok else "FAIL ") + n + (f"  {x}" if x and not ok else "")); ok or fails.append(n)


def video(n=2):
    j = jobs.create({"type": "file", "path": "", "name": "v.mp4"}, {}, enqueue=False)
    d = Path(j["dir"]); (d / "clips").mkdir(parents=True, exist_ok=True)
    for i in range(n):
        cid = f"clip{i + 1:02d}"
        for ext in ("mp4", "jpg"):
            (d / "clips" / f"{cid}.{ext}").write_bytes(b"x" * 100)
        j["clips"].append({"id": cid, "status": "done", "file": f"{cid}.mp4", "cover": f"{cid}.jpg", "title": "t", "start": 0, "end": 10})
    j.update(status="done"); jobs.save(j)
    return j


def flags(jid):
    return [c["review"] for c in jobs.public(jobs.get(jid))["clips"]]


u, _ = auth._create("review@example.com", "R", password_hash="x")
o, _ = auth._create("other2@example.com", "O", password_hash="x")
with ctx.as_user(u.id):
    j = video()
    check("clips made before Review are New", flags(j["id"]) == ["new", "new"])
    check("a clip can be marked Approved", jobs.set_review(j["id"], "clip01", "approved") and flags(j["id"]) == ["approved", "new"])
    check("...and New again", jobs.set_review(j["id"], "clip01", "new") and flags(j["id"]) == ["new", "new"])
    check("nothing else is accepted", not jobs.set_review(j["id"], "clip01", "maybe") and not jobs.set_review(j["id"], "nope", "approved"))
    jobs.set_review(j["id"], "clip02", "approved")
    jobs._jobs.clear(); jobs._by_user.clear(); jobs.load_user(u.id)
    check("the flag is kept after a restart", flags(j["id"]) == ["new", "approved"])
    account.delete_clip(j["id"], "clip02"); trash.restore("clip", j["id"], "clip02")
    check("a clip back from the Trash keeps its flag", flags(j["id"]) == ["new", "approved"])
with ctx.as_user(o.id):
    check("someone else can't change it", not jobs.set_review(j["id"], "clip01", "approved"))
with ctx.as_user(u.id):
    check("...and it stayed as it was", flags(j["id"]) == ["new", "approved"])
    # a copy is a new clip: New, whatever the one it was copied from is
    real = jobs.request_render
    jobs.request_render = lambda *a, **k: None
    try:
        jobs.copy_clip(j["id"], "clip02", {})
    finally:
        jobs.request_render = real
    cp = next(c for c in jobs.get(j["id"])["clips"] if c["id"] == "clip02-2")
    check("a copy of an approved clip starts New", jobs.review_state(cp) == "new")
    cp["status"] = "done"; account.delete_clip(j["id"], "clip02-2")
    jobs.request_render = lambda *a, **k: None
    try:
        jobs.copy_clip(j["id"], "clip02", {})
    finally:
        jobs.request_render = real
    ids = [c["id"] for c in jobs.get(j["id"])["clips"]]
    check("a new copy never takes the name of a copy in the Trash", "clip02-3" in ids and "clip02-2" not in ids, str(ids))

print("ALL PASSED" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
