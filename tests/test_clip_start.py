"""A clip starts where it was cut, with its sound and its picture in step.

A picture can only be read from a keyframe on. In a recorded stream (.ts) ffmpeg often lands just after the keyframe
it needed, so the sound starts at the moment asked for and the picture up to two seconds later. Each used to be moved
to zero by itself, which put the picture that much ahead of the sound in the finished clip. Now the video is opened a
little early and both are cut on one clock (media.open_at).
Real ffmpeg on made-up videos: a white flash and a beep at the same moments. Its own empty data folder; no AI."""
import array
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, ".")
WORK = Path(tempfile.mkdtemp(prefix="pc-clipstart-"))
os.environ.update(PEAKCUT_DATA=str(WORK), DATABASE_URL="", PEAKCUT_ACCOUNTS="0")
from studio import config, media, render, split, track  # noqa: E402

fails = []
FPS = config.OUT_FPS
FRAME = 1.0 / FPS


def check(name, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"   got {got!r}"))
    ok or fails.append(name)


def ff(*a):
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", *map(str, a)], capture_output=True)
    if r.returncode:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[-800:])
    return r.stdout


# ---- no layout moves the picture by itself
CAM = {"stack": True, "bh": 560, "by": 0, "sw": 300, "sh": 300, "sx": 900, "sy": 40, "bw": 1080, "bx": 0, "mask": None, "border": None}
PLAN = {"fps": FPS, "frames": 90, "w": 1280, "h": 720,
        "segments": [{"a": 0, "b": 90, "mode": "full", "boxes": [{"x": 0, "y": 0, "w": 1280, "h": 720}]}]}
chains = {x: render._filter(x, 1080, [0, 0, 300, 170] if x == "gameplay" else None) for x in render.LAYOUTS}
chains["stacked cam"] = render.cam_filter(CAM, "gameplay", 1080)
chains["cam over the game"] = render.cam_filter({**CAM, "stack": False}, "gameplay", 1080)
for name, chain in chains.items():
    check(f"{name}: the picture is not moved by itself", "STARTPTS" not in chain)
    check(f"{name}: the frame rate counts from the clip's first moment", chain.count("fps="), chain.count(render.RATE))
check("podcast split: the same", split.graph(PLAN).split(",")[0], f"[0:v]fps={FPS}:start_time=0")
check("following the speaker: the same", track.graph({"fps": FPS, "w": 1280, "h": 720, "cw": 404, "xs": [400.0] * 90}).split(",")[0], f"[0:v]fps={FPS}:start_time=0")

# ---- opening a video: the sound and the picture are cut at the same moment
seek, pic, snd = media.open_at(30.0, 5.0)
check("opened early, then cut at the moment asked for", (seek[1], "start=10.000:end=15.000" in pic, "start=10.000:end=15.000" in snd),
      ("20.000", True, True))
seek, pic, snd = media.open_at(1.25, 5.0)
check("near the beginning: opened at the very start", (seek[1], "start=1.250:end=6.250" in pic, "start=1.250:end=6.250" in snd),
      ("0.000", True, True))

# ---- a made-up stream: a flash and a beep together every 5 seconds, keyframes 2 s apart as Twitch sends them, and 4 s
LONG, EVERY = 44, 5


def stream(path, gop, *more):
    ff("-f", "lavfi", "-i", (f"testsrc2=s=320x180:r=60:d={LONG},eq=brightness=-0.4,"
                             f"drawbox=c=white:t=fill:enable='lt(mod(t,{EVERY}),0.1)'"),
       "-f", "lavfi", "-i", f"aevalsrc='if(lt(mod(t,{EVERY}),0.1),0.9*sin(2*PI*1000*t),0)':s=48000:d={LONG}",
       "-c:v", "libx264", "-preset", "ultrafast", "-g", gop * 60, "-keyint_min", gop * 60, "-sc_threshold", "0",
       "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", *more, path)
    return path


