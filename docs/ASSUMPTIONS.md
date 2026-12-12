# Assumptions

Defaults chosen so the build could proceed. Change them in `config/` rather than in code.

## Product

- Working title stays **ClipForge**. The console script is `clipforge`.
- Python **3.11+**. Development on this machine used Homebrew Python **3.12.16**.
- The app is local. There is no upload, schedule, or social-network client.
- LLM default is **off**. Heuristics score every moment. The report's confidence note says when the LLM was not used.
- An empty `platforms` list on a job means every platform in `config/presets/`.
- The shared edit uses the strictest minimum and strictest maximum among enabled platforms, so one moment that fits all three is long enough for all three. A platform whose own maximum is lower gets a trimmed variant. A platform whose minimum still cannot be met is skipped and named in the report.
- Clip length options default to the selection range in `default.yaml` (20–60 s). The outro is appended after that and is not part of the length check.
- The window saves clips to `~/Files` until the user presses Change folder. A saved destination wins over that default.
- User settings live in `~/.clipforge/settings.json`. `CLIPFORGE_HOME` overrides that directory so tests do not write into the real home folder. Per-destination jobs live in `<destination>/.clipforge/jobs.sqlite`. Streamer profiles are read from `./profiles/<login>.json` and the user profiles directory.
- Time series are stored as one JSON `SignalBundle` under `_work/`, not Parquet.
- Caption events stay on screen across gaps shorter than `captions.hold_gap_s`, so a frame in the middle of a phrase still shows the line.
- The review screen is a clip editor. Caption and hook placement (`y_fraction`, `scale`, `x_fraction`), zoom, pan, layout, trim, and word cuts are stored on the clip JSON under `edit` and applied when that clip is re-rendered. Editor ranges live in `config/default.yaml` under `editor`. Zoom below `1` uses the blur-fill background.
- Loudness is measured on the cut audio before any loudnorm filter, then applied when the picture is encoded. The outro is silence, so the finished file is a fraction of a LU quieter than the body.
- Audio analysis uses numpy and scipy. librosa is not required. Silero VAD and YAMNet are not bundled. Speech-vs-silence uses an energy threshold from config. Music uses spectral flatness plus low amplitude modulation. This cannot guarantee copyrighted music is caught.
- `faster-whisper` is an optional extra (`pip install -e ".[whisper]"`). Without it, pass `--transcript` or the run fails with a clear message instead of inventing captions.
- Sensitive-term lists ship with placeholder tokens `badword1`, `badword2`, and `badword3`. A logging filter redacts those strings if they ever reach a log line.
- Slur-tier hits use `drop_clip` unless the match is shorter than `sensitive.cut_if_shorter_than_s` and the clip still meets the minimum length after a cut. A successful cut sets `needs_review`.
- Filler-word removal is off unless the job enables it.
- Joins use a fade-out on the outgoing audio and a fade-in on the incoming audio of `edit.audio_crossfade_s` (default 30 ms) without overlapping the video. A true overlap against a hard video cut would push A/V drift past 40 ms once a clip has more than one cut. Video cuts stay hard unless a future option sets punch-in.
- The outro card is exactly `outro.duration_s` of frames. The clip fades its audio out over `audio_fade_s` and the card fades in over `fade_in_s`. They are concatenated back to back so the card length stays exact. The configured crossfade duration is the fade length at that boundary.
- Username baseline uses `username_y = canvas_height - safe_bottom - username_gap_px` for that platform.
- Bundled captions use **Lato** (OFL). The Twitch glyph is not bundled.
- Smart skim on a local file analyzes the file in place. Section download applies to URLs. If section download fails, the run falls back to a full download and says so.
- Fast mode downloads audio first, finds moments, then downloads picture and sound only for those ranges. Valorant (`--game valorant`, and the window default) scores impulsive gunfire above steady talking and keeps clips about 8–28 seconds, with a short lead and a few seconds after the fight for the reaction. On those short pictures it counts kill-feed rows in the top left and red dots on the minimap in the top right, and prefers a hit on the watched name (`ob1cobi` unless another name is typed). The one-clip test looks at three fights, renders one platform, and skips chat. The AI judge stays off unless a provider is chosen. It needs no API key.
- Cookies are an optional Netscape cookie file for content the signed-in account can already watch. They are never logged.
- Sub-only, private, and missing VODs raise `VodUnavailableError` with a short message. The GUI shows that message and writes the traceback to the log file only.
- Multiple local files in one job run one after another, each in its own output folder.
- `audio_track` is 1-based. Track 1 is the first audio stream.
- Render parallelism is `min(4, cpu_count // 2)` when `jobs.parallel_renders` is 0, and at least 1.
- Overall progress is a YAML-weighted blend of stage fractions (`progress.stage_weights`). Stage weights and `progress.stage_prior_s` follow typical wall time, so a fast opening stage does not claim the run is almost done. The ETA uses measured time per stage and throughput, shows `about N min` that only counts down, and says `finishing up` instead of a false small number. Download progress watches bytes on disk from the pipeline so the ingest module can keep its own rewrite.
- The desktop window is a single instance. A frozen multiprocessing child calls `freeze_support` and exits. A second Finder or Desktop launch focuses the existing window. Helper processes must not be the ClipForge executable; ffmpeg is a separate binary.
- Tests force `encode.video_encoder: libx264` and `encode.preset: ultrafast`. The default config leaves encoder detection on `auto`.

