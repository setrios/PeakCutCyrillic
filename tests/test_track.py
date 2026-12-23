"""Follow the speaker: the frame follows the person on stage smoothly, keeps them inside, jumps at camera cuts, holds
when nobody is seen, and the crop expression ffmpeg runs gives the planned x for every frame."""
import os, subprocess, sys, tempfile
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-track-"); os.environ["DATABASE_URL"] = ""
sys.path.insert(0, ".")
import numpy as np   # noqa: E402
from studio import render, templates, track   # noqa: E402
fails = []


def check(n, ok, x=""):
    print(("PASS " if ok else "FAIL ") + n + (f"  {x}" if x and not ok else "")); ok or fails.append(n)


rng = np.random.default_rng(3)
AW, FPS = 640, 30


def looks(a, b, at, w=40.0):
    """A look every 3rd frame of a..b; at(n): the face's centre x in the 640-wide frame, or None."""
    out = []
    for n in range(a, b, track.EVERY):
        x = at(n)
        faces = [] if x is None else [(float(x), 150.0, w, w * 1.3)]
        out.append((n, faces, [rng.integers(0, 255, (24, 24)).astype(np.uint8) for _ in faces]))
    return out


k = 1920 / AW
centre = lambda p, n: p["xs"][n] + p["cw"] / 2            # noqa: E731 - the frame's middle, in source pixels

# a person walking from left to right over 8 seconds
walk = lambda n: 40 + n * (560 / 240)                       # noqa: E731
p = track.build([0.0] * 240, looks(0, 240, walk), 1920, 1080, AW, FPS)
off = [abs(centre(p, n) - walk(n) * k) for n in range(30, 240)]
lo = [max(0.0, walk(n) * k - p["cw"] / 2) for n in range(240)]
check("the frame follows someone walking across the stage", max(off[30:]) < p["cw"] * 0.3 or all(abs(p["xs"][n] - min(lo[n], 1920 - p["cw"])) < p["cw"] * 0.3 for n in range(60, 240)), max(off))
check("...and keeps them inside the frame", all(p["xs"][n] <= walk(n) * k <= p["xs"][n] + p["cw"] for n in range(240)))
check("the frame never leaves the video", all(0 <= x <= 1920 - p["cw"] for x in p["xs"]) and len(p["xs"]) == 240)
steps = [abs(b - a) for a, b in zip(p["xs"], p["xs"][1:])]
check("it glides: never faster than a person walks", max(steps) <= track.SPEED * 1920 / FPS + 0.5, max(steps))

# someone standing still, with the face finder a little unsure each time
still = lambda n: 320 + rng.normal(0, 4)                    # noqa: E731
p = track.build([0.0] * 150, looks(0, 150, still), 1920, 1080, AW, FPS)
check("standing still: no shaking", max(p["xs"]) - min(p["xs"]) < 25, max(p["xs"]) - min(p["xs"]))

# a cut to a shot where they stand somewhere else: the frame is there at once
d = [0.0] * 180
d[90] = 50.0
p = track.build(d, looks(0, 90, lambda n: 120) + looks(90, 180, lambda n: 520), 1920, 1080, AW, FPS)
check("after a camera cut the frame is on the person straight away", abs(centre(p, 91) - 520 * k) < 30 and abs(centre(p, 85) - 120 * k) < 60,
      (centre(p, 85), centre(p, 91)))

# nobody seen for a while: the frame holds
p = track.build([0.0] * 180, looks(0, 180, lambda n: 500 if n < 60 else None), 1920, 1080, AW, FPS)
check("nobody found for a while: the frame stays where it was", abs(p["xs"][170] - p["xs"][50]) < 5)
p = track.build([0.0] * 60, looks(0, 60, lambda n: None), 1920, 1080, AW, FPS)
check("nobody at all: the middle of the video", abs(centre(p, 30) - 960) < 2)

# the comedian, not a face in the crowd
mix = []
for n, (_, f, pt) in enumerate(looks(0, 150, lambda n: 200 + n)):
    crowd = (560.0, 300.0, 14.0, 18.0)
    mix.append((_, f + [crowd], pt + [rng.integers(0, 255, (24, 24)).astype(np.uint8)]))
p = track.build([0.0] * 150, mix, 1920, 1080, AW, FPS)
check("it follows the performer, not a small face in the audience", abs(centre(p, 120) - (200 + 120) * k) < p["cw"] * 0.3)

# the expression ffmpeg runs gives the planned x on every frame
p = track.build([0.0] * 240, looks(0, 240, walk), 1920, 1080, AW, FPS)
e = track.expr(p)
xs = []
for n in range(len(p["xs"])):
    env = {"n": n, "clip": lambda v, a, b: max(a, min(b, v))}
    xs.append(eval(e, {"__builtins__": {}}, env))    # our own generated arithmetic only (numbers, n, clip), no builtins
check("the crop's expression follows the planned path within a few pixels", max(abs(a - b) for a, b in zip(xs, p["xs"])) <= track.TOL + 1)
check("...in a short expression", e.count("clip(") <= track.MAX_POINTS + 1, e.count("clip("))
out = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30:d=8", "-filter_complex",
                      track.graph(p).rstrip(";"), "-map", "[v0]", "-f", "framecrc", "-"], capture_output=True, text=True, timeout=600)
frames = [l for l in out.stdout.splitlines() if l and not l.startswith("#")]
check("ffmpeg draws it: every frame, 1080x1920", out.returncode == 0 and len(frames) == 240 and "#dimensions 0: 1080x1920" in out.stdout,
      out.stderr[-400:])

# a style
look = templates.clean_look({"layout": "track", "cam": {"x": 0, "y": 0, "w": 100, "h": 40}})
check("a style keeps the layout, without a streamer cam", look["layout"] == "track" and look["cam"] is None)
check("offered as a layout and as the ready-made Stand-up style", "track" in templates.LAYOUT_NAMES and "track" in render.LAYOUTS
      and any(t["look"]["layout"] == "track" for t in templates.BUILTIN))
check("a vertical video has nothing to follow", track.plan("missing.mp4", 0, 5, 720, 1280) is None)

print(f"\n{len(fails)} FAILED: {fails}" if fails else "\nALL PASS")
sys.exit(1 if fails else 0)
