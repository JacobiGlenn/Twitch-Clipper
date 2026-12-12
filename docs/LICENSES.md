# Licenses

ClipForge itself is MIT. See `LICENSE`.

## Bundled

| Asset | License | Where |
|---|---|---|
| Lato Regular and Lato Bold | SIL Open Font License 1.1 | `assets/fonts/`, full text in `assets/fonts/OFL.txt` |
| Bebas Neue Regular | SIL Open Font License 1.1 | `assets/fonts/BebasNeue-Regular.ttf`, license `assets/fonts/OFL-BebasNeue.txt` |
| Atkinson Hyperlegible Regular and Bold | SIL Open Font License 1.1 | `assets/fonts/`, license `assets/fonts/OFL-AtkinsonHyperlegible.txt` |

Lato is used only for burned-in captions and the outro card. Bebas Neue is the desktop display face. Atkinson Hyperlegible is the desktop reading face. The font files are unmodified. The in-app logo word is set in the system Times New Roman, or a metric-compatible fallback, and is not a bundled font file.

## Not bundled

| Component | How it shows up | License note |
|---|---|---|
| ffmpeg / ffprobe | System install, or the optional first-run download documented in the README | ffmpeg is GPL when built with libx264, which is the build ClipForge needs for H.264 and libass. ClipForge shells out. It does not vendor ffmpeg. |
| faster-whisper | Optional extra `whisper` | MIT. The Whisper weights are the user's download. OpenAI's Whisper model weights have their own license; read it before redistributing a model. |
| Silero VAD | Not bundled | MIT. Energy VAD is the default. |
| YAMNet | Not bundled | Apache-2.0. Music detection uses a local spectral heuristic instead. |
| Twitch glyph | User-supplied file | Twitch brand guidelines. Do not modify the artwork. |

## Python dependencies

Runtime libraries (pydantic, PyYAML, Typer, numpy, scipy, pyloudnorm, OpenCV, Pillow, yt-dlp, python-dotenv, PySide6) keep their own licenses. Install them from PyPI rather than copying their source into this repo.

## Background music

Background music is off by default. ClipForge does not bundle audio files. `config/music_manifest.yaml` lists tracks whose license pages were checked on 2026-12-12, and `config/music_sources.yaml` records what each source allows. `clipforge music-verify` fetches those pages again. `clipforge music-download` saves only sources marked downloadable after that check.

A license that allows a clip does not stop a platform from raising a Content ID or rights-manager claim. Review every file before you post it.

## Twitch content

Clips are for footage you made or have permission to repost. Each clip's JSON records the source URL, streamer, VOD timestamps, and a deep link so credit and permission are easy to check. ClipForge does not upload the files.
