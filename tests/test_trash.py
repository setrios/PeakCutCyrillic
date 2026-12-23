"""The Trash: a deleted clip, video or full video file waits there, out of every list, and can be put back as it was.
Emptying it, or leaving it there longer than PEAKCUT_TRASH_DAYS, deletes it for good. Runs against the code directly,
with its own empty data folder: nothing outside it is touched."""
import os, sys, tempfile, time
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-trash-"); os.environ["DATABASE_URL"] = ""
sys.path.insert(0, ".")
from pathlib import Path   # noqa: E402
from studio import account, auth, creators, ctx, db, jobs, trash   # noqa: E402
db.init()
fails = []


def check(n, ok, x=""):
    print(("PASS " if ok else "FAIL ") + n + (f"  {x}" if x and not ok else "")); ok or fails.append(n)


def video(creator=None, n=3):
    j = jobs.create({"type": "file", "path": "", "name": "v.mp4"}, {}, enqueue=False, creator=creator)
    d = Path(j["dir"]); (d / "clips").mkdir(parents=True, exist_ok=True)
    (d / "source.mp4").write_bytes(b"v" * 5000)
    for i in range(n):
        cid = f"clip{i + 1:02d}"
        for ext in ("mp4", "jpg"):
            (d / "clips" / f"{cid}.{ext}").write_bytes(b"x" * 100)
        j["clips"].append({"id": cid, "status": "done", "file": f"{cid}.mp4", "cover": f"{cid}.jpg", "title": f"Clip {i + 1}", "start": 0, "end": 10})
    j.update(status="done", title="A video", source_path=str(d / "source.mp4")); jobs.save(j)
    return j


def restart(uid):
    """As after a restart: everything read again from the disk."""
    with jobs._lock:
        jobs._jobs.clear(); jobs._by_user.clear(); jobs._trashed.clear()
    jobs.load_user(uid)


def listed(jid):
    return any(j["id"] == jid for j in jobs.list_jobs())


u, _ = auth._create("trash@example.com", "T", password_hash="x")
o, _ = auth._create("other@example.com", "O", password_hash="x")
with ctx.as_user(u.id):
    # ---- one clip
    j = video()
    d = Path(j["dir"])
    check("a deleted clip goes to the Trash", account.delete_clip(j["id"], "clip02"))
    job = jobs.get(j["id"])
    check("...out of its video's clips", [c["id"] for c in job["clips"]] == ["clip01", "clip03"])
    check("...and out of what the page is sent", [c["id"] for c in jobs.public(job)["clips"]] == ["clip01", "clip03"])
    check("...its files kept", (d / "clips" / "clip02.mp4").exists())
    it = trash.items()
    check("...listed in the Trash with its title, video, cover and when it goes for good",
          len(it) == 1 and it[0]["kind"] == "clip" and it[0]["title"] == "Clip 2" and it[0]["of"] == "A video"
          and it[0]["cover"].endswith("/clip02.jpg") and it[0]["play"].endswith("/clip02.mp4")
          and abs(it[0]["gone"] - it[0]["at"] - 7 * 86400) < 1 and it[0]["size"] == 200, str(it))
    check("...and counted for the menu", trash.count() == 1)
    check("its picture can still be shown", trash.media_path(j["id"], "clip02.jpg") is not None)
    n = jobs.last_clip_number(jobs.get(j["id"]))
    check("a new clip never takes the name of one in the Trash", n == 3, str(n))
    restart(u.id)
    check("still in the Trash after a restart", [x["clip"] for x in trash.items()] == ["clip02"])
    check("restoring puts it back in its place", trash.restore("clip", j["id"], "clip02")
          and [c["id"] for c in jobs.get(j["id"])["clips"]] == ["clip01", "clip02", "clip03"] and trash.count() == 0)
    check("...as it was", "trashed" not in jobs.get(j["id"])["clips"][1] and "trash" not in jobs.get(j["id"]))
    check("restoring it twice does nothing", not trash.restore("clip", j["id"], "clip02"))

    # ---- a whole video
    check("a deleted video goes to the Trash whole", trash.video(j["id"]))
    check("...out of the video list", jobs.get(j["id"]) is None and not listed(j["id"]))
    check("...its folder kept", (d / "source.mp4").exists())
    it = trash.items()
    check("...listed with its clips and a cover", len(it) == 1 and it[0]["kind"] == "video" and it[0]["clips"] == 3
          and it[0]["cover"].endswith("/clip01.jpg") and it[0]["size"] > 5000, str(it))
    restart(u.id)
    check("...still out of the list after a restart", jobs.get(j["id"]) is None and trash.count() == 1)
    check("restoring it brings it back with its clips", trash.restore("video", j["id"]) and listed(j["id"])
          and len(jobs.get(j["id"])["clips"]) == 3 and "trashed" not in jobs.get(j["id"]))
    restart(u.id)
    check("...for good, after a restart too", listed(j["id"]) and trash.count() == 0)

    # ---- a full video file, keeping its clips
    check("deleting a video but keeping its clips puts the full file in the Trash", account.drop_video(j["id"]))
    job = jobs.get(j["id"])
    check("...the video reads as deleted, its clips stay", job["video_deleted"] and not job["source_path"]
          and not jobs.kept(job)["here"] and len(job["clips"]) == 3)
    check("...the file is kept aside", not (d / "source.mp4").exists() and (d / trash.FOLDER / "source.mp4").exists())
    it = trash.items()
    check("...listed as the full video", len(it) == 1 and it[0]["kind"] == "file" and it[0]["size"] == 5000, str(it))
    check("restoring it brings the full video back", trash.restore("file", j["id"]) and (d / "source.mp4").exists()
          and not (d / trash.FOLDER).exists())
    job = jobs.get(j["id"])
    check("...usable again", not job["video_deleted"] and job["source_path"].endswith("source.mp4") and jobs.kept(job)["here"])

    # ---- someone else
    account.delete_clip(j["id"], "clip01")
