"""Posting through Zernio, the optional one-key way to post. A stand-in for Zernio runs on this machine, so nothing
is sent anywhere. Checks: without a key nothing changes; a wrong key is refused with a clear message and is not
kept; a good key brings in the accounts and is never shown back; each request carries the key and the right fields;
a clip goes through the post queue to Zernio and becomes posted with its link (or failed, with Zernio's reason);
accounts connected directly are never touched; removing the key takes its accounts away; the .env key is ignored
on a site with sign-in."""
import json, os, sys, tempfile, threading, time
from urllib.parse import parse_qs
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

GOOD, BAD = "zk_test_good_key_1234567890", "zk_test_wrong_key_000000000"
keyed = {}                                  # Idempotency-Key -> the body it was first used with
seen = []                                   # every request the stand-in got: (method, path, headers, body)
zstate = {"accounts": [
    {"id": "a" * 24, "platform": "youtube", "username": "mychannel", "displayName": "My Channel", "isActive": True},
    {"id": "b" * 24, "platform": "twitter", "username": "me_on_x", "isActive": True},
    {"id": "c" * 24, "platform": "linkedin", "username": "", "displayName": "Me at work", "isActive": True},
    {"id": "d" * 24, "platform": "pinterest", "username": "pins", "isActive": True},        # not offered: skipped
    {"id": "e" * 24, "platform": "tiktok", "username": "old", "isActive": False}],           # switched off: skipped
    "post_status": "pending", "post_error": ""}


