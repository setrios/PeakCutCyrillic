"""Follow the speaker: a full-screen vertical clip whose frame follows the person on stage (stand-up comedy, a talk).

The clip's own frames are read once (studio/split.py reads them the same way). Camera cuts split it into shots. In
each shot the person to follow is the one seen most, and biggest (the comedian, not a face in the crowd); where they
are is looked up every few frames, gaps are filled, and the path is smoothed so the frame glides instead of
shaking: small movements are ignored, it never moves faster than a person walks across the stage, and a new shot
starts where its person is. A shot where nobody is found keeps the frame where it was (or the middle).

The path becomes the crop's x as a function of the frame number, one ffmpeg expression, so the clip is drawn in one
pass with no extra files. Runs on the processor with the face finder PeakCut already has: free, no AI.

A plan is {"fps", "frames", "w", "h", "cw", "xs": [x per frame]}: the crop is cw wide and as tall as the video."""
from . import config, split

AW = 640              # the width frames are looked at: a comedian on a wide stage has a small face
EVERY = 3             # faces are looked for in every 3rd frame
FACE_MIN = 0.012      # faces narrower than this share of the frame are not looked at
CALM = 0.9            # seconds of path averaged together (smooth, no shake)
DEAD = 0.035          # the frame doesn't move for less than this share of the video's width
SPEED = 0.55          # the most the frame moves in a second, as a share of the video's width
TOL = 3.0             # pixels: the path is kept as straight stretches this close to the smooth one
MAX_POINTS = 240      # and at most this many of them


def _finder(aw, ah):
    import cv2
    det = cv2.FaceDetectorYN.create(str(split.YUNET), "", (aw, ah), 0.6, 0.3, 50)

    def faces(img):
        _, fs = det.detect(img)
        return [(float(f[0] + f[2] / 2), float(f[1] + f[3] / 2), float(f[2]), float(f[3]))
                for f in (fs if fs is not None else []) if f[2] >= aw * FACE_MIN]
    return faces


def _tracks(looks, aw):
    """People in one shot, followed as they move: each face joins the person last seen nearest to it (allowing for
    how long ago that was), so someone walking across the stage stays one person."""
    tracks = []
    for n, (_, faces, patches) in enumerate(looks):
        big = max((f[2] for f in faces), default=0)
        taken = set()
        for face, patch in sorted(zip(faces, patches), key=lambda x: -x[0][2]):
            cx, cy, w, h = face
            if w < big * 0.35:
                continue
            best = None
            for k, t in enumerate(tracks):
                gap = n - t["last"]
                reach = max(aw * 0.06, t["w"] * 1.5) * (1 + 0.5 * min(gap, 6))
                d = abs(t["cx"] - cx) + 0.5 * abs(t["cy"] - cy)
                if k not in taken and gap <= 20 and d < reach and abs(w - t["w"]) < t["w"] * 0.8 and (best is None or d < best[0]):
                    best = (d, k)
            if best is None:
                tracks.append({"cx": cx, "cy": cy, "w": w, "last": n, "seen": {}, "patches": []})
                best = (0, len(tracks) - 1)
            t = tracks[best[1]]
            taken.add(best[1])
            t["seen"][n] = face
            t["patches"].append(patch)
            t.update(cx=cx, cy=cy, last=n, w=t["w"] * 0.7 + w * 0.3)
    return tracks


def _subject(looks, aw):
    """Where the person to follow is, look by look in one shot: {look index: centre x}, small frames' pixels."""
    tracks = _tracks(looks, aw)
    if not tracks:
        return {}
    alive = [t for t in tracks if split._alive(t)] or tracks
    best = max(alive, key=lambda t: len(t["seen"]) * t["w"])
    if len(best["seen"]) < max(1, len(looks) * 0.15):
        return {}
    return {n: f[0] for n, f in best["seen"].items()}


def _fill(points, count, default):
    """A value for every index 0..count-1 from some of them: straight between known ones, held at the ends."""
    if not points:
        return [default] * count
    keys = sorted(points)
    out = []
    j = 0
    for i in range(count):
        while j + 1 < len(keys) and keys[j + 1] <= i:
            j += 1
        a = keys[j]
        if i <= keys[0]:
            out.append(points[keys[0]])
        elif j + 1 < len(keys):
            b = keys[j + 1]
            out.append(points[a] + (points[b] - points[a]) * (i - a) / (b - a))
        else:
            out.append(points[a])
    return out


def _calm(xs, fps, width):
    """A path that glides: averaged over CALM seconds, ignoring small moves, and never faster than SPEED."""
    n = len(xs)
    if n == 0:
        return []
    r = max(1, int(CALM * fps / 2))
    acc = [0.0]
    for v in xs:
        acc.append(acc[-1] + v)
    avg = [(acc[min(n, i + r + 1)] - acc[max(0, i - r)]) / (min(n, i + r + 1) - max(0, i - r)) for i in range(n)]
    dead, step = DEAD * width, SPEED * width / fps
    out, cur = [], avg[0]
    for v in avg:
        if abs(v - cur) > dead:                     # far enough: move towards it, a little each frame
            want = v - dead if v > cur else v + dead
            cur += max(-step, min(step, want - cur))
        out.append(cur)
    # once more, backwards, so the frame starts moving a moment before the person does instead of after
    back, cur = [], out[-1]
    for v in reversed(out):
        cur += max(-step, min(step, v - cur)) if abs(v - cur) > 0.5 else 0
        back.append(cur)
    return list(reversed(back))


