"""The Trash: what is deleted waits here for config.TRASH_DAYS days, so a mistake can be undone, then goes for good.

Three kinds of thing can be in it, and nothing is copied: every file stays on the same disk, so putting something in
the Trash and taking it out are instant, even for a recording of several hours.
- "clip": moved from its video's "clips" list to its "trash" list. Its files stay beside the other clips.
- "video": a whole video with its clips, kept aside in jobs._trashed, so no list, page or background work sees it.
- "file": a video's full file, when its clips were kept. The file (and a recording's stream pieces) is moved into the
  video's own "trash" folder, so the video reads as deleted while its clips stay.
Emptying, by hand or when the days are up, deletes the files for good. Something still being made can't be deleted."""
import os
import shutil
import time
import traceback
from pathlib import Path

from . import config, creators, ctx, jobs, live

FOLDER = "trash"                         # in a video's folder: its full file, while that is in the Trash
VIDEO_EXT = (".mp4", ".mkv", ".webm", ".mov", ".m4v", ".ts", ".flv", ".m4a", ".wav", ".part", ".ytdl")
STREAM_DIRS = ("buffer", "pieces", "segments", "chunks")
KINDS = ("clip", "video", "file")


class Busy(Exception):
    """Something is still being worked on."""


def busy(job) -> bool:
    """Still being made or recorded, or one of its clips is being made again."""
    return job["status"] in ("queued", "running", "live") or job["id"] in live.SESSIONS \
        or any(c.get("status") in ("queued", "rendering") for c in job.get("clips", []))


def _mine() -> dict:
    with jobs._lock:
        return jobs._trashed.setdefault(ctx.uid(), {})


def _days() -> float:
    return float(config.TRASH_DAYS)


# ---------------------------------------------------------------- putting things in
def clip(jid: str, cid: str) -> bool:
    """One clip into the Trash. The video and its other clips stay."""
    job = jobs.get(jid)
    c = next((x for x in job["clips"] if x["id"] == cid), None) if job else None
    if not c:
        return False
    if c.get("status") in ("queued", "rendering"):
        raise Busy("This clip is still being made. Wait for it to finish first.")
    with jobs._lock:
        pos = job["clips"].index(c)
        job["clips"] = [x for x in job["clips"] if x is not c]
        c.update(trashed=time.time(), trash_pos=pos)
        job.setdefault("trash", []).append(c)
    jobs.save(job)
    ctx.bump()
    return True


def video(jid: str, came_from: str = "") -> bool:
    """A whole video and its clips into the Trash. came_from: the streamer it was filed under, when they were deleted
    too (it comes back under no streamer)."""
    job = jobs.get(jid)
    if not job:
        return False
    if busy(job):
        raise Busy("This is still being worked on. Stop it or wait for it to finish first.")
    job["trashed"] = time.time()
    if came_from:
        job["trash_from"] = came_from
    jobs.save(job)
    with jobs._lock:
        jobs._jobs.pop(jid, None)
        jobs._by_user.get(job["user"], {}).pop(jid, None)
        jobs._trashed.setdefault(job["user"], {})[jid] = job
    ctx.bump()
    return True


def video_file(jid: str) -> bool:
    """A video's full file into the Trash, keeping the clips made from it: they stay listed under the video's name.
    A video with no clips goes into the Trash whole."""
    job = jobs.get(jid)
    if not job:
        return False
    if not [c for c in job.get("clips", []) if c.get("status") != "dropped"]:
        return video(jid)
    if busy(job):
        raise Busy("This is still being worked on. Stop it or wait for it to finish first.")
    if job.get("video_trash"):
        return True                                 # already there
    d = Path(job["dir"])
    bin_ = d / FOLDER
    _move([f for f in d.iterdir() if (f.is_file() and f.suffix.lower() in VIDEO_EXT)
           or (f.is_dir() and f.name in STREAM_DIRS)], bin_)
    job["video_trash"] = {"at": time.time(), "source_path": job.get("source_path") or "",
                          "was_deleted": bool(job.get("video_deleted"))}
    job.update(video_deleted=True, source_path="")
    jobs.save(job)
    ctx.bump()
    return True