with ctx.as_user(o.id):
    check("someone else sees nothing of my Trash", trash.items() == [] and trash.count() == 0)
    check("...cannot restore from it", not trash.restore("clip", j["id"], "clip01"))
    check("...cannot delete from it", not trash.forget("clip", j["id"], "clip01") and (d / "clips" / "clip01.mp4").exists())
    check("...nor see its pictures", trash.media_path(j["id"], "clip01.jpg") is None)

with ctx.as_user(u.id):
    # ---- deleting for good
    check("a clip deleted from the Trash is gone for good", trash.forget("clip", j["id"], "clip01")
          and not (d / "clips" / "clip01.mp4").exists() and trash.count() == 0)
    v2 = video()
    account.delete_clip(v2["id"], "clip01"); trash.video(j["id"]); account.drop_video(v2["id"])
    check("emptying the Trash deletes everything in it", trash.empty() == 3 and trash.count() == 0
          and not d.exists() and not (Path(v2["dir"]) / trash.FOLDER).exists() and not (Path(v2["dir"]) / "clips" / "clip01.mp4").exists())
    check("...but not what was never deleted", (Path(v2["dir"]) / "clips" / "clip02.mp4").exists() and listed(v2["id"]))

    # ---- after PEAKCUT_TRASH_DAYS
    old, new = video(), video()
    trash.video(old["id"]); trash.video(new["id"]); account.delete_clip(v2["id"], "clip02")
    jobs._trashed[u.id][old["id"]]["trashed"] = time.time() - 8 * 86400
    jobs.get(v2["id"])["trash"][0]["trashed"] = time.time() - 8 * 86400
    check("what has been in the Trash longer than 7 days goes for good by itself", trash.purge() == 2
          and not Path(old["dir"]).exists() and not (Path(v2["dir"]) / "clips" / "clip02.mp4").exists())
    check("...what is newer stays", Path(new["dir"]).exists() and [x["video"] for x in trash.items()] == [new["id"]])

    # ---- a streamer deleted with their videos
    c = creators.create({"name": "Gone streamer"})
    sv = video(c["id"])
    account.delete_creator(c["id"])
    it = [x for x in trash.items() if x["video"] == sv["id"]]
    check("a deleted streamer's videos go to the Trash, saying whose they were", len(it) == 1 and it[0]["of"] == "Gone streamer", str(it))
    check("...out of the streamer's folder, which is gone", not creators.root(c["id"]).exists() and Path(jobs._trashed[u.id][sv["id"]]["dir"]).exists())
    check("...and come back under no streamer", trash.restore("video", sv["id"]) and jobs.get(sv["id"])["creator"] is None
          and (Path(jobs.get(sv["id"])["dir"]) / "clips" / "clip01.mp4").exists())

    # ---- a streamer deleted while one of their videos is already in the Trash
    c2 = creators.create({"name": "Later"})
    tv = video(c2["id"])
    trash.video(tv["id"])
    account.delete_creator(c2["id"], keep_videos=True)
    moved = jobs._trashed[u.id][tv["id"]]
    check("a video already in the Trash survives its streamer being deleted", Path(moved["dir"]).exists()
          and (Path(moved["dir"]) / "clips" / "clip01.mp4").exists() and not creators.root(c2["id"]).exists())
    check("...and comes back under no streamer", trash.restore("video", tv["id"]) and jobs.get(tv["id"])["creator"] is None)

    # ---- what the page is sent
    account.delete_clip(tv["id"], "clip01"); account.drop_video(tv["id"])
    pub = jobs.public(jobs.get(tv["id"]))
    check("no server paths of the Trash reach the page", "trash" not in pub and "video_trash" not in pub, str(sorted(pub)))
    restart(u.id)
    trash.video(tv["id"]); restart(u.id)
    check("a video read from the disk while in the Trash is fixed up like any other",
          jobs._trashed[u.id][tv["id"]].get("kind") == "video" and trash.restore("video", tv["id"]) and listed(tv["id"]))

    # ---- work in progress
    busy = video(); busy["status"] = "running"; jobs.save(busy)
    try:
        trash.video(busy["id"]); ok = False
    except trash.Busy:
        ok = True
    check("a video still being made can't be deleted", ok and listed(busy["id"]))
    busy["status"] = "done"; jobs.save(busy)

    # ---- one of its clips is being made again: the video waits for it, or that clip would never be finished
    again = video(); again["clips"][1]["status"] = "rendering"; jobs.save(again)
    for what, go in (("a video", trash.video), ("a full video file", trash.video_file)):
        try:
            go(again["id"]); ok = False
        except trash.Busy:
            ok = True
        check(f"{what} with a clip being made again can't be deleted", ok and listed(again["id"])
              and (Path(again["dir"]) / "source.mp4").exists())
    r = account.delete_many([again["id"]], [])
    check("...and is left alone when many are deleted", r["skipped"] == 1 and r["videos"] == 0 and listed(again["id"]), str(r))
    # one that got into the Trash like that before this was checked: it can be made again once restored
    again.update(trashed=time.time()); jobs.save(again); restart(u.id)
    check("a clip left unfinished in the Trash comes back ready to be made again",
          trash.restore("video", again["id"]) and jobs.get(again["id"])["clips"][1]["status"] == "error")

    # ---- a file another program has open (Windows refuses to move it): nothing is left half done
    held = video(); hd = Path(held["dir"]); (hd / "buffer").mkdir(); (hd / "buffer" / "p1.ts").write_bytes(b"p" * 10)
    real = os.replace
    def refuse(a, b, *k, **kw):
        if Path(a).name == "source.mp4":
            raise PermissionError(13, "in use")
        return real(a, b, *k, **kw)
    def whole():
        return (hd / "source.mp4").exists() and (hd / "buffer" / "p1.ts").exists()
    os.replace = refuse
    try:
        trash.video_file(held["id"]); ok = False
    except trash.Busy:
        ok = True
    finally:
        os.replace = real
    check("a full video that is open elsewhere stays as it was", ok and whole() and not (hd / "trash").exists()
          and "video_trash" not in held and held["source_path"])
    trash.video_file(held["id"])
    os.replace = refuse
    try:
        trash.restore("file", held["id"]); ok = False
    except trash.Busy:
        ok = True
    finally:
        os.replace = real
    check("...and one that can't be put back yet stays in the Trash whole", ok and held.get("video_trash")
          and (hd / "trash" / "source.mp4").exists() and (hd / "trash" / "buffer" / "p1.ts").exists())
    check("...until it can", trash.restore("file", held["id"]) and whole())

    # ---- the PeakCut folder is moved while things are in the Trash: they still find their files
    mv = video(); md = Path(mv["dir"]); (md / "clips" / "clip01.src.mp4").write_bytes(b"s" * 10)
    mv["clips"][0]["src"] = str(md / "clips" / "clip01.src.mp4"); jobs.save(mv)
    trash.clip(mv["id"], "clip01"); trash.video_file(mv["id"])
    f = md / "job.json"; txt = f.read_text(encoding="utf-8")
    import json
    moved = json.loads(txt)
    moved["trash"][0]["src"] = "/old/place/clips/clip01.src.mp4"; moved["video_trash"]["source_path"] = "/old/place/source.mp4"
    f.write_text(json.dumps(moved), encoding="utf-8"); restart(u.id)
    trash.restore("clip", mv["id"], "clip01"); trash.restore("file", mv["id"])
    got = jobs.get(mv["id"])
    check("after PeakCut is moved, a restored clip finds its piece of video", Path(got["clips"][0]["src"]).is_file(), got["clips"][0]["src"])
    check("...and a restored full video its file", Path(got["source_path"]).is_file(), got["source_path"])

    # ---- the account goes, its Trash with it
    trash.video(busy["id"])
check("deleting the account empties its Trash too", account.delete_account(u.id)["ok"] and u.id not in jobs._trashed)

print("ALL PASSED" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
