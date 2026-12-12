"""Optional faster-whisper backend. The package is not required for the rest of the app."""

from __future__ import annotations

from pathlib import Path

from clipforge.core.config import AppConfig
from clipforge.core.errors import TranscriptRequired
from clipforge.core.ffmpeg import run_ffmpeg
from clipforge.core.models import Transcript, WordToken


def transcribe(audio_path: Path, config: AppConfig, spans: list[tuple[float, float]] | None = None) -> Transcript:
    """Transcribe the whole file, or only the given source spans."""
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise TranscriptRequired(
            "No transcript file was provided and faster-whisper is not installed. "
            "Install the whisper extra or pass --transcript."
        ) from exc
    device = config.whisper.device
    compute = config.whisper.compute_type_cpu
    if device == "auto":
        device = "cpu"
        try:
            import torch

            if torch.cuda.is_available():
                device = "cuda"
                compute = config.whisper.compute_type_gpu
        except Exception:
            device = "cpu"
    model = WhisperModel(config.whisper.model, device=device, compute_type=compute)
    words: list[WordToken] = []
    ranges = spans or [(0.0, 10**9)]
    for start, end in ranges:
        piece = audio_path if spans is None else _cut(audio_path, start, end, config)
        offset = 0.0 if spans is None else start
        segments, _info = model.transcribe(
            str(piece),
            word_timestamps=True,
            vad_filter=config.whisper.vad_filter,
            language=config.whisper.language,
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
        if spans is None:
            break
    return Transcript(words=words, language=config.whisper.language, source="faster-whisper")


def _cut(audio_path: Path, start: float, end: float, config: AppConfig) -> Path:
    dest = audio_path.with_name(f"{audio_path.stem}_{int(start)}_{int(end)}.wav")
    run_ffmpeg(
        config,
        ["-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", str(audio_path), "-ac", "1", "-ar", "16000", str(dest)],
    )
    return dest
