---
name: zernio-posting
description: Post PeakCut clips to YouTube, Instagram, TikTok, X, LinkedIn and Threads through Zernio (zernio.com), the recommended way to post from PeakCut. Use when someone asks an agent to set up posting, post a finished clip, or schedule clips from PeakCut.
---

# Posting PeakCut clips through Zernio

[Zernio](https://zernio.link/haziq-qasmi), PeakCut's sponsor, posts to YouTube, Instagram, TikTok, X, LinkedIn and Threads with one API
key. PeakCut uses it as its recommended way to post clips; registering your own developer apps stays available as
the alternative.

There are two ways an agent can post. Prefer the first: PeakCut then handles the upload, spacing, daily limits,
retries and the post status for you.

## Rules

- **Posting is public and can't be undone from here.** Confirm with the person which clip goes to which account,
  and when, before you post or schedule anything.
- **The key is a secret.** Read it from `ZERNIO_API_KEY` or ask the person to paste it into PeakCut themselves.
  Never print it, log it, put it in a URL, or write it into a tracked file.
- Zernio is optional. If the person doesn't want it, use PeakCut's own-apps setup (Settings, Connected apps).

## 1. Through a running PeakCut (recommended)

PeakCut runs at `http://127.0.0.1:8765` by default (`PEAKCUT_PORT`). With sign-in on (`PEAKCUT_ACCOUNTS=1`) these
calls need the person's signed-in session, so ask them to do the key step in the browser instead.

1. **Is Zernio set up?** `GET /api/zernio` answers `{"ready": true|false, "accounts": N, ...}`. It never returns
   the key.
2. **Add the key** (only if not ready): `PUT /api/zernio` with `{"key": "<the key>"}`. PeakCut checks it with
   Zernio first; a wrong key comes back as 400 with a plain message, and nothing is saved.
   On a computer without sign-in, `ZERNIO_API_KEY` in PeakCut's `.env` works too.
3. **Accounts:** `GET /api/accounts`. Zernio accounts have `"via": "zernio"` and a `platform` of `youtube`,
   `instagram`, `tiktok`, `twitter` (X), `linkedin` or `threads`. PeakCut checks Zernio for added or
   removed accounts by itself (at most every 30 seconds); `POST /api/zernio/sync` checks right now.
4. **Pick the clip:** `GET /api/jobs` lists videos; each has `id` and `clips`, each clip has `id` and `status`.
   Only clips with `"status": "done"` can be posted.
5. **Post or schedule:** `POST /api/posts` with
   `{"job": "<job id>", "clip": "<clip id>", "accounts": ["<account id>", ...], "now": true}`,
   or `"at": <Unix time>` instead of `"now"` to schedule it. Several accounts at once is fine.
6. **Follow it:** `GET /api/schedule?start=<unix>&end=<unix>` lists posts with `status`: `scheduled`, `posting`
   (Zernio is working on it), `posted` (with `url`) or `failed` (with `error`, in Zernio's words).

The title, caption and hashtags come from the clip (edit them in the clip editor, or with
`PATCH /api/jobs/<job id>/clips/<clip id>`). PeakCut adds `#Shorts` for YouTube and shortens the text for X and
Threads.

## 2. Straight to Zernio, for a clip file

When PeakCut isn't running, post an exported clip (`<data folder>/users/<user>/jobs/<job>/clips/*.mp4`, or a downloaded clip) with Zernio's REST API. All
calls go to `https://api.zernio.com/v2` with `Authorization: Bearer $ZERNIO_API_KEY`.

1. `GET /accounts?limit=100`: the accounts are in `data`; pick the `id` and `platform` of the account to post to.
   Skip accounts with `isEnabled: false` or a `status` of `disconnected` or `parked`. If `pagination.hasMore` is
   true, ask again with `cursor=<pagination.nextCursor>`.
2. `POST /media/uploads` with an `Idempotency-Key` header and `{"filename": "clip.mp4", "contentType": "video/mp4",
   "size": <bytes>}`: returns `id`, `uploadUrl` and `url`.
3. `PUT` the file's bytes to `uploadUrl` with `Content-Type: video/mp4` (no key on this request), then
   `POST /media/uploads/<id>/complete` to confirm it arrived.
4. `POST /posts` with an `Idempotency-Key` header (so a resend never posts twice) and:
   ```json
   {
     "content": "Caption with #hashtags",
     "mediaItems": [{"type": "video", "url": "<url>"}],
     "platforms": [{"platform": "youtube", "accountId": "<id>",
                    "platformOptions": {"title": "Up to 100 characters", "visibility": "public"}}],
     "scheduledFor": "2026-12-12T15:00:00Z"
   }
   ```
   - YouTube reads the video title from `platformOptions.title`, not the top-level `title`.
   - TikTok needs `platformOptions` with `privacyLevel`, `allowComment`, `allowDuet`, `allowStitch`,
     `contentPreviewConfirmed` and `expressConsentGiven`.
   - X allows 280 characters, Threads 500.
   - The answer is the post itself, with its `id`. If the answer is lost, send the very same body with the same
     key: the same key with a different body is refused (422 `idempotency_key_reused`).
5. `GET /posts/<post id>`: each entry in `platforms` has a `status` (`pending`, `processing`, `uploading`,
   `published`, `failed`), and `platformPostUrl` or `error.message`.

Errors come back as `{"error": {"code": "...", "message": "..."}}`: 401 is a wrong or missing key, 402/403 a plan
limit, 429 too many requests (wait and try again).

## More

- Zernio's own posting skill: https://zernio.com/.well-known/agent-skills/schedule-post.md
- All of Zernio's agent skills: https://zernio.com/.well-known/agent-skills/index.json
- API reference: https://docs.zernio.com and https://zernio.com/openapi.yaml (v2 migration guide: https://docs.zernio.com/resources/migrations/migrating-from-v1)
- How PeakCut does it: `studio/zernio.py`