def _move(files: list, to: Path):
    """Move these into another folder of the same video: all of them, or none. Windows refuses to move a file that is
    open somewhere (the video is playing, for example): what had moved already is then put back."""
    new = not to.exists()
    to.mkdir(exist_ok=True)
    done = []
    try:
        for f in files:
            if (to / f.name).is_dir():
                shutil.rmtree(to / f.name, ignore_errors=True)
            os.replace(f, to / f.name)
            done.append(f)
    except OSError:
        for f in done:
            os.replace(to / f.name, f)
        if new:
            shutil.rmtree(to, ignore_errors=True)
        raise Busy("The video's file is open somewhere, for example playing in another tab. Close it and try again.")


# ---------------------------------------------------------------- what is in it
def _size(p: Path) -> int:
    if p.is_file():
        return p.stat().st_size
    total = 0
    for root, _dirs, files in os.walk(p):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def _clip_files(job, c) -> list:
    d = Path(job["dir"]) / "clips"
    names = [c.get("file"), c.get("cover"), (c.get("full") or {}).get("file")]
    if c.get("src") and Path(c["src"]).name.startswith(f"{c['id']}.src"):
        names.append(Path(c["src"]).name)
    return [d / Path(str(n)).name for n in names if n]


def _url(job, name) -> str:
    return f"/api/trash/media/{job['id']}/{name}" if name and (Path(job["dir"]) / "clips" / name).is_file() else ""


def _cover(job) -> str:
    for c in job.get("clips") or []:
        u = _url(job, c.get("cover"))
        if u:
            return u
    return _url(job, "thumb.jpg")


def items(sizes: bool = True) -> list:
    """Everything of this person's in the Trash, newest first, with when each goes for good. sizes: how much room
    each takes (reads the disk; left out when only the times are needed)."""
    out, days = [], _days() * 86400
    if not sizes:
        _size_of = lambda p: 0   # noqa: E731
    else:
        _size_of = _size
    name = lambda j: j.get("title") or (j.get("source") or {}).get("name") or "Untitled video"   # noqa: E731
    for job in list(_mine().values()):
        n = len([c for c in job.get("clips", []) if c.get("status") != "dropped"])
        out.append({"kind": "video", "video": job["id"], "clip": "", "title": name(job), "of": job.get("trash_from") or "",
                    "clips": n, "live": job.get("kind") == "live", "cover": _cover(job), "play": "",
                    "at": job["trashed"], "gone": job["trashed"] + days, "size": _size_of(Path(job["dir"]))})
    for job in jobs.list_jobs():
        for c in job.get("trash") or []:
            out.append({"kind": "clip", "video": job["id"], "clip": c["id"], "title": c.get("title") or c.get("hook") or "Clip",
                        "of": name(job), "clips": 0, "live": job.get("kind") == "live", "cover": _url(job, c.get("cover")),
                        "play": _url(job, c.get("file")), "len": round(float(c.get("end", 0)) - float(c.get("start", 0)), 1),
                        "at": c["trashed"], "gone": c["trashed"] + days,
                        "size": sum(_size_of(f) for f in _clip_files(job, c) if f.is_file())})
        vt = job.get("video_trash")
        if vt:
            out.append({"kind": "file", "video": job["id"], "clip": "", "title": name(job), "of": "", "clips": 0,
                        "live": job.get("kind") == "live", "cover": _cover(job), "play": "", "at": vt["at"],
                        "gone": vt["at"] + days, "size": _size_of(Path(job["dir"]) / FOLDER)})
    return sorted(out, key=lambda x: -x["at"])


def videos() -> list:
    """This person's whole videos in the Trash (their jobs)."""
    return list(_mine().values())


def count() -> int:
    """How many things are in this person's Trash (for the menu), without touching the disk."""
    n = len(_mine())
    for job in jobs.list_jobs():
        n += len(job.get("trash") or []) + bool(job.get("video_trash"))
    return n


