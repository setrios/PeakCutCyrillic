"""Re-trimming a clip inside the seconds drawn around it is only a cut: the clip is drawn once with some seconds
either side (where its captions are known), and a new start or end inside them is cut out of that drawing, with
nothing drawn again. Anything else that changes the drawing (its heading, its look) draws it again. Real ffmpeg on
a made-up video; no AI is called."""
import json, os, subprocess, sys, tempfile, time
from pathlib import Path
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-trim-"); os.environ["DATABASE_URL"] = ""
sys.path.insert(0, ".")
from studio import jobs, media, render, templates   # noqa: E402
fails = []


def check(n, ok, x=""):
    print(("PASS " if ok else "FAIL ") + n + (f"  {x}" if x and not ok else "")); ok or fails.append(n)


root = Path(tempfile.mkdtemp(prefix="pc-trim-job-")); (root / "clips").mkdir()
src = root / "source.mp4"
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30", "-f", "lavfi", "-i",
                "sine=frequency=440", "-t", "60", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(src)], check=True)
said = [{"w": w, "s": 2.0 + i * 0.5, "e": 2.4 + i * 0.5} for i, w in enumerate(("this is a made up line of words " * 12).split())]
job = {"id": "j1", "dir": str(root), "creator": None, "duration": 60.0, "width": 640, "height": 360, "source_path": str(src),
       "source": {"type": "upload", "path": str(src)}, "options": {"quality": 720}, "clips": []}
look = templates.pick(None)[1]
clip = {"id": "clip01", "start": 20.0, "end": 32.0, "hook": "A made up heading", "title": "t", "description": "", "hashtags": [],
        "score": 80, "status": "queued", "look": look, "layout": look["layout"], "template": "b-bounce",
        "heard": {"a": 10.0, "b": 50.0, "words": [w for w in said if 10 <= w["s"] < 50], "lang": "en"}}
job["clips"].append(clip)
jobs.save = lambda j: None
jobs.can_listen = lambda: False
jobs.creators.log = lambda *a, **k: None

jobs.render_one(job, clip, said)
full = clip.get("full") or {}
check("a clip is made", clip["status"] == "done" and (root / "clips" / "clip01.mp4").is_file(), clip.get("error"))
check("...cut from a drawing 10 s wider each side", (full.get("a"), full.get("b")) == (10.0, 42.0) and (root / "clips" / full.get("file", "x")).is_file(), full)
check("...and the clip itself is just its own length", abs(media.probe(root / "clips" / "clip01.mp4")["duration"] - 12.0) < 0.3)

drew = []
real = render.render_clip
render.render_clip = lambda *a, **k: drew.append(1) or real(*a, **k)
clip.update(start=14.0, end=38.0, status="queued")
t = time.time(); jobs.render_one(job, clip, said)
check("a longer clip inside those seconds is only cut: nothing drawn again", clip["status"] == "done" and not drew and clip["version"] == 2)
check("...and it is the new length", abs(media.probe(root / "clips" / "clip01.mp4")["duration"] - 24.0) < 0.3)
clip.update(start=22.0, end=27.0, status="queued"); jobs.render_one(job, clip, said)
check("a shorter one too", not drew and abs(media.probe(root / "clips" / "clip01.mp4")["duration"] - 5.0) < 0.3)
clip.update(start=5.0, end=27.0, status="queued"); jobs.render_one(job, clip, said)
check("going past those seconds draws it again", drew and clip["status"] == "done")
drew.clear()
clip.update(hook="Another heading", status="queued"); jobs.render_one(job, clip, said)
check("a new heading draws it again", drew and clip["status"] == "done")
check("...and a clip that starts before its known captions gets no wider drawing, the old one removed",
      not clip.get("full") and not (root / "clips" / "clip01-full.mp4").exists())

# ---- the streamer's camera moved: a clip re-made takes the box's new place, never the drawing kept from before
who = {"id": "s1", "cam": {"x": 0.0, "y": 0.0, "w": 0.25, "h": 0.25}}
jobs.creators.get = lambda cid: who
jobs.creators.clip_extras = lambda *a: None
jobs.creators.with_tags = lambda w, t, c=None: t
job["creator"] = "s1"
cams = []
render.render_clip = lambda *a, **k: cams.append((k.get("extras") or {}).get("cam")) or real(*a, **k)
clip.update(start=20.0, end=26.0, hook="Cam", layout="crop", look=templates.clean_look({"layout": "crop", "cam": {"x": 0, "y": 0, "w": 100, "h": 40}}), status="queued")
jobs.render_one(job, clip, said)
check("a clip with the streamer's cam is made", clip["status"] == "done" and cams == [who["cam"]] and clip.get("full"), (clip.get("error"), cams))
jobs.render_one(job, clip, said)
check("re-made with the cam where it was: only a cut", len(cams) == 1, cams)
was = (root / "clips" / "clip01.mp4").read_bytes()
who = {**who, "cam": {"x": 0.75, "y": 0.75, "w": 0.25, "h": 0.25}}
jobs.render_one(job, clip, said)
check("re-made after the cam's box was moved: drawn again, with its new place", cams[1:] == [who["cam"]] and (root / "clips" / "clip01.mp4").read_bytes() != was, cams)
clip["layers"] = {"file": clip["file"], "key": jobs.layer_key(clip), "cam": who["cam"]}
check("the Studio's picture is kept while the cam stays", jobs.layers_ready(job, clip))
who = {**who, "cam": {"x": 0.0, "y": 0.75, "w": 0.25, "h": 0.25}}
check("...and is made again once it's moved", not jobs.layers_ready(job, clip))
src.rename(root / "away.mp4")
check("with the video gone, what was drawn stays good", jobs.layers_ready(job, clip) and not jobs.can_cut({**job, "source_path": str(root / "away.mp4")}, clip)
      and jobs.can_cut(job, clip))
(root / "away.mp4").rename(src)
clip["look"] = {**clip["look"], "cam": None}
check("a style without a cam doesn't care where it is", jobs._same_cam(job, clip, {}))

print("\nALL PASS" if not fails else f"\n{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
