"""Optional faster-whisper backend. The package is not required for the rest of the app."""

from __future__ import annotations

from pathlib import Path

from clipforge.core.config import AppConfig
from clipforge.core.errors import TranscriptRequired
from clipforge.core.ffmpeg import run_ffmpeg
from clipforge.core.models import Transcript, WordToken

_MODELS: dict[tuple[str, str, str], object] = {}


def warm_whisper(config: AppConfig) -> None:
    """Load the Whisper model so a later transcribe does not pay that cost."""
    _model(config)


def _compat_pyav() -> None:
    """Drop metadata_errors. faster-whisper sends it, and PyAV 19 rejects it."""
    import av

    if getattr(av.open, "_clipforge_wrapped", False):
        return
    original = av.open

    def open_compat(*args, **kwargs):
        kwargs.pop("metadata_errors", None)
        return original(*args, **kwargs)

    open_compat._clipforge_wrapped = True  # type: ignore[attr-defined]
    av.open = open_compat  # type: ignore[method-assign]


def transcribe(audio_path: Path, config: AppConfig, spans: list[tuple[float, float]] | None = None, progress=None) -> Transcript:
    """Transcribe the whole file, or only the given source spans."""
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise TranscriptRequired(
            "No transcript file was provided and faster-whisper is not installed. "
            "Install the whisper extra or pass --transcript."
        ) from exc
    _compat_pyav()
    model = _model(config)
    words: list[WordToken] = []
    ranges = spans or [(0.0, 10**9)]
    total = max(1, len(ranges))
    for index, (start, end) in enumerate(ranges):
        if progress is not None:
            progress(index / total)
        piece = audio_path if spans is None else _cut(audio_path, start, end, config)
        offset = 0.0 if spans is None else start
        beam = max(1, int(config.whisper.beam_size))
        segments, _info = model.transcribe(
            str(piece),
            word_timestamps=True,
            vad_filter=config.whisper.vad_filter,
            language=config.whisper.language,
            beam_size=beam,
            best_of=1 if beam == 1 else 5,
            condition_on_previous_text=beam > 1,
        )
        for segment in segments:
            for word in segment.words or []:
                text = (word.word or "").strip()
                if not text:
                    continue
                words.append(
                    WordToken(
                        text=text,
                        start=float(word.start) + offset,
                        end=float(word.end) + offset,
                        confidence=float(word.probability or 0),
                        index=len(words),
                    )
                )
        if progress is not None:
            progress((index + 1) / total)
        if spans is None:
            break
    if progress is not None:
        progress(1.0)
    return Transcript(words=words, language=config.whisper.language, source="faster-whisper")


def _model(config: AppConfig):
    """Return a cached faster-whisper model."""
    from faster_whisper import WhisperModel

    device, compute = _device(config)
    key = (config.whisper.model, device, compute)
    cached = _MODELS.get(key)
    if cached is not None:
        return cached
    try:
        model = WhisperModel(config.whisper.model, device=device, compute_type=compute)
    except Exception:
        if device == "cpu":
            raise
        device = "cpu"
        compute = config.whisper.compute_type_cpu
        key = (config.whisper.model, device, compute)
        model = WhisperModel(config.whisper.model, device=device, compute_type=compute)
    _MODELS[key] = model
    return model


def _device(config: AppConfig) -> tuple[str, str]:
    """Prefer the GPU, then Apple Silicon, then CPU. A failed device falls back later."""
    if config.whisper.device != "auto":
        compute = config.whisper.compute_type_gpu if config.whisper.device != "cpu" else config.whisper.compute_type_cpu
        return config.whisper.device, compute
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda", config.whisper.compute_type_gpu
    except Exception:
        pass
    try:
        import ctranslate2

        if "mps" in set(ctranslate2.get_supported_devices()):
            return "mps", "int8"
    except Exception:
        pass
    return "cpu", config.whisper.compute_type_cpu


def _cut(audio_path: Path, start: float, end: float, config: AppConfig) -> Path:
    dest = audio_path.with_name(f"{audio_path.stem}_{int(round(start * 1000))}_{int(round(end * 1000))}.wav")
    run_ffmpeg(
        config,
        ["-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", str(audio_path), "-ac", "1", "-ar", "16000", str(dest)],
    )
    return dest