def marks(path):
    """(when each flash starts, when each beep starts, how many frames) of a finished clip."""
    raw = ff("-i", path, "-vf", f"fps={FPS}:start_time=0,scale=32:32,format=gray", "-f", "rawvideo", "-")
    n = len(raw) // 1024
    light = [sum(raw[i * 1024:(i + 1) * 1024]) / 1024 > 200 for i in range(n)]
    data = array.array("h")
    data.frombytes(ff("-i", path, "-af", "aresample=async=1:first_pts=0", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"))
    top = max(abs(x) for x in data) or 1
    beeps, last = [], -9999
    for i, x in enumerate(data):
        if abs(x) > top * 0.4:
            if i - last > 4000:
                beeps.append(i / 8000)
            last = i
    return [i / FPS for i in range(n) if light[i] and (i == 0 or not light[i - 1])], beeps, n


def worst(flashes, beeps):
    """The furthest any flash is from its beep, in seconds (99 if they don't pair up)."""
    return max(abs(a - b) for a, b in zip(flashes, beeps)) if flashes and len(flashes) == len(beeps) else 99


with ThreadPoolExecutor(4) as ex:
    TS2, TS4, MP4, HOLE = ex.map(lambda a: stream(*a), [
        (WORK / "twitch.ts", 2), (WORK / "slow.ts", 4), (WORK / "file.mp4", 2),
        # the sound drops out for 1.5 s and the picture goes on, as after a hiccup on the stream
        (WORK / "hole.ts", 2, "-bsf:a", "noise=drop='between(pts*tb,21.5,23)'")])
render._hw_ok.update({e[0]: False for e in render.HW_ENCODERS})       # the same encoder everywhere


def made(src, start, dur, pieces=1, layout="crop"):
    name = f"{src.stem}{src.suffix[1:]}-{start}-{pieces}-{layout}".replace(".", "_")
    render.spare_pieces = lambda: pieces
    got = render.render_clip(src, WORK, name, {"start": start, "end": start + dur, "hook": "", "layout": layout, "captions": False}, [], 320, 180)
    return marks(WORK / got["file"])


def one(a):
    return a, made(*a)


# cut at moments that fall on, just after, between and just before keyframes
CUTS = [(TS2, 14.0, 9.0), (TS2, 13.1, 9.0), (TS2, 12.37, 9.0), (TS2, 13.9, 9.0), (TS2, 1.3, 9.0), (TS4, 13.2, 9.0), (TS4, 17.5, 9.0), (MP4, 13.2, 9.0)]
with ThreadPoolExecutor(3) as ex:
    results = list(ex.map(one, CUTS))
results.append(one((TS2, 13.1, 9.0, 3)))                              # drawn in three pieces at once
for (src, start, dur, *p), (flashes, beeps, n) in results:
    what = f"{src.name} cut at {start}" + (" in pieces" if p else "")
    check(f"{what}: every flash is on its beep", worst(flashes, beeps), lambda d: d <= FRAME + 0.015)
    first = EVERY - start % EVERY
    check(f"{what}: and where the cut puts it", flashes[0] if flashes else None, lambda t: t is not None and abs(t - first) <= FRAME + 0.005)
    check(f"{what}: it holds exactly the frames its length asks for", n, int(dur * FPS))

flashes, beeps, n = made(HOLE, 18.2, 12.0)                            # flashes at 20, 25, 30; the hole lies between
check("a hole in the sound does not pull the rest of it forward", worst(flashes, beeps), lambda d: d <= FRAME + 0.015)

# ---- the frame that follows the speaker: in step too, from a cut just after a keyframe (nobody is in it: it stays in the middle)
used = []
real_graph = track.graph
track.graph = lambda *a: used.append(1) or real_graph(*a)
flashes, beeps, n = made(TS2, 13.1, 9.0, layout="track")
check("following the speaker: every flash is on its beep", (len(used), worst(flashes, beeps)), lambda x: x[0] == 1 and x[1] <= FRAME + 0.015)
check("...where the cut puts it, in full length", (flashes[:1], n), lambda x: x[0] and abs(x[0][0] - 1.9) <= FRAME + 0.005 and x[1] == int(9.0 * FPS))

# ---- the podcast split reads the same frames the render draws
img = list(split._read(TS2, 13.1, 4.0, "", 32, 32, FPS, []))
lit = next((i for i, x in enumerate(img) if x.mean() > 200), None)
check("the split looks at the same moments the render draws", lit, lambda i: i is not None and abs(i * FRAME - 1.9) <= FRAME + 0.005)

print("ALL PASSED" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
