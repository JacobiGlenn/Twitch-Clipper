# ClipForge plan

Local desktop tool that turns a Twitch VOD or local video into captioned 1080×1920 clips for TikTok, Instagram Reels, and Facebook Reels. Nothing is uploaded.

## Architecture

`clipforge/core/pipeline.py` is the only orchestration entry point. The CLI (`clipforge/cli.py`) and the GUI (`clipforge/gui/`) construct a `JobRequest`, call `Pipeline.run`, and listen for `ProgressEvent`s. Core, ingest, signals, select, edit, render, and output never import GUI code.

```
destination chosen
    → ingest (metadata, media, chat, probe)
    → signals at 10 Hz (audio, chat, transcript, visual) + chat lag
    → fuse, peak-pick, window, filter, score
    → optional LLM judge, else heuristics
    → EDL (dead air, sensitive cuts) + layout + captions + outro
    → encode per platform, validate, write the folder and report
```

Stage outputs live under `<destination>/<streamer>_<vod>_<date>/_work/` and are keyed by `sha1(source identity + relevant config)`. A restarted job skips stages whose artifacts are still present. Job rows live in SQLite at `<destination>/.clipforge/jobs.sqlite`.

Every duration, weight, safe zone, and platform limit is read from `config/`. Pydantic models are the schema for config and for every JSON artifact.

## Repo tree

```
clipforge/
  core/        pipeline, events, config, models, cache, jobs, ffmpeg, logging
  ingest/      URL parse, Helix/yt-dlp metadata, downloaders, chat, probe
  signals/     audio, chat, transcript, visual, music, fusion
  select/      windows, filters, heuristic score, LLM judge
  edit/        EDL, dead air, reframe, facecam, captions, sensitive terms, outro
  render/      presets, loudness, encode, hardware encoders, validate
  output/      filenames, metadata, report
  gui/         destination, drop zone, options, jobs, review, player
  cli.py
config/        default.yaml, presets/, sensitive_terms.yaml, caption_styles.yaml
assets/        brand/ (user glyph), fonts/ (OFL Lato)
profiles/      <streamer>.json
tests/
docs/          PLAN.md, ASSUMPTIONS.md, LICENSES.md
```

## Milestone order

1. **M0** — package, config, events, job DB, CLI help, CI.
2. **M1** — URL parse, metadata, yt-dlp + TwitchDownloaderCLI, chat, probe, cache.
3. **M2** — 10 Hz signals and chat-lag compensation. Peaks within ±1 s on fixtures.
4. **M3** — windows that start 5–10 s before the punchline, never mid-word; filters; heuristic score.
5. **M4** — EDL, dead-air trim, 9:16 layouts, facecam profile.
6. **M5** — ASS word highlight, hook title, three-tier term handling with placeholder tokens.
7. **M6** — outro card, platform presets, encode, ffprobe validation.
8. **M7** — output folders, index, per-clip JSON, post text, report.
9. **M8** — LLM adapter with schema check, one retry, heuristic fallback.
10. **M9** — PySide6 flow from destination through review.
11. **M10** — hardware encoder probe, resume test, doctor, docs.

## Top risks

- Twitch's GQL persisted-query hash and yt-dlp format names change without notice. Both are config, and download has two backends.
- Homebrew's default `ffmpeg` formula ships without libass. Caption burn-in requires an ffmpeg that lists the `ass` filter (`ffmpeg-full` on macOS).
- Platform length limits disagree across sources. Presets keep the conservative caps and the preview draws the safe zone.
- Music detection is a spectral heuristic. It will miss some copyrighted music and false-flag some speech. The report says so.
- Facecam detection fails on unusual layouts. The streamer profile stores a confirmed rectangle.
- Whisper dominates runtime and is an optional extra so the rest of the pipeline runs without it.
- Hardware encoders lie about support. Each one must survive a one-second test encode before use.
- Overlapping audio crossfades against hard video cuts accumulate drift. Joins use complementary fades so duration stays aligned and drift stays under the configured limit.
