"""Updating a copy whose files were changed by hand: the changes are saved, the new version always goes in, and the
changes come back on top when they fit. Runs on throwaway git folders; nothing is downloaded and nothing restarts."""
import json, os, shutil, stat, subprocess, sys, tempfile
from pathlib import Path
top = Path(tempfile.mkdtemp(prefix="pc-own-"))
os.environ.update(PEAKCUT_DATA=str(top / "data0"), PEAKCUT_UPDATE_CHECK="1", DATABASE_URL="", PEAKCUT_AI_KEY="", PEAKCUT_AI_MODELS="",
                  GIT_CONFIG_GLOBAL=str(top / "none"), GIT_CONFIG_NOSYSTEM="1")      # like a PC where git was never set up
sys.path.insert(0, ".")
from studio import config, updates as u
fails = []
def check(n, got, want=True):
    ok = got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)

def git(d, *a):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=d, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()

LINES = [f"line {i}" for i in range(30)]
def write(d, name, text):
    f = d / name; f.parent.mkdir(parents=True, exist_ok=True); f.write_bytes(text.encode("utf-8"))
def read(d, name):
    f = d / name; return f.read_bytes().decode("utf-8").replace("\r\n", "\n") if f.exists() else None

src = top / "src"; src.mkdir()
git(src, "init", "-q"); git(src, "checkout", "-q", "-b", "main")
write(src, "app.py", "\n".join(LINES) + "\n"); write(src, "other.py", "other\n"); write(src, "requirements.txt", "a\n"); write(src, ".gitignore", ".env\n")
git(src, "add", "-A"); git(src, "commit", "-qm", "one"); OLD = git(src, "rev-parse", "HEAD")
write(src, "app.py", "\n".join(["line 0 NEW"] + LINES[1:]) + "\n"); write(src, "brand new.py", "official\n")
write(src, "widget", "official\n"); write(src, "pack/one.py", "official\n")
git(src, "add", "-A"); git(src, "commit", "-qm", "two"); NEW = git(src, "rev-parse", "HEAD")

real_starts, n = u._starts_ok, 0
def copy(change, starts=lambda d: True):
    """A copy on the old version, changed by hand, then updated. (folder, did it change, the error, what was recorded)"""
    global n; n += 1
    d = top / f"c{n}"; git(top, "clone", "-q", str(src), str(d)); git(d, "reset", "-q", "--hard", OLD)
    change(d)
    config.ROOT, config.DATA_DIR = d, top / f"data{n}"; config.DATA_DIR.mkdir()
    u.RUNNING = u.current()
    def go():
        if not starts(d): raise RuntimeError("The new version did not start, so the one you had was kept.")
    u._starts_ok = go
    did = err = None
    try: did = u._download()
    except Exception as e: err = str(e)
    u.RUNNING = u.current()
    return d, did, err, u._own()
at = lambda d: git(d, "rev-parse", "HEAD")
mine_end = "\n".join(LINES + ["my line"]) + "\n"
mine_top = "\n".join(["line 0 MINE"] + LINES[1:]) + "\n"

d, did, err, own = copy(lambda d: write(d, "mine.py", "hi\n"))
check("only a new file of their own: updated, file untouched", (did, err, at(d) == NEW, read(d, "mine.py"), own), (True, None, True, "hi\n", None))

d, did, err, own = copy(lambda d: write(d, "app.py", mine_end))
check("an edit that fits: updated", (did, err, at(d) == NEW), (True, None, True))
check("...with both the new line and theirs", read(d, "app.py"), "\n".join(["line 0 NEW"] + LINES[1:] + ["my line"]) + "\n")
check("...and it says the changes are in place", own and own["kept"], True)
check("...saved as well", read(Path(own["folder"]), "files/app.py"), mine_end)
write(src, "third.py", "3\n"); git(src, "add", "-A"); git(src, "commit", "-qm", "three"); THREE = git(src, "rev-parse", "HEAD")
import time; time.sleep(1.1)
check("...and the next update works the same", (u._download(), at(d) == THREE, "my line" in read(d, "app.py")), (True, True, True))
NEW = THREE

