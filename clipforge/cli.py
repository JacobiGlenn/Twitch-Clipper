"""Command-line interface. Every GUI action has a matching command."""

from __future__ import annotations

from pathlib import Path

import typer

from clipforge import __version__
from clipforge.core.config import load_config
from clipforge.core.doctor import write_diagnostics
from clipforge.core.errors import ClipForgeError
from clipforge.core.jobs import JobStore
from clipforge.core.logging import configure_logging
from clipforge.core.models import JobOptions, JobRequest
from clipforge.core.settings import Settings, load_settings, save_settings

app = typer.Typer(
    name="clipforge",
    add_completion=False,
    no_args_is_help=True,
    help="ClipForge turns long stream footage into ready-to-post vertical clips. Nothing is uploaded.",
)


def _version(value: bool) -> None:
    if value:
        typer.echo(__version__)
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(False, "--version", callback=_version, is_eager=True, help="Print the version and exit."),
) -> None:
    """ClipForge turns long stream footage into ready-to-post vertical clips."""


@app.command("doctor")
def doctor(dest: Path | None = typer.Option(None, "--dest", help="Where to write diagnostics.json.")) -> None:
    """Check ffmpeg, encoders, the optional chat downloader, and the Twitch glyph."""
    path = write_diagnostics(load_config(), dest)
    typer.echo(path)


@app.command("jobs")
def jobs(dest: Path = typer.Option(..., "--dest", help="Destination folder whose job database to list.")) -> None:
    """List jobs stored for a destination."""
    from clipforge.core.paths import cache_dir

    config = load_config()
    store = JobStore(cache_dir(config.paths.settings_dirname) / "jobs.sqlite")
    if not store.list_jobs():
        store = JobStore(dest / ".clipforge" / "jobs.sqlite")
    rows = store.list_jobs()
    if not rows:
        typer.echo("No jobs.")
        return
    for row in rows:
        typer.echo(f"{row.id}  {row.status:10}  {row.stage}")


@app.command("setup")
def setup(
    glyph: Path | None = typer.Option(None, "--glyph", help="Official Twitch glyph PNG. It is copied, not recolored."),
    whisper_model: str = typer.Option("small", "--whisper-model", help="faster-whisper model size."),
    dest: Path | None = typer.Option(None, "--dest", help="Remember this destination folder."),
) -> None:
    """Record first-run choices without prompting."""
    config = load_config()
    settings = load_settings(config)
    if glyph is not None:
        if not glyph.is_file():
            raise typer.BadParameter(f"Glyph file not found: {glyph}")
        target = Path(__file__).resolve().parents[1] / "assets" / "brand" / "twitch_glyph.png"
        target.write_bytes(glyph.read_bytes())
        settings.glyph_path = str(target)
    settings.whisper_model = whisper_model
    if dest is not None:
        settings.destination = str(dest)
    settings.wizard_done = True
    path = save_settings(config, settings)
    typer.echo(path)


@app.command("music-verify")
def music_verify() -> None:
    """Check that each music source page still states the recorded license terms."""
    from clipforge.audio.licenses import verify_sources

    failed = False
    for check in verify_sources():
        if check.ok:
            typer.echo(f"{check.key}: ok")
        else:
            failed = True
            detail = check.error or ", ".join(check.missing)
            typer.echo(f"{check.key}: failed ({detail})", err=True)
    if failed:
        raise typer.Exit(1)


@app.command("music-download")
def music_download(dest: Path | None = typer.Option(None, "--dest", help="Folder for downloaded tracks.")) -> None:
    """Download catalog tracks whose license pages still match the recorded terms."""
    from clipforge.audio.download import download_verified

    paths = download_verified(load_config(), dest)
    for path in paths:
        typer.echo(path)


feedback_app = typer.Typer(help="Clip ratings stored in the app data folder.")
app.add_typer(feedback_app, name="feedback")


@feedback_app.command("report")
def feedback_report(
    days: int | None = typer.Option(None, "--days", help="How many days of ratings to include. Default is the YAML window."),
) -> None:
    """Summarize recent clip ratings and suggest config changes."""
    from clipforge.feedback.report import build_report, format_report
    from clipforge.feedback.store import FeedbackStore

    config = load_config()
    report = build_report(FeedbackStore(config), days)
    typer.echo(format_report(report))



@app.command("gui")
def gui() -> None:
    """Open the desktop window."""
    from clipforge.gui.single_instance import prepare_runtime
    from clipforge.gui.app import launch

    prepare_runtime()
    launch()


