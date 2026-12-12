# ClipForge

ClipForge turns a long Twitch VOD, or a local video, into short vertical clips for TikTok, Instagram Reels, and Facebook Reels. It runs on your machine. It does not upload, post, or schedule anything.

Main author: Jacobi Glenn ([JacobiGlenn](https://github.com/JacobiGlenn)).

Each clip is 1080×1920 with cuts, word-by-word captions, a three-word hook, and a 2–5 second outro that credits the streamer. The destination folder also gets sidecar subtitles, post captions, per-clip metadata, and a report.

Music detection is a heuristic. It cannot guarantee that copyrighted music was caught. Review every file before you post it. Clip your own content, or content you have permission to repost. Each clip records the source, the streamer, the timestamps, and a Twitch deep link when the source is a VOD.

## Install

Python 3.11 or newer, and ffmpeg built with libass (the `ass` filter). On macOS the Homebrew `ffmpeg` formula is not enough; install `ffmpeg-full` and leave it on `PATH`, or set `CLIPFORGE_FFMPEG` to that binary.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Optional speech-to-text:

```bash
pip install -e ".[whisper]"
```

Without that extra, pass a transcript JSON (`--transcript`) or the run stops with a clear message. Copy `.env.example` to `.env` if you want Twitch Helix metadata or an LLM judge. The app works with neither.

Put the official Twitch glyph at `assets/brand/twitch_glyph.png` if you want it on the outro. Do not redraw or recolor it. If the file is missing, the card uses a text wordmark.

## Open the app

Double-click **ClipForge** on the Desktop. Paste a Twitch link or drop a video in the box, then press **Find clips**. Game, platforms, and clip count already have defaults; **Advanced** holds the rest. Clips appear in a grid as they finish. Click a card to open it in review. Check cards and press **Export selected**, or **Open folder**. **Watch progress** returns to the bar while clips are rendering. **Cancel** stops the download and the encode. Clips save to the **Files** folder in your home directory until you press **Change folder**. That folder is remembered.

`clipforge gui` opens the same window from a terminal.

In the clip editor, stars, tags, and a short note save immediately to the ClipForge app folder (`.clipforge/feedback` under your home directory unless `CLIPFORGE_HOME` is set). The destination folder stays for videos. **Review ratings** on the home screen, or `clipforge feedback report`, summarizes the last two weeks. After 14 days the home screen asks you to review that log.

## Command line

```bash
clipforge --help
clipforge doctor
clipforge run ./video.mp4 --dest ~/Clips --streamer yourlogin --mode local_analysis --transcript ./transcript.json --chat ./chat.json
clipforge feedback report
```

Modes are `smart_skim` (default), `full_download`, and `local_analysis`. Platforms default to all three. `--llm off` is the default; heuristics score every moment. A cookies file is only for VODs your own account can already watch. Subscriber-only, private, and expired VODs fail with a short message.

## Output

```text
<destination>/ClipForge Videos/
  TikTok/  Instagram/  Facebook/
```

Finished mp4 files go in those platform folders. If the folders already exist, new clips are added beside the ones already there. Work files, reports, and the log stay in the ClipForge cache for one hour so a failed run can still be read. The failure message names the log path.

The same clip id is used in every platform folder. Filenames look like `001_s8.6_funny_watch-this-moment_TT.mp4`.

## Develop

```bash
pytest
clipforge --help
```

Thresholds, weights, and platform limits live in `config/`. See `docs/PLAN.md`, `docs/ASSUMPTIONS.md`, and `docs/LICENSES.md`.