## VERIFY (checked while building, 2026-12-11)

### ffmpeg

- `ffmpeg` and `ffprobe` were not on the default PATH. Homebrew `ffmpeg` 9.1 is a reduced build: configuration has libx264 and VideoToolbox and does **not** list libass, libfreetype, or the `ass` / `subtitles` filters.
- Homebrew `ffmpeg-full` 9.1 (keg-only) does. Confirmed filters: `ass`, `subtitles`, `drawtext`, `zscale`, `loudnorm`, `scdet`, `yadif`, `tonemap`, `xfade`. Binary used here: `/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg`.
- ClipForge probes each candidate binary and keeps the first one whose filter list contains `ass`.
- `scdet` metadata keys observed: `lavfi.scd.score`, `lavfi.scd.mafd`, with `pts_time`. Threshold default in ffmpeg is 10 (matches `signals.scene_cut_threshold`).
- `loudnorm=print_format=json` returns `input_i`, `input_tp`, `input_lra`, `input_thresh`, `target_offset`.
- Encoders present on this Mac: `libx264`, `h264_videotoolbox`. No NVENC, QSV, or AMF (expected on Apple Silicon).

### yt-dlp

- Not installed globally. The library is a Python dependency. Checked the yt-dlp README (tag 2026.11.23) and the Twitch extractor.
- `--download-sections "*HH:MM:SS-HH:MM:SS"` is a time range when prefixed with `*`. It needs ffmpeg. The Python API equivalent is `download_ranges` via `yt_dlp.utils.download_range_func`.
- Twitch VOD format ids are names, not `bv*`: `Audio_Only`, `160p`, `360p`, `480p`, `720p`, `720p60`, `1080p60`, with Source often on the largest. Confirmed against a public write-up of yt-dlp 2026.12.06. `best` still selects the top combined format.
- Subscriber-only manifests fail with entitlement errors when cookies are absent. ClipForge maps those messages to a clear unavailable error. Cookie file support is `cookiefile`. There is no bypass flag.
- Info dict fields used: `id` (sometimes prefixed `v`), `title`, `duration`, `uploader`, `uploader_id`, `timestamp`, and chapter title as a game hint when that is all the extractor yields.

### TwitchDownloaderCLI

- The binary was not installed, so `--help` could not be run locally. Flags were read from upstream `master` source on 2026-12-11:
  - `videodownload` / `chatdownload` take `-u/--id` and `-o/--output`.
  - Quality is `--quality`. Keywords include `source`, `best`, and `worst`. An `.m4a` output forces audio.
  - Trim is `-b/--beginning` and `-e/--ending`. Values need a unit (`12s`, `1m`) or `HH:MM:SS`, not a bare integer. Default `--trim-mode` is `Exact`.
  - Chat JSON is selected by the `.json` extension. `--embed-images` is optional and left off.
- The backend is optional. If the executable is missing, yt-dlp is used. GQL chat is a best-effort fallback and is allowed to fail.

### Twitch Helix

- Official reference (fetched 2026-12-11): `GET https://api.twitch.tv/helix/videos?id=` and `GET https://api.twitch.tv/helix/users?id=` (or `login`). Both need `Client-Id` and `Authorization: Bearer`.
- App token: `POST https://id.twitch.tv/oauth2/token` with `grant_type=client_credentials`.
- Video payload includes `user_login`, `user_name`, `title`, `duration` (`1h2m3s`), `created_at`, `viewable`. It does **not** include the game or the avatar. Avatar is `profile_image_url` on the user object. Game is taken from yt-dlp chapters when present, otherwise left blank.
- Missing client id/secret skips Helix. No keys are required.

### Platform limits

Sources still disagree (checked 2026-12-11):

- TikTok upload length is quoted anywhere from a few minutes to 60 minutes depending on the client. File-size caps are not stable across write-ups.
- Instagram Reels is quoted from 90 seconds up to 20 minutes, with shorter lengths recommended for distribution.
- Facebook organic video is described as having no length cap, while the Reels publishing API is still described as 3–90 seconds.
- Safe zones are published for ads more often than for organic posts. Meta's ads guidance is about 14% top, 35% bottom, 6% sides (roughly 269/672/65 on a 1080×1920 frame). Third-party TikTok templates differ again.

ClipForge keeps the spec's conservative preset numbers (target ranges, 90 s hard max, safe insets, 500 MB warning). They are not a claim about ranking. The review player can draw the safe zone so the insets can be judged by eye.

### Licenses

- Lato (Łukasz Dziedzic) is OFL and vendored with `assets/fonts/OFL.txt`.
- Whisper, Silero, and YAMNet are not vendored. See `docs/LICENSES.md`.
- The Twitch glyph is not vendored and must not be recolored.

## Not assumed

- That every VOD has chat.
- That a GPU is present. Transcription falls back to CPU int8 when CUDA is missing, and video falls back to libx264.
- That music detection or sensitive-term lists are complete.
