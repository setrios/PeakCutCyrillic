"""The picture of the stream in a streamer's Setup is taken anew each time, from the newest footage: the piece a running
recording is writing, else the live stream itself, else their newest video. Looking for the camera again uses that
same footage, never old clips while newer footage is there. Real ffmpeg on made-up videos; no AI, nothing online."""
import os, subprocess, sys, tempfile, threading, time
from pathlib import Path
from types import SimpleNamespace
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-campic-"); os.environ["DATABASE_URL"] = ""
sys.path.insert(0, ".")
import numpy as np   # noqa: E402
from studio import auth, campic, creators, ctx, db, facecam, jobs, live, media, profiles   # noqa: E402
fails = []


def check(n, ok, x=""):
    print(("PASS " if ok else "FAIL ") + n + (f"  {x}" if x != "" and not ok else "")); ok or fails.append(n)


def film(path, *colours, age=0):
    """A video of one second of each colour, last changed `age` seconds ago."""
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-v", "error"]
    for c in colours:
        cmd += ["-f", "lavfi", "-i", f"color=c={c}:s=320x180:r=10:d=1"]
    cmd += ["-filter_complex", "".join(f"[{i}:v]" for i in range(len(colours))) + f"concat=n={len(colours)}[v]", "-map", "[v]",
            "-c:v", "libx264", "-preset", "ultrafast", "-g", "5", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(cmd, check=True)
    os.utime(path, (time.time() - age,) * 2)
    return str(path)


def seen(cid):
    """The colour of the kept picture."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(campic.picture(cid)), "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
                         capture_output=True, check=True).stdout
    r, g, b = np.frombuffer(raw[:3], np.uint8).astype(int)
    return "red" if r > 150 and g < 90 else "blue" if b > 150 and r < 90 else "green" if g > 100 and r < 90 else "white" if min(r, g, b) > 180 else f"{r},{g},{b}"


db.init()
ctx_ = ctx.as_user(auth.local_user().id); ctx_.__enter__()
on_air, opened = set(), []
profiles.live_shared = lambda p, u: {"live": u in on_air}
work = Path(tempfile.mkdtemp(prefix="pc-campic-work-"))

try:
    c = creators.create({"name": "Cam mover", "channel": "https://www.twitch.tv/cammover"})
    cid, url = c["id"], c["channel"]

    # ---- nothing at all
    got = campic.take(c)
    check("no footage: no picture, and nothing breaks", got["at"] == 0 and not got["missed"] and not campic.picture(cid).is_file(), got)
    try:
        campic.find(c); check("no footage: nothing to look for the camera in", False)
    except LookupError:
        check("no footage: nothing to look for the camera in", True)

    # ---- their newest video, when they are offline
    old = jobs.create({"type": "file", "path": "", "name": "old"}, {}, creator=cid, enqueue=False)
    old["source_path"] = film(Path(old["dir"]) / "source.mp4", "red", "red"); old["created"] = time.time() - 9 * 86400; jobs.save(old)
    got = campic.take(c)
    check("offline: the picture is from their video, with its date", seen(cid) == "red" and got["from"] == "video" and abs(got["at"] - old["created"]) < 1, (seen(cid), got))

    rec = jobs.create({"type": "url", "url": url, "name": "live"}, {}, creator=cid, enqueue=False, kind="live")
    d = Path(rec["dir"]); buf = d / "buffer"
    rec["clips"] = [{"id": "clip01", "src": film(d / "clips" / "clip01.src.ts", "red", age=4000)},
                    {"id": "clip02", "src": film(d / "clips" / "clip02.src.ts", "white", age=3000)}]; jobs.save(rec)
    got = campic.take(c)
    check("a newer recording replaces it at once, with its newest clip", seen(cid) == "white" and abs(got["at"] - (time.time() - 3000)) < 60, (seen(cid), got))

    # ---- a running recording: the piece being written now
    for i, col in enumerate(["red", "red", "red", "red"]):
        film(buf / f"p01_{i:05d}.ts", col, age=60 - i * 6)
    film(buf / "p02_00000.ts", "red", "blue")
    live.SESSIONS[rec["id"]] = SimpleNamespace(job=rec, buf=buf, finished=False, user_stopped=False)
    got = campic.take(c)
    check("recording: the last moment of the newest piece, not a clip", seen(cid) == "blue" and got["from"] == "recording" and time.time() - got["at"] < 30, (seen(cid), got))
    film(buf / "p02_00001.ts", "green")
    got = campic.take(c)
    check("asked again a moment later: a new picture, never the kept one", seen(cid) == "green", seen(cid))
    (buf / "p02_00002.ts").write_bytes(b""); (buf / "p02_00003.ts").write_bytes(b"\x47" * 500)
    check("a piece only just begun: the one before it", campic.take(c)["from"] == "recording" and seen(cid) == "green", seen(cid))
    whole = Path(buf / "p02_00000.ts").read_bytes()
    (buf / "p02_00004.ts").write_bytes(whole[:int(len(whole) * .8)])
    check("a piece cut off in the middle, as while it's written, can be read", campic.take(c)["from"] == "recording" and seen(cid) == "blue", seen(cid))

    asked = []
    facecam.find = lambda paths, n=10, ai=True: asked.append([Path(p).name for p in paths]) or {"x": .1, "y": .1, "w": .2, "h": .2}
    campic.find(c)
    check("recording: the camera is looked for in finished pieces only, newest first",
          asked[-1] and all(n.startswith("p0") for n in asked[-1]) and asked[-1][0] > asked[-1][-1] and "p02_00004.ts" not in asked[-1], asked)
    live.SESSIONS.clear()

    for f in buf.glob("*"):
        f.unlink()
    film(buf / "p01_00000.ts", "blue")
    live.SESSIONS[rec["id"]] = SimpleNamespace(job=rec, buf=buf, finished=False, user_stopped=False)
    campic.find(c)
    check("a recording that just began: its first piece, not old clips", asked[-1] == ["p01_00000.ts"], asked[-1])
    live.SESSIONS.clear()

    # ---- live, but not being recorded: their stream is opened for it
    stream = film(work / "stream.ts", "red", "red", "red", "red")
    live.resolve = lambda u, h=720: opened.append(u) or {"urls": [stream]}
    for f in buf.glob("*"):
        f.unlink()
    on_air.add(url)
    got = campic.take(c)
    check("live but not recorded: the picture is from the live stream", seen(cid) == "red" and got["from"] == "live" and opened, (seen(cid), got))
    stream, n = film(work / "stream2.ts", "blue", "blue", "blue", "blue"), len(opened)
    box, pic = campic.find(c)
    check("and the camera is looked for in the live stream too", asked[-1] == ["now.ts"] and box, asked[-1])
    check("with its picture from that same look: the stream is opened only once", len(opened) == n + 1 and seen(cid) == "blue" and pic["from"] == "live", (opened, seen(cid), pic))
    stream = film(work / "stream.ts", "red", "red"); campic.take(c)

    # ---- offline again: the picture from the live stream is newer than any video of theirs, so it stays
    on_air.clear()
    was = campic.about(cid)
    got = campic.take(c)
    check("offline again: an older video doesn't replace a newer picture", seen(cid) == "red" and got["at"] == was["at"] and got["from"] == "live", (seen(cid), got))
    campic.find(c)
    check("offline: the camera is looked for in their newest clips first", asked[-1][:2] == ["clip02.src.ts", "clip01.src.ts"], asked[-1])

    # ---- live, but the stream can't be opened: what there is, and it's said
    on_air.add(url)

    def broken(u, h=720):
        raise live.NotLive("no")
    live.resolve = broken
    got = campic.take(c)
    check("a live stream that can't be opened: the last picture stays, and that's said", got["missed"] and seen(cid) == "red", got)

    # ---- Find it again, as the page asks for it
    from studio import server
    on_air.clear()
    mine = {"x": .5, "y": .5, "w": .2, "h": .2}
    creators.update(cid, {"cam": mine})
    answer, facecam.find = facecam.find, lambda *a, **k: None
    got = server.creator_cam_find(cid)
    check("no camera found: the box set by hand stays", not got["found"] and got["creator"]["cam"] == mine and creators.get(cid)["cam"] == mine, got)
    facecam.find = answer
    got = server.creator_cam_find(cid)
    check("found: the box moves there, and the picture comes with it", got["found"] and creators.get(cid)["cam"]["x"] == .1 and got["picture"]["at"], got)

    # ---- two pages at once
    on_air.clear()
    film(buf / "p03_00000.ts", "blue")
    live.SESSIONS[rec["id"]] = SimpleNamespace(job=rec, buf=buf, finished=False, user_stopped=False)
    outs, uid = [], ctx.uid()

    def one():
        with ctx.as_user(uid):
            outs.append(campic.take(c))
    ts = [threading.Thread(target=one) for _ in range(4)]
    [t.start() for t in ts]; [t.join() for t in ts]
    check("several pages at once all get a picture, and nothing is left behind",
          len(outs) == 4 and seen(cid) == "blue" and not list(creators.root(cid).glob("*.new.jpg")), outs)
    live.SESSIONS.clear()
except Exception as e:  # noqa: BLE001
    import traceback; traceback.print_exc()
    fails.append(str(e))

print(f"{len(fails)} failed" if fails else "ALL PASS")
sys.exit(1 if fails else 0)