d, did, err, own = copy(lambda d: write(d, "app.py", mine_top))
check("an edit that clashes: updated to the clean new version", (did, err, at(d) == NEW, read(d, "app.py").split("\n")[0], git(d, "status", "--porcelain")), (True, None, True, "line 0 NEW", ""))
check("...it says so, and theirs is saved", (own["kept"], read(Path(own["folder"]), "files/app.py")), (False, mine_top))

def commit(d):
    write(d, "app.py", mine_end); write(d, "extra.py", "x\n"); git(d, "add", "-A"); git(d, "commit", "-qm", "mine")
d, did, err, own = copy(commit)
check("a commit of their own: updated, changes back on top", (did, err, at(d) == NEW, "my line" in read(d, "app.py"), read(d, "extra.py"), own["kept"]), (True, None, True, True, "x\n", True))
check("...and the commit itself is still in git", "mine" in git(d, "log", "--format=%s", git(d, "for-each-ref", "--format=%(objectname)", "refs/peakcut")))

d, did, err, own = copy(lambda d: write(d, "app.py", mine_end), starts=lambda d: "my line" not in read(d, "app.py"))
check("can't start with their change: the new version without it", (did, err, at(d) == NEW, "my line" in read(d, "app.py"), own["kept"]), (True, None, True, False, False))

def messy(d):
    write(d, "app.py", mine_end); (d / "other.py").unlink(); write(d, "brand new.py", "my own\n"); write(d, ".env", "KEY=1\n")
d, did, err, own = copy(messy, starts=lambda d: False)
check("the new version itself can't start: an error, and everything as it was",
      (did, "did not start" in (err or ""), at(d) == OLD, read(d, "app.py") == mine_end, read(d, "other.py"), read(d, "brand new.py"), read(d, ".env")),
      (None, True, True, True, None, "my own\n", "KEY=1\n"))

d, did, err, own = copy(lambda d: (write(d, "brand new.py", "my own\n"), write(d, ".env", "KEY=1\n")))
check("their new file has the name of one in the update: updated, theirs saved, .env kept",
      (did, err, read(d, "brand new.py"), read(Path(own["folder"]), "files/brand new.py"), own["kept"], read(d, ".env")), (True, None, "official\n", "my own\n", False, "KEY=1\n"))

for starts in (True, False):
    d, did, err, own = copy(lambda d: (write(d, "widget/personal.txt", "mine\n"), write(d, "pack", "mine too\n")), starts=lambda d: starts)
    if starts:
        check("their folder where a new file goes, their file where a new folder goes: updated, both saved",
              (did, err, read(d, "widget"), read(d, "pack/one.py"), read(Path(own["folder"]), "files/widget/personal.txt"), read(Path(own["folder"]), "files/pack")),
              (True, None, "official\n", "official\n", "mine\n", "mine too\n"))
    else:
        check("...and put back when the new version can't start", (did, at(d) == OLD, read(d, "widget/personal.txt"), read(d, "pack")), (None, True, "mine\n", "mine too\n"))

d, did, err, own = copy(lambda d: None)
check("nothing changed: a plain update", (did, err, at(d) == NEW, own, (config.DATA_DIR / "my-changes").exists()), (True, None, True, None, False))
check("...and nothing left to do after it", u._download(), False)

u._git, real_git = (lambda *a, **k: (_ for _ in ()).throw(RuntimeError("disk full")) if "stash" in a else real_git(*a, **k)), u._git
d, did, err, own = copy(lambda d: write(d, "app.py", mine_end))
check("the changes can't be saved: nothing is updated or lost", (did, "couldn't be saved" in (err or ""), at(d) == OLD, read(d, "app.py") == mine_end), (None, True, True, True))
u._git = real_git

print("ALL PASSED" if not fails else f"{len(fails)} failed")
def rw(f, p, _): os.chmod(p, stat.S_IWRITE); f(p)
shutil.rmtree(top, onerror=rw)
sys.exit(1 if fails else 0)
