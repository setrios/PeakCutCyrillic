"""The picture of a streamer's stream in their Setup, to see and set where their camera is.

Streamers move their camera, so the picture is taken anew each time Setup is opened (and by the New picture button),
from the newest footage there is:

  1. a recording that is running: the piece being written now, so the stream as it was a few seconds ago;
  2. they are live but not being recorded: their live stream is opened just for this;
  3. otherwise their newest video or recording.

The picture is kept in the streamer's folder (cam-frame.jpg) with when and where it was taken (cam-frame.json).
"Find it again" looks for the camera in the same newest footage (footage())."""
import json
import os
import tempfile
import threading
import time
from pathlib import Path

from . import adskip, creators, ctx, facecam, jobs, live, media, profiles

WAIT = 75             # seconds a live stream gets to show a picture (Twitch plays about 30 seconds of ads first)
PIECE = 10            # seconds of a live stream looked at to find the camera in it
_locks, _guard = {}, threading.Lock()
_streams = threading.BoundedSemaphore(4)      # live streams opened at once for this, whole server


def picture(cid) -> Path:
    return creators.root(cid) / "cam-frame.jpg"


def about(cid) -> dict:
    """When (at) and where ("recording", "live" or "video") the kept picture was taken; at is 0 when it isn't known."""
    try:
        d = json.loads(picture(cid).with_suffix(".json").read_text(encoding="utf-8"))
        return {"at": float(d["at"]), "from": str(d["from"])}
    except (OSError, ValueError, KeyError, TypeError):
        return {"at": 0.0, "from": "video"}


def _snap(cid, before, where, at=None, pick=(), timeout=60) -> dict:
    """One picture from what `before` opens, put in place in one step so a page never gets half of it."""
    out = picture(cid)
    new = out.with_name(f"cam-frame.{os.getpid()}.{threading.get_ident()}.new.jpg")
    cmd = ["ffmpeg", "-y", "-v", "error", *before, "-an", *pick, "-vf", "scale=1280:720", "-q:v", "4", str(new)]
    try:
        media.run(adskip.prepare(cmd), timeout=timeout)
        if not new.is_file() or not new.stat().st_size:
            raise RuntimeError("no picture in it")
        for last in (False, False, False, True):       # Windows refuses while a page is being sent the old one
            try:
                new.replace(out)
                break
            except PermissionError:
                if last:
                    raise
                time.sleep(0.2)
    finally:
        new.unlink(missing_ok=True)
    info = {"at": round(at or time.time(), 1), "from": where}
    out.with_suffix(".json").write_text(json.dumps(info), encoding="utf-8")
    return info


def _pieces(cid) -> list:
    """The running recording's pieces, newest first (the first is still being written), or nothing."""
    s = live.active_for(cid)
    out = []
    for p in sorted(s.buf.glob("p*.ts"), reverse=True) if s else []:
        try:
            st = p.stat()
        except OSError:            # its footage was let go a moment ago
            continue
        if st.st_size:
            out.append((p, st.st_mtime))
    return out


def _live_address(c) -> str:
    """Where ffmpeg can read the streamer's live stream, or "" when they are offline. Raises live.NotLive when a
    channel says it's live but its stream can't be opened."""
    urls = list(dict.fromkeys(u for u in [c.get("channel"), *(c.get("channels") or {}).values()] if u))
    failed = None
    for url in urls:
        if not profiles.live_shared(profiles.platform_of(url), url).get("live"):
            continue
        try:
            return live.resolve(live.normalize(url))["urls"][0]
        except live.NotLive as e:
            failed = e
    if failed:
        raise failed
    return ""


def _open(address, back=1) -> list:
    """ffmpeg's options to read a live stream, starting `back` pieces from its newest one. Twitch's ads are left out."""
    return (["-live_start_index", str(-back)] if ".m3u8" in address else []) + ["-i", adskip.url(address)]


def _from_live(cmd):
    """Run an ffmpeg command that reads a live stream, unless enough of them run already."""
    if not _streams.acquire(timeout=10):
        raise RuntimeError("Too many live streams are being opened at once.")
    try:
        return cmd()
    finally:
        _streams.release()


def take(c) -> dict:
    """Take a new picture: {"at", "from", "missed"}. "missed" is True when they are live but their stream couldn't be
    opened, so an older picture has to do. When there is no picture at all, "at" is 0 and "from" is empty."""
    cid = c["id"]
    with _guard:
        lock = _locks.setdefault((ctx.uid(), cid), threading.Lock())
    asked = time.time()
    with lock:
        have = about(cid)
        if picture(cid).is_file() and have["from"] != "video" and have["at"] >= asked:
            return {**have, "missed": False}           # two pages asked at once: the first one's picture does for both
        for p, at in _pieces(cid)[:4]:
            try:            # only key frames are read, each over the one before, so the last one stays
                return {**_snap(cid, ["-skip_frame", "nokey", "-i", str(p)], "recording", at, ("-fps_mode", "passthrough", "-update", "1")),
                        "missed": False}
            except (RuntimeError, OSError):            # just begun, nothing to see in it yet: the one before it
                continue
        missed = False
        if not live.active_for(cid):
            try:
                address = _live_address(c)
                if address:
                    return {**_from_live(lambda: _snap(cid, _open(address), "live", pick=("-frames:v", "1"), timeout=WAIT)), "missed": False}
            except Exception:  # noqa: BLE001 - a platform that hiccups must not cost the picture from their videos
                missed = True
        for path, at in jobs.footage_of(cid, 4):
            if picture(cid).is_file() and have["at"] + 0.1 >= at:
                break                                  # the picture kept is newer than their newest video
            try:
                middle = facecam._duration(path) / 2
                return {**_snap(cid, ["-ss", f"{middle:.2f}", "-i", path], "video", at, ("-frames:v", "1")), "missed": missed}
            except Exception:  # noqa: BLE001 - a file that can't be read: the next newest
                continue
        if picture(cid).is_file():
            return {**have, "missed": missed}
        return {"at": 0.0, "from": "", "missed": missed}


def find(c):
    """Look for the streamer's camera again, in the newest footage, and take a new picture of it: (the box, or None when
    there's no separate camera; the picture, as take()). Raises LookupError when there is no footage to look in."""
    cid = c["id"]
    now = [str(p) for p, _ in _pieces(cid)[:6]]
    now = now[1:] or now                  # the first is still being written: left out, unless the recording just began
    if now:
        return facecam.find(now, 12), take(c)
    with tempfile.TemporaryDirectory(prefix="peakcut-cam-") as t:
        if not live.active_for(cid):
            try:
                address = _live_address(c)
                if address:
                    piece = Path(t) / "now.ts"
                    cmd = ["ffmpeg", "-y", "-v", "error", *_open(address, 4), "-map", "0:v:0", "-t", str(PIECE), "-c", "copy",
                           "-f", "mpegts", str(piece)]
                    _from_live(lambda: media.run(adskip.prepare(cmd), timeout=WAIT))
                    # the picture comes from the same few seconds: the stream (and its ads) is opened only once
                    pic = _snap(cid, ["-skip_frame", "nokey", "-i", str(piece)], "live", pick=("-fps_mode", "passthrough", "-update", "1"))
                    return facecam.find([str(piece)], 12), {**pic, "missed": False}
            except Exception:  # noqa: BLE001 - their stream can't be opened: their videos, as when they are offline
                pass
        files = [p for p, _ in jobs.footage_of(cid, 6)]
        if not files:
            raise LookupError("Nothing to look in yet.")
        return facecam.find(files, 12), take(c)