def build(diffs, looks, src_w, src_h, aw, fps) -> dict:
    total = len(diffs)
    k = src_w / aw
    cw = split._even(min(src_w, src_h * split.W / split.H))
    edges = [0, *split.cuts(diffs), total]
    xs, last = [], src_w / 2
    for a, b in zip(edges, edges[1:]):
        shot = [x for x in looks if a <= x[0] < b]
        seen = _subject(shot, aw)
        pts = {shot[i][0] - a: cx * k for i, cx in seen.items()}
        raw = _fill(pts, b - a, last)
        path = _calm(raw, fps, src_w)
        if path:
            last = path[-1]
        xs += [max(0.0, min(src_w - cw, c - cw / 2)) for c in path]
    return {"fps": fps, "frames": total, "w": src_w, "h": src_h, "cw": cw, "xs": xs, "cuts": edges[1:-1]}


def plan(src, start, end, src_w, src_h, prefilter="", nice=()) -> dict:
    """Look at the clip start..end of `src` and plan the frame's path. None when there's nothing to follow (a
    vertical video, no face finder, no frames)."""
    import cv2
    if src_w / max(1, src_h) < split.MIN_ASPECT or not split.YUNET.is_file() or not hasattr(cv2, "FaceDetectorYN"):
        return None
    fps = config.OUT_FPS
    aw = min(AW, split._even(src_w))
    ah = split._even(round(aw * src_h / src_w))
    faces = _finder(aw, ah)
    diffs, looks, prev = [], [], None
    for n, img in enumerate(split._read(src, start, end - start, prefilter, aw, ah, fps, list(nice))):
        small = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (64, 36), interpolation=cv2.INTER_AREA)
        diffs.append(0.0 if prev is None else float(cv2.absdiff(small, prev).mean()))
        prev = small
        if n % EVERY == 0 or diffs[-1] > 14:
            found = faces(img)
            patches = []
            for cx, cy, w, h in found:
                x0, y0 = int(max(0, cx - w / 2)), int(max(0, cy - h / 2))
                part = img[y0:int(cy + h / 2) + 1, x0:int(cx + w / 2) + 1]
                patches.append(cv2.resize(cv2.cvtColor(part, cv2.COLOR_BGR2GRAY), (24, 24)))
            looks.append((n, found, patches))
    if not diffs:
        return None
    return build(diffs, looks, src_w, src_h, aw, fps)


def _points(xs, cuts):
    """The path as few straight stretches as possible (within TOL pixels), always breaking at a camera cut."""
    import math

    def simplify(a, b, tol):                       # Ramer-Douglas-Peucker on frames a..b
        keep, stack = {a, b}, [(a, b)]
        while stack:
            i, j = stack.pop()
            if j - i < 2:
                continue
            worst, at = 0.0, None
            for m in range(i + 1, j):
                line = xs[i] + (xs[j] - xs[i]) * (m - i) / (j - i)
                d = abs(xs[m] - line)
                if d > worst:
                    worst, at = d, m
            if worst > tol:
                keep.add(at)
                stack += [(i, at), (at, j)]
        return keep
    n = len(xs)
    edges = [0] + [c for c in cuts if 0 < c < n] + [n]
    tol = TOL
    while True:
        keep = set()
        for a, e in zip(edges, edges[1:]):        # each shot is frames a..e-1; a cut is a one-frame jump
            keep |= simplify(a, e - 1, tol) if e - 1 > a else {a}
        pts = sorted(keep)
        if len(pts) <= MAX_POINTS or tol > 400:
            return pts
        tol = math.ceil(tol * 1.6)


def expr(p) -> str:
    """The crop's x for frame n: x0 + each straight stretch's slope over its frames, and the jump at each cut."""
    xs = p["xs"]
    if not xs:
        return "0"
    pts = _points(xs, p.get("cuts", []))
    parts = [f"{xs[pts[0]]:.1f}"]
    for a, b in zip(pts, pts[1:]):
        dx = xs[b] - xs[a]
        if abs(dx) < 0.05:
            continue
        span = b - a
        parts.append(f"{dx / span:.4f}*clip(n{-a:+d},0,{span})")
    hi = max(0, p["w"] - p["cw"])
    return f"clip({'+'.join(parts)},0,{hi})"


def graph(p, prefilter="") -> str:
    """The ffmpeg filter that draws a plan: from [0:v] to [v0], ready for the captions. Frames are counted from the
    clip's first moment, as in render._filter() and split._read(), so the picture stays in step with the sound."""
    W, H = split.W, split.H
    return (f"[0:v]{prefilter}fps={p['fps']}:start_time=0,format=yuv420p,crop={p['cw']}:{split._even(p['h'])}:'{expr(p)}':0,"
            f"scale={W}:{H},setsar=1[v0];")
