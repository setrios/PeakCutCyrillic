"""A streamer's posts can name them: from their channel link, once, and only when it is turned on (it is for a new
streamer; one made before the setting existed keeps posting as before)."""
import os, sys, tempfile
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-credit-"); os.environ["DATABASE_URL"] = ""
sys.path.insert(0, ".")
from studio import creators, ctx, posting   # noqa: E402
fails = []


def check(n, got, want=True):
    ok = got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)


def line(url, footer="", uploader="", on=True, name="x"):
    return posting.credit_line({"name": name, "channel": url, "channels": {}, "post_footer": footer, "post_credit": on}, uploader)


check("a YouTube channel is credited by its @handle", line("https://www.youtube.com/@TypicalGamer"), "🎥 Credit: @TypicalGamer")
check("...from its live page too", line("https://www.youtube.com/@TypicalGamer/live"), "🎥 Credit: @TypicalGamer")
check("a Twitch channel by its name and site", line("https://www.twitch.tv/some_streamer"), "🎥 Credit: some_streamer on Twitch")
check("a Kick channel too", line("https://kick.com/some-streamer?ref=1"), "🎥 Credit: some-streamer on Kick")
for u in ("https://www.twitch.tv/videos/123456", "https://www.twitch.tv/directory/category/x", "https://clips.twitch.tv/Funny-Clip/x", "https://kick.com/video/abc", "https://notwitch.tv/bob"):
    check(f"{u} is not taken for a channel", line(u, uploader="Carry"), "🎥 Credit: Carry")
check("no link and no channel name: their name in PeakCut", line("", name="Kai"), "🎥 Credit: Kai")
check("turned off: no line", line("https://www.youtube.com/@TypicalGamer", on=False), "")

clip = {"description": "His first chase went so wrong", "hashtags": ["gta6"]}
c = {"name": "x", "channel": "https://www.youtube.com/@Kai", "post_footer": "", "post_credit": True}
check("it sits between the description and the hashtags", posting._caption(clip, c), "His first chase went so wrong\n\n🎥 Credit: @Kai\n\n#gta6")
check("not said twice when the person's own line names them", posting._caption(clip, dict(c, post_footer="Clipped from @kai, go watch")).lower().count("kai"), 1)
check("...but another name that starts the same is not them", "Credit: @Kai" in posting._caption(clip, dict(c, post_footer="With Kaiser")), True)

with ctx.as_user("u_local"):
    new = creators.create({"name": "New one", "channel": "https://www.youtube.com/@New"})
    check("a new streamer is credited", creators.get(new["id"])["post_credit"], True)
    creators.update(new["id"], {"post_credit": False})
    check("...until it is turned off", creators.get(new["id"])["post_credit"], False)
check("a streamer made before the setting posts as before", posting._caption(clip, {**creators.DEFAULTS, "channel": "https://www.youtube.com/@Kai"}), "His first chase went so wrong\n\n#gta6")

print("ALL PASSED" if not fails else f"{len(fails)} failed")
import shutil; shutil.rmtree(os.environ["PEAKCUT_DATA"], ignore_errors=True)   # noqa: E402,E702
sys.exit(1 if fails else 0)
