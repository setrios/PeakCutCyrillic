# PeakCutCyrillic

Turns long videos and live streams into vertical (9:16) clips with captions. Runs on your own computer or server and
uses your own AI key.

This is an unofficial fork of [PeakCut](https://github.com/haziqahmedqasmi/PeakCut). It is not run or endorsed by the
original project. The app itself still shows the name PeakCut.

## Differences from the original

Compared with the original project as of 22 December 2026, which is merged into this repository.

| Area | In this version |
|---|---|
| Speech | One model hears both Russian and Ukrainian, also when a speaker switches between them. The original has a different model that hears Russian but not Ukrainian. |
| Review | A full-screen feed of new clips, one at a time. Scroll on to keep a clip, swipe left to move it to the Trash, hold a side of the video to play it at 2x. |
| Trash | Deleted clips and videos can be restored for 7 days. The original deletes them at once. |
| Streamer cam | Setup takes a new picture of the stream each time it is opened, to set where the camera is. |
| Sound and picture | Both are cut on one clock. This fixes clips from recorded streams whose picture ran ahead of the sound. |
| Video encoding | Uses an AMD graphics card when there is one. The original uses Intel graphics or the processor. |
| Updates | The app looks for new versions in the repository it was cloned from. |
| Removed | Sponsor messages, referral links, and the Star, Support and Send feedback buttons. |

## What it does

- **Clips from videos.** Takes a YouTube, Twitch or Kick link, or an uploaded file. Writes down what is said, asks an AI
  model which moments to clip, and makes each clip with captions, a heading, a title, a description and hashtags. The
  number of clips, their length and the lowest score can be set or left to the AI.
- **Clips from live streams.** Records a stream and makes clips while it is running, from loudness, chat activity and
  what is said. Saying "clip it" ("клипни", "клипайте", "заклипайте") on the stream also makes a clip.
- **Layouts.** Full frame, fill the screen, split screen, two-person podcast, gameplay with the facecam, follow the
  speaker. See [GAMING.md](GAMING.md) for gaming streams.
- **Editing.** 23 ready-made caption styles and your own, re-trimming, and a Studio for cuts, text, music and joining
  clips.
- **Streamers.** Each has their own channels, clip settings, camera position, posting rules and activity log.
- **Posting.** By hand, on a schedule, or automatically, to YouTube, Instagram, TikTok, X, LinkedIn and Threads.
- **Accounts.** Off by default: the app opens without sign-in. Can be switched on for a shared server.

## Install

Needs Python 3.10 or newer, `ffmpeg` and `git`. Use a short, permanent folder: on Windows, the speech library does not
load from a path longer than 260 characters.

### Windows

```powershell
winget install Gyan.FFmpeg
git clone https://github.com/setrios/PeakCutCyrillic.git C:\peakcut
cd C:\peakcut
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m studio.server
```

### Linux and Mac

Install `ffmpeg` first: `sudo apt install ffmpeg python3-venv` on Debian or Ubuntu, `brew install ffmpeg` on a Mac.

```bash
git clone https://github.com/setrios/PeakCutCyrillic.git ~/peakcut
cd ~/peakcut
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m studio.server
```

Then open http://127.0.0.1:8765. The first start downloads the English speech model (about 480 MB).

For a server with Docker, PostgreSQL and HTTPS, see [DEPLOY.md](DEPLOY.md).

## Choose your AI

No clips are made without an AI model. Open the **AI** page, pick a service, paste its key, press **Find models**, choose
a model, then press **Save and test**. The same can be set in `.env`; what is saved on the page is used first.

```ini
PEAKCUT_AI_PROVIDER=openrouter
PEAKCUT_AI_MODELS=first-model-id,fallback-model-id
PEAKCUT_AI_KEY=your-key
```

Services: `gemini`, `openai`, `xai`, `groq`, `openrouter`, `anthropic`, `deepseek`, `mistral`, `together`, `fireworks`,
`cerebras`, `nvidia`, `moonshot`, `qwen`. Models on your own computer, without a key: `lmstudio`, `ollama`. Any other
service that speaks the OpenAI chat format: `custom`, with its address in `PEAKCUT_AI_BASE_URL`.

What is sent to the AI service: the transcript, and for some features still frames of the video. With `gemini`, the
sound of each chosen clip is sent too, to set the exact cut and captions; `PEAKCUT_LISTEN=0` turns that off.

## Spoken languages

Speech is turned into text on your own computer. For YouTube videos that have a transcript, YouTube's is used to find the
clips, and the model runs only on the clips themselves (`PEAKCUT_YT_TRANSCRIPT=0` turns that off).

| Language | Model | Download |
|---|---|---|
| English | NVIDIA Parakeet TDT 0.6b v2 | 480 MB, on first start |
| Russian, Ukrainian | NVIDIA Parakeet TDT 0.6b v3 | 490 MB, when added |
| Arabic | NVIDIA FastConformer | 107 MB, when added |

Add a model in **Settings → Speech models**, or with `python -m studio.fetch_model ru` (or `ar`). Choose the language
when adding a video, or in a streamer's Setup for live recordings.

For Russian and Ukrainian, the captions, heading, title, description and hashtags stay in the spoken language, in
Cyrillic. Captions can be translated into another language instead, English included. Caption fonts without Cyrillic
letters are replaced with Montserrat, Oswald or Russo One. Captions for Arabic speech are in English by default.

## Review and Trash

Every clip is New until it is kept. **Review** shows the new clips one after another.

| Action | Touch or mouse | Key |
|---|---|---|
| Keep and go to the next clip | Scroll on | ↓ |
| Previous clip | Scroll back | ↑ |
| Move to the Trash | Swipe left | ← |
| Play at 2x | Hold the left or right side | |
| Pause | Tap | Space |
| Sound on or off | Sound button | M |

Clips and videos in the **Trash** can be restored or deleted for good. After `PEAKCUT_TRASH_DAYS` days (7 by default)
they are deleted for good automatically.

## Posting

Connect accounts in **Settings → Connected apps**, in either way or both:

- **Your own developer apps**, one registered with each network. [DEPLOY.md](DEPLOY.md#connecting-youtube-instagram-and-tiktok)
  has the steps. Instagram and Threads need the app on a public https address.
- **[Zernio](https://zernio.com)**, a separate service with its own pricing that posts to all six networks with one API
  key. `PEAKCUT_ZERNIO=0` hides it.

## Settings

Settings are read from a `.env` file in this folder. [`.env.example`](.env.example) lists them with explanations. None
are needed on your own computer.

| Setting | Default | Meaning |
|---|---|---|
| `PEAKCUT_DATA` | `./data` | Folder for videos, clips, the database and the speech models |
| `PEAKCUT_PORT` | `8765` | Port the app listens on |
| `PEAKCUT_ACCOUNTS` | `0` | `1` makes everyone sign in. Use it on any server other people can reach |
| `PEAKCUT_TRASH_DAYS` | `7` | Days that deleted clips and videos stay in the Trash |
| `PEAKCUT_HW_ENCODE` | `1` | `0` encodes video on the processor only |
| `PEAKCUT_UPDATE_CHECK` | `1` | `0` stops looking for new versions on GitHub |

With accounts on, `python -m studio.admin grant you@example.com` makes an account an admin. The admin dashboard is at
`/admin`.

## Update

Press **Update now** when the app shows a new version, or run this in its folder and start it again:

```bash
git pull
.venv/bin/python -m pip install -r requirements.txt
```

On Windows, the second line is `.venv\Scripts\python -m pip install -r requirements.txt`. With Docker:
`git pull && docker compose up -d --build`. Videos, clips, keys and settings are kept.

## Development

The server is Python (FastAPI) in `studio/`, the pages are plain HTML, CSS and JavaScript in `web/`, with no build step.
Video is handled by `ffmpeg` and `yt-dlp`, speech by `sherpa-onnx`. [AGENTS.md](AGENTS.md) is a map of the code.

```bash
python tests/run.py
```

The tests start a separate copy of the app with an empty data folder and need no keys.

## Use

Clip only videos you made or have permission to use. You are responsible for the rights to what you download and post,
and for following the terms of the sites involved.

## Licence

The code is under the [MIT licence](LICENSE), copyright PeakCut contributors. The PeakCut name and logo are not covered
by it: see [TRADEMARKS.md](TRADEMARKS.md).

Included or downloaded parts have their own licences:

- Speech models: Creative Commons Attribution 4.0, by NVIDIA.
- Fonts in `studio/fonts/`: SIL Open Font License, except Luckiest Guy (Apache 2.0).
- Emoji: MIT, by Microsoft. Music and sounds: CC0, [credits](studio/library/CREDITS.md).
- Face detection model (YuNet): [its licence](studio/models/LICENSE-yunet.txt).