def media_path(jid: str, name: str):
    """A picture or clip of something in the Trash (or of a video that has things in it), or None."""
    job = jobs.get(jid) or _mine().get(jid)
    if not job:
        return None
    f = Path(job["dir"]) / "clips" / name
    return f if f.is_file() else None


# ---------------------------------------------------------------- taking things out
def restore(kind: str, jid: str, cid: str = "") -> bool:
    """Put something back where it was. False when it is not in the Trash."""
    if kind == "video":
        with jobs._lock:
            job = _mine().pop(jid, None)
            if not job:
                return False
            job.pop("trashed", None)
            job.pop("trash_from", None)
            if job.get("creator") and not creators.get(job["creator"]):
                job["creator"] = None                   # its streamer was deleted since: it comes back under no streamer
            jobs._jobs[jid] = job
            jobs._by_user.setdefault(job["user"], {})[jid] = job
        jobs.save(job)
        return True
    job = jobs.get(jid)
    if not job:
        return False
    if kind == "clip":
        with jobs._lock:
            c = next((x for x in job.get("trash") or [] if x["id"] == cid), None)
            if not c or any(x["id"] == cid for x in job["clips"]):
                return False
            job["trash"] = [x for x in job["trash"] if x is not c]
            if not job["trash"]:
                job.pop("trash")
            pos = min(int(c.pop("trash_pos", len(job["clips"]))), len(job["clips"]))
            c.pop("trashed", None)
            job["clips"] = job["clips"][:pos] + [c] + job["clips"][pos:]
        jobs.save(job)
        return True
    if kind == "file":
        vt = job.get("video_trash")
        if not vt:
            return False
        d = Path(job["dir"])
        bin_ = d / FOLDER
        if bin_.is_dir():
            _move([f for f in bin_.iterdir() if not (d / f.name).exists()], d)
        shutil.rmtree(bin_, ignore_errors=True)
        job.pop("video_trash", None)
        job.update(source_path=jobs._remap(vt.get("source_path") or "", d), video_deleted=bool(vt.get("was_deleted")))
        jobs.save(job)
        return True
    return False


def forget(kind: str, jid: str, cid: str = "") -> bool:
    """Delete something in the Trash for good. False when it is not in the Trash."""
    if kind == "video":
        with jobs._lock:
            job = _mine().pop(jid, None)
        if not job:
            return False
        shutil.rmtree(job["dir"], ignore_errors=True)
        ctx.bump()
        return True
    job = jobs.get(jid)
    if not job:
        return False
    if kind == "clip":
        with jobs._lock:
            c = next((x for x in job.get("trash") or [] if x["id"] == cid), None)
            if not c:
                return False
            job["trash"] = [x for x in job["trash"] if x is not c]
            if not job["trash"]:
                job.pop("trash")
        jobs.save(job)
        from . import account
        account.remove_clip_files(job, c)
        return True
    if kind == "file":
        if not job.get("video_trash"):
            return False
        shutil.rmtree(Path(job["dir"]) / FOLDER, ignore_errors=True)
        job.pop("video_trash", None)
        jobs.save(job)
        return True
    return False


def empty() -> int:
    """Delete everything in this person's Trash for good. Returns how many things went."""
    return sum(bool(forget(x["kind"], x["video"], x["clip"])) for x in items(sizes=False))


def drop_user(uid: str):
    """An account is being deleted: its folder goes whole, so only forget what is kept aside here."""
    with jobs._lock:
        jobs._trashed.pop(uid, None)


def purge() -> int:
    """Delete for good whatever has been in anyone's Trash longer than config.TRASH_DAYS. Returns how many."""
    n, cut = 0, time.time() - _days() * 86400
    with jobs._lock:
        users = set(jobs._trashed) | {j["user"] for j in jobs._jobs.values()}
    for uid in users:
        with ctx.as_user(uid):
            for x in items(sizes=False):
                if x["at"] < cut:
                    try:
                        n += bool(forget(x["kind"], x["video"], x["clip"]))
                    except Exception:  # noqa: BLE001 - tried again at the next pass
                        traceback.print_exc()
    return n