class Zernio(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _handle(self):
        body = self._body()
        seen.append((self.command, self.path, dict(self.headers), body))
        if self.path.startswith("/upload/"):                      # the presigned address: no key needed
            return self._send(200, {})
        if self.headers.get("Authorization") != f"Bearer {GOOD}":
            return self._send(401, {"error": {"code": "unauthorized", "message": "Invalid API key"}})
        path, _, query = self.path.partition("?")
        if self.command == "GET" and path == "/v2/accounts":     # two to a page, so the cursor is followed
            at = int(parse_qs(query).get("cursor", ["0"])[0])
            rows = zstate["accounts"]
            more = at + 2 < len(rows)
            return self._send(200, {"data": rows[at:at + 2], "pagination": {"nextCursor": str(at + 2) if more else None, "hasMore": more}})
        if self.command == "POST" and path == "/v2/media/uploads":
            if not self.headers.get("Idempotency-Key"):
                return self._send(400, {"error": {"message": "Idempotency-Key is required"}})
            host = self.headers.get("Host")
            return self._send(201, {"id": "up1", "uploadUrl": f"http://{host}/upload/clip.mp4", "url": "https://media.example/clip.mp4", "expiresIn": 3600})
        if self.command == "POST" and path == "/v2/media/uploads/up1/complete":
            return self._send(200, {"id": "up1", "url": "https://media.example/clip.mp4", "status": "completed"})
        if self.command == "POST" and path == "/v2/posts":
            b = json.loads(body)
            if not b.get("platforms") or any("platformSpecificData" in x for x in b["platforms"]):
                return self._send(400, {"error": {"code": "unknown_field", "message": "bad platforms"}})
            ik = self.headers.get("Idempotency-Key")
            if not ik:
                return self._send(400, {"error": {"message": "Idempotency-Key is required"}})
            if ik in keyed and keyed[ik] != body:
                return self._send(422, {"error": {"code": "idempotency_key_reused", "message": "same key, different body"}})
            keyed[ik] = body
            if zstate.get("drop"):                                # the post is made, but the answer is lost on the way
                zstate["drop"] = False
                return self._send(502, {"error": {"message": "gateway"}})
            return self._send(201, {"id": "zpost1", "status": "scheduled", "platforms": [{**b["platforms"][0], "status": "pending"}]})
        if self.command == "GET" and path == "/v2/posts/zpost1":
            t = {"platform": "youtube", "status": zstate["post_status"]}
            if zstate["post_status"] == "published" and not zstate.get("no_link"):
                t["platformPostUrl"] = "https://www.youtube.com/shorts/abc"
            if zstate["post_error"]:
                t["error"] = {"message": zstate["post_error"]}
            return self._send(200, {"id": "zpost1", "platforms": [t]})
        return self._send(404, {"error": {"message": "not found"}})

    do_GET = do_POST = do_PUT = do_DELETE = _handle


srv = ThreadingHTTPServer(("127.0.0.1", 0), Zernio)
threading.Thread(target=srv.serve_forever, daemon=True).start()

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-zernio-")
os.environ["DATABASE_URL"] = ""
os.environ["ZERNIO_API_URL"] = f"http://127.0.0.1:{srv.server_port}/v2"
os.environ["ZERNIO_API_KEY"] = GOOD           # the owner's .env key: only for a site without sign-in
os.environ["PEAKCUT_ZERNIO"] = "1"
sys.path.insert(0, ".")
from studio import accounts, auth, config, ctx, db, posting, zernio   # noqa: E402
db.init()
fails = []


def check(n, ok, x=""):
    print(("PASS " if ok else "FAIL ") + n + (f"  {x}" if x and not ok else "")); ok or fails.append(n)


def raises(fn, *a):
    try:
        fn(*a)
    except Exception as e:  # noqa: BLE001
        return str(e)
    return ""


config.ACCOUNTS = True                        # a shared site: each person brings their own key
u, _ = auth._create("zernio@example.com", "Z", password_hash="x")
with ctx.as_user(u.id):
    # an account connected directly, the usual way: must never be touched by anything Zernio does
    accounts._put({"id": "direct1", "platform": "youtube", "name": "Direct channel", "added": time.time(), "token": "t"})

    st = zernio.status()
    check("without a key, Zernio is not ready", st["on"] and not st["ready"] and st["accounts"] == 0, str(st))
    check("on a site with sign-in, the owner's .env key is not used for others", zernio.key() == "")
    err = raises(zernio.post, {"platform": "youtube", "zid": "x"}, Path("nope.mp4"), "t", "c", "public", [], "a1")
    check("posting without a key says to add one", "Add your Zernio API key" in err, err)

    err = raises(zernio.save_key, "")
    check("an empty key is asked for", "Paste your Zernio API key" in err, err)
    err = raises(zernio.save_key, "has spaces in it")
    check("something that isn't a key is turned down before asking Zernio", "doesn't look like" in err, err)
    err = raises(zernio.save_key, BAD)
    check("a wrong key is refused, in plain words", "didn't accept the API key" in err, err)
    check("a wrong key is not kept", not zernio.status()["ready"])
    check("the refused key is not in the message", BAD not in err)

    st = zernio.save_key(GOOD)
    check("a good key is kept and Zernio is ready", st["ready"] and not st["from_env"], str(st))
    check("the key is never sent back, only its last four characters", GOOD not in json.dumps(st) and st["hint"] == "…" + GOOD[-4:], str(st))
    req = [s for s in seen if s[1].startswith("/v2/accounts")][-1]
    check("Zernio is asked with the key as a Bearer token", req[2].get("Authorization") == f"Bearer {GOOD}")
    accs = accounts.list_accounts()
    zs = {a["platform"]: a for a in accs if a["via"] == "zernio"}
    check("the Zernio accounts are brought in", set(zs) == {"youtube", "twitter", "linkedin"}, str(zs))
    check("networks PeakCut doesn't post to, and switched-off accounts, are left out", "pinterest" not in zs and "tiktok" not in zs)
    check("names read well", zs["youtube"]["name"] == "My Channel" and zs["twitter"]["name"] == "@me_on_x" and zs["linkedin"]["name"] == "Me at work", str(zs))
    check("X is called X", zs["twitter"]["label"] == "X")
    check("the direct account is still there, as it was", any(a["id"] == "direct1" and a["via"] == "" for a in accs))
    check("the key file is in the person's own folder, not shown anywhere else",
          json.loads((accounts._dir() / "zernio.json").read_text())["key"] == GOOD)
    check("the settings the page reads don't carry the key", GOOD not in json.dumps(accounts.public_settings()))
    yt_id = zs["youtube"]["id"]
    st = zernio.sync()
    check("refreshing keeps the same accounts with the same ids",
          {a["id"] for a in accounts.list_accounts() if a["via"] == "zernio"} == {a["id"] for a in zs.values()})

    # what is sent for each network
    yt, x = accounts.get(yt_id), accounts.get(zs["twitter"]["id"])
    b = zernio.build_post(yt, "https://m/clip.mp4", "T" * 150, "caption #tag", "unlisted", ["#gaming", "gaming", "clips"])
    check("YouTube: the title goes where Zernio reads it, cut to 100", b["platforms"][0]["platformOptions"]["title"] == "T" * 100)
    check("YouTube: visibility follows the streamer's setting", b["platforms"][0]["platformOptions"]["visibility"] == "unlisted")
    check("YouTube: tags without # and without repeats", b["tags"] == ["gaming", "clips"], str(b["tags"]))
    check("the right account and the clip as a video", b["platforms"][0]["accountId"] == "a" * 24 and b["mediaItems"] == [{"type": "video", "url": "https://m/clip.mp4"}])
    check("timed a few seconds ahead, in UTC", b["scheduledFor"].endswith("Z") and "publishNow" not in b)
    b = zernio.build_post(x, "https://m/c.mp4", "Title", "word " * 200, "public")
    check("X: the text fits in 280 characters", len(b["content"]) <= 280 and b["content"].startswith("Title"), str(len(b["content"])))
    b = zernio.build_post({"platform": "tiktok", "zid": "t1"}, "https://m/c.mp4", "Title", "cap", "private")
    psd = b["platforms"][0]["platformOptions"]
    check("TikTok: the settings TikTok requires are there", psd["privacyLevel"] == "SELF_ONLY" and psd["allowDuet"] and psd["expressConsentGiven"], str(psd))

    # a clip through the post queue
    clipdir = Path(os.environ["PEAKCUT_DATA"]) / "job1" / "clips"
    clipdir.mkdir(parents=True)
    (clipdir / "c1.mp4").write_bytes(b"\0" * 2048)
    job = {"id": "job1", "dir": str(clipdir.parent), "creator": "", "clips": [{"id": "c1", "status": "done", "file": "c1.mp4",
           "title": "Big moment", "description": "What happened", "hashtags": ["gaming"]}]}
    posting.jobs.get = lambda jid: job if jid == "job1" else None
    posting.jobs.save = lambda j: None
    posting.creators.log = lambda *a: None
    posting.alerts.notify = lambda *a, **k: None
    made = posting.enqueue(job, job["clips"][0], [yt_id, "direct1"], now=True)
    check("Zernio accounts and direct ones are queued side by side", len(made) == 2)
    p = next(m for m in made if m["account"] == yt_id)
    n0 = len(seen)
    posting._post(p)
    reqs = seen[n0:]
    check("the clip is uploaded to the address Zernio gave", any(r[0] == "PUT" and r[1] == "/upload/clip.mp4" and len(r[3]) == 2048 for r in reqs))
    check("...and confirmed with Zernio before the post is made", [r[1] for r in reqs if r[0] == "POST"] == ["/v2/media/uploads", "/v2/media/uploads/up1/complete", "/v2/posts"], str([r[1] for r in reqs]))
    check("the upload address gets no key", all("Authorization" not in r[2] for r in reqs if r[1].startswith("/upload/")))
    made_req = next(r for r in reqs if r[1] == "/v2/posts")
    body = json.loads(made_req[3])
    check("the post carries an Idempotency-Key, so a resend never posts twice", made_req[2].get("Idempotency-Key") == f"{p['id']}-0")
    check("the post goes to that one account, with the uploaded clip", body["platforms"][0]["accountId"] == "a" * 24 and body["mediaItems"][0]["url"] == "https://media.example/clip.mp4")
    check("the YouTube text ends with #Shorts", body["content"].rstrip().endswith("#Shorts"), body["content"])
    check("then it waits for Zernio", p["status"] == "posting" and p["processing"] and p["via"] == "zernio" and p["remote_id"] == "zpost1", str(p))
    posting.check_processing()
    check("still pending on Zernio: still posting", p["status"] == "posting")
    zstate["post_status"] = "published"
    posting.check_processing()
    check("once Zernio has posted it: posted, with its link", p["status"] == "posted" and p["url"] == "https://www.youtube.com/shorts/abc" and not p["processing"], str(p))
    posting._stats_for([p])     # views for Zernio posts are not looked up with YouTube: this must not fail
    check("views are not asked of YouTube for a Zernio post", p.get("views") is None)

    # Zernio fails it: the reason is shown
    p2 = dict(p, id="p2", status="posting", processing=True, url="", posted_at=None, uploaded_at=time.time())
    posting._posts.append(p2)
    zstate.update(post_status="failed", post_error="YouTube says this channel can't upload right now.")
    posting.check_processing()
    check("a post Zernio couldn't make fails, with Zernio's reason", p2["status"] == "failed" and "can't upload" in p2["error"], str(p2))
    posting.retry("p2")
    n0 = len(seen)
    posting._post(p2)
    again = next(r for r in seen[n0:] if r[1] == "/v2/posts")
    check("Retry sends it as a new post to Zernio, not the failed one again", again[2].get("Idempotency-Key") == "p2-1", str(again[2].get("Idempotency-Key")))

    # Zernio unreachable while posting: a clear message, and the queue tries again later
    real = config.ZERNIO_API
    config.ZERNIO_API = "http://127.0.0.1:9/v2"
    p3 = dict(p, id="p3", status="posting", processing=False, tries=0, remote_id="", url="")
    posting._posts.append(p3)
    posting._post(p3)
    config.ZERNIO_API = real
    check("Zernio out of reach: said plainly, and tried again later", p3["status"] == "scheduled" and "Couldn't reach Zernio" in (p3["error"] or ""), str(p3))

    # Zernio made the post but its answer never arrived: the retry sends the very same request, with no second upload
    p5 = dict(p, id="p5", status="posting", processing=False, tries=0, remote_id="", url="")
    p5.pop("zn", None)
    posting._posts.append(p5)
    zstate["drop"] = True
    posting._post(p5)
    check("answer lost: the post waits to try again", p5["status"] == "scheduled" and p5["tries"] == 1, str(p5))
    n0 = len(seen)
    time.sleep(1.1)
    posting._post(p5)
    again = seen[n0:]
    check("...the retry is one request, word for word the first, and no new upload", [r[1] for r in again] == ["/v2/posts"] and again[0][3] == keyed["p5-0"], str([r[1] for r in again]))
    check("...and it gets Zernio's post back", p5["remote_id"] == "zpost1" and p5["processing"], str(p5))
    check("...the kept request is cleared and never shown on the schedule", not p5.get("zn") and "zn" not in posting._row(p5, {}))
    p5.update(status="posted", processing=False, posted_at=time.time())

    # published before the network has a link (TikTok): the link is picked up later
    p6 = dict(p, id="p6", status="posted", processing=False, remote_id="zpost1", url="", posted_at=time.time())
    p6.pop("next_check", None)
    posting._posts.append(p6)
    zstate.update(post_status="published", post_error="", no_link=True)
    posting._zernio_links()
    check("posted with no link yet: still posted, asked again in a minute", p6["status"] == "posted" and not p6["url"] and 0 < p6["next_check"] - time.time() <= 61, str(p6))
    n0 = len(seen)
    posting._zernio_links()
    check("...not asked again before then", len(seen) == n0)
    zstate["no_link"] = False
    p6["next_check"] = 0
    posting._zernio_links()
    check("...and the link is saved once Zernio has it", p6["url"] == "https://www.youtube.com/shorts/abc" and "next_check" not in p6, str(p6))

    check("a YouTube post links to the Short, not the long-video page", zernio._link("youtube", "https://www.youtube.com/watch?v=sVDXr22V6vM") == "https://www.youtube.com/shorts/sVDXr22V6vM")
    check("...other networks' links are left as they are", zernio._link("instagram", "https://www.instagram.com/reel/abc/") == "https://www.instagram.com/reel/abc/")
    check("...and anything that isn't https is no link", zernio._link("youtube", "javascript:alert(1)") == "")

    p6["url"] = "https://www.youtube.com/watch?v=sVDXr22V6vM"
    posting._zernio_links()
    check("a post saved earlier with the long-video link is moved to the Short's link", p6["url"] == "https://www.youtube.com/shorts/sVDXr22V6vM", p6["url"])

    # the key changed on zernio.com: posting says so
    accounts._write("zernio.json", {"key": BAD})
    p4 = dict(p, id="p4", status="posting", processing=False, tries=0, remote_id="", url="")
    posting._posts.append(p4)
    posting._post(p4)
    check("a key Zernio no longer accepts: the post says to check it", "didn't accept the API key" in (p4["error"] or ""), str(p4))
    accounts._write("zernio.json", {"key": GOOD})

    # accounts removed on zernio.com leave PeakCut on the next refresh; direct ones stay
    zstate["accounts"] = zstate["accounts"][:1]
    zernio.sync()
    left = accounts.list_accounts()
    check("refresh drops accounts no longer on Zernio, keeps the rest",
          {a["platform"] for a in left if a["via"] == "zernio"} == {"youtube"} and any(a["id"] == "direct1" for a in left))

    # no button to press: accounts added or removed on zernio.com show up by themselves
    calls = lambda: sum(1 for x in seen if x[1].startswith("/v2/accounts"))
    zernio._looked.clear()
    zstate["accounts"] = zstate["accounts"] + [{"id": "f" * 24, "platform": "threads", "username": "newone", "isActive": True},
                                               {"id": "9" * 24, "platform": "linkedin", "username": "Sam undefined",
                                                "displayName": "Sam undefined", "isActive": True}]
    zernio.fresh()
    check("an account added on Zernio shows up without pressing anything",
          any(a["platform"] == "threads" and a["via"] == "zernio" for a in accounts.list_accounts()))
    check("a name Zernio sends as \"Sam undefined\" shows as \"Sam\"",
          any(a["name"] == "Sam" for a in accounts.list_accounts()), str([a["name"] for a in accounts.list_accounts()]))
    n = calls()
    zstate["accounts"] = zstate["accounts"][:1]
    zernio.fresh()
    check("Zernio is asked at most every 30 seconds", calls() == n)
    zernio._looked.clear()
    zernio.fresh()
    check("an account removed on Zernio goes away by itself",
          {a["platform"] for a in accounts.list_accounts() if a["via"] == "zernio"} == {"youtube"})
    import studio.accounts as _acc
    writes = []
    real_write = _acc._write
    _acc._write = lambda *a, **k: (writes.append(a[0]), real_write(*a, **k))[1]
    zernio._looked.clear()
    zernio.fresh()
    _acc._write = real_write
    check("when nothing changed on Zernio, nothing is rewritten (no page redraws for nothing)", "accounts.json" not in writes, str(writes))
    zernio._looked.clear()
    real_api = zernio.config.ZERNIO_API
    zernio.config.ZERNIO_API = "http://127.0.0.1:9"          # nothing listens there: Zernio unreachable
    zernio.fresh()
    zernio.config.ZERNIO_API = real_api
    check("Zernio unreachable: the accounts stay as they were, no error",
          {a["platform"] for a in accounts.list_accounts() if a["via"] == "zernio"} == {"youtube"})

    zernio.forget()
    left = accounts.list_accounts()
    check("removing the key takes its accounts away", not zernio.status()["ready"] and not any(a["via"] == "zernio" for a in left))
    check("removing the key leaves the direct account alone", [a["id"] for a in left] == ["direct1"], str(left))

# a computer without sign-in: the owner's key from .env works
config.ACCOUNTS = False
with ctx.as_user(auth.local_user().id if hasattr(auth, "local_user") else u.id):
    st = zernio.status()
    check("without sign-in, the .env key is used", st["ready"] and st["from_env"], str(st))
config.ZERNIO_ON = False
with ctx.as_user(u.id):
    check("PEAKCUT_ZERNIO=0 switches it off", not zernio.status()["ready"] and raises(zernio.save_key, GOOD) != "")

# several accounts on one network, through Zernio and through the person's own app, side by side
with ctx.as_user(u.id):
    accounts._put({"id": "ig_own", "platform": "instagram", "name": "@own_app", "added": time.time(), "token": "t"})
    zernio._keep_accounts([{"id": "b" * 24, "platform": "instagram", "username": "first_ig"},
                           {"id": "c" * 24, "platform": "instagram", "username": "second_ig"},
                           {"id": "d" * 24, "platform": "youtube", "displayName": "Second channel"}])
    igs = [a for a in accounts.list_accounts() if a["platform"] == "instagram"]
    check("two Instagram accounts through Zernio and one through an own app are all kept",
          sorted(a["name"] for a in igs) == ["@first_ig", "@own_app", "@second_ig"] and len({a["id"] for a in igs}) == 3, str(igs))
    check("...and each says how it posts", sorted(a["via"] for a in igs) == ["", "zernio", "zernio"])
    made = posting.enqueue(job, job["clips"][0], [a["id"] for a in igs], at=time.time() + 86400)
    check("one clip can go to all three at once, one post each", sorted(m["account"] for m in made) == sorted(a["id"] for a in igs), str(made))
    zernio._keep_accounts([{"id": "b" * 24, "platform": "instagram", "username": "first_ig"}])
    left = accounts.list_accounts()
    check("an account removed on Zernio goes, the others stay", {a["name"] for a in left if a["platform"] == "instagram"} == {"@first_ig", "@own_app"}
          and any(a["id"] == "direct1" for a in left), str(left))

# on this site: TikTok through Zernio is a real post (never a draft), and a Zernio error never holds up PeakCut's own YouTube
with ctx.as_user(u.id):
    config.ZERNIO_ON = True
    accounts._write("zernio.json", {"key": GOOD})
    zernio._keep_accounts([{"id": "7" * 24, "platform": "tiktok", "username": "tt_z"},
                           {"id": "8" * 24, "platform": "youtube", "displayName": "YT z"}])
    za = {a["platform"]: a for a in accounts.list_accounts() if a["via"] == "zernio"}
    check("a TikTok account through Zernio is never asked to reconnect for drafts", "reconnect" not in za["tiktok"], str(za))
    made = posting.enqueue(job, job["clips"][0], [za["tiktok"]["id"]], now=True)
    check("a TikTok post through Zernio is not a draft", made and not made[0].get("draft") and "tt" not in made[0], str(made))
    made = posting.enqueue(job, job["clips"][0], [za["youtube"]["id"]], now=True)
    real_post = zernio.post
    def _quota(*a, **k):
        raise zernio.ZernioError("Zernio said no: quotaExceeded")
    zernio.post = _quota
    posting._yt_pause[0] = 0
    posting._post(made[0])
    zernio.post = real_post
    check("a Zernio error that says quotaExceeded doesn't pause PeakCut's own YouTube posts", posting._yt_pause[0] == 0)
    check("...that post is tried again later, like any other", made[0]["status"] == "scheduled" and made[0]["tries"] == 1, str(made[0]))
    real_state = zernio.state
    asked = []
    def _still(pid):
        asked.append(pid)
        return "waiting", ""
    zernio.state = _still
    slow = dict(made[0], id="slow1", status="posting", processing=True, via="zernio", remote_id="zslow", uploaded_at=time.time() - 3600)
    slow.pop("next_check", None)
    posting._check_zernio([slow])
    posting._check_zernio([slow])
    check("a post Zernio is slow with is asked about every five minutes, not every 20 seconds", asked == ["zslow"], str(asked))
    zernio.state = lambda pid: ("posted", "")
    slow["next_check"] = 0
    posting._check_zernio([slow])
    check("...and becomes posted when Zernio is done", slow["status"] == "posted" and "next_check" not in slow, str(slow))
    zernio.state = real_state

srv.shutdown()
print("\nALL PASS" if not fails else f"\n{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