@app.command("run")
def run(
    sources: list[str] = typer.Argument(..., help="A Twitch VOD URL or one or more local video files."),
    dest: Path = typer.Option(..., "--dest", help="Destination folder. Created if needed."),
    streamer: str | None = typer.Option(None, "--streamer", help="Twitch login. Required for local files."),
    mode: str = typer.Option("smart_skim", "--mode", help="smart_skim, full_download, or local_analysis."),
    min_length: float | None = typer.Option(None, "--min-length"),
    max_length: float | None = typer.Option(None, "--max-length"),
    max_clips: int | None = typer.Option(None, "--max-clips"),
    sensitivity: float | None = typer.Option(None, "--sensitivity"),
    caption_style: str | None = typer.Option(None, "--caption-style"),
    subtitles: bool = typer.Option(True, "--subtitles/--no-subtitles", help="Burn spoken captions. Off leaves the hook only."),
    outro: bool = typer.Option(True, "--outro/--no-outro"),
    outro_seconds: float | None = typer.Option(None, "--outro-seconds"),
    llm: str = typer.Option("off", "--llm", help="off, anthropic, openai, or ollama. Off needs no API key."),
    game: str = typer.Option("valorant", "--game", help="valorant or general. Valorant follows fights, not talking."),
    chat: Path | None = typer.Option(None, "--chat"),
    chat_offset: float = typer.Option(0, "--chat-offset"),
    cookies: Path | None = typer.Option(None, "--cookies", help="Netscape cookies for content your account can already view."),
    transcript: Path | None = typer.Option(None, "--transcript"),
    layout: str | None = typer.Option(None, "--layout"),
    audio_track: int = typer.Option(1, "--audio-track"),
    avatar: Path | None = typer.Option(None, "--avatar"),
    mute_music: bool = typer.Option(False, "--mute-music"),
    background_music: bool = typer.Option(False, "--background-music/--no-background-music"),
    music_level: float | None = typer.Option(None, "--music-level", help="Background music gain, 0 to 1. Default comes from config/music.yaml."),
    source_audio_level: float | None = typer.Option(None, "--source-audio-level", help="Game and stream audio gain, 0 to 1."),
    music_folder: Path | None = typer.Option(None, "--music-folder", help="Folder of licensed tracks with a manifest.yaml."),
    filler_cut: bool = typer.Option(False, "--filler-cut"),
    resume: str | None = typer.Option(None, "--resume", help="Resume a job id in this destination."),
) -> None:
    """Run the pipeline and write clips into the destination folder."""
    from clipforge.core.pipeline import Pipeline

    config = load_config()
    from clipforge.core.paths import cache_dir

    configure_logging(cache_dir(config.paths.settings_dirname) / "clipforge.log")
    url = None
    files: list[str] = []
    for source in sources:
        from clipforge.ingest.urlparse import looks_like_twitch_url, normalize_twitch_url

        if source.startswith("http://") or source.startswith("https://") or looks_like_twitch_url(source):
            url = normalize_twitch_url(source)
        else:
            files.append(str(Path(source)))
    if not files and url is None:
        raise typer.BadParameter("Provide a URL or a file.")
    options = JobOptions(
        mode=mode,  # type: ignore[arg-type]
        min_length_s=min_length,
        max_length_s=max_length,
        max_clips=max_clips,
        sensitivity=sensitivity,
        caption_style=caption_style,
        captions_enabled=subtitles,
        outro_enabled=outro,
        outro_duration_s=outro_seconds,
        llm_provider=llm,  # type: ignore[arg-type]
        game=game,
        filler_cut=filler_cut,
        audio_track=audio_track,
        layout=layout,  # type: ignore[arg-type]
        mute_music=mute_music,
        background_music=background_music,
        music_level=music_level,
        source_audio_level=source_audio_level,
        music_folder=str(music_folder) if music_folder else None,
        cookies_file=str(cookies) if cookies else None,
        chat_path=str(chat) if chat else None,
        chat_offset_s=chat_offset,
        avatar_path=str(avatar) if avatar else None,
        transcript_path=str(transcript) if transcript else None,
        streamer_login=streamer,
    )
    request = JobRequest(destination=str(dest), url=url, files=files, options=options)

    def _print(event) -> None:
        overall = "" if event.overall is None else f" {event.overall:.0%}"
        eta = f" · {event.eta_label}" if event.eta_label else ""
        typer.echo(f"[{event.stage}{overall}] {event.message}{eta}")

    try:
        summary = Pipeline(config, on_event=_print).run(request, job_id=resume)
    except ClipForgeError as exc:
        typer.echo(exc.user_message, err=True)
        raise typer.Exit(1) from exc
    settings = load_settings(config)
    settings.destination = str(dest)
    save_settings(config, settings)
    typer.echo(summary.source)
    typer.echo(f"clips {summary.clips_rendered}")


def remember(settings: Settings) -> None:
    """Save settings. Present so the GUI and CLI share one helper."""
    save_settings(load_config(), settings)
