"""Synthetic media. Generated with ffmpeg lavfi and numpy. No copyrighted material."""

from __future__ import annotations

import json
import wave
from pathlib import Path

import numpy as np

from clipforge.core.config import AppConfig
from clipforge.core.ffmpeg import run_ffmpeg


def write_wav(path: Path, audio: np.ndarray, sample_rate: int) -> None:
    """Write mono 16-bit PCM."""
    clipped = np.clip(audio, -1, 1)
    pcm = (clipped * 32767).astype(np.int16)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm.tobytes())


def signal_audio(sample_rate: int = 16000, duration: int = 180) -> np.ndarray:
    """Speech-level noise, shout bursts at 20/70/130s, silence in the dead zones."""
    rng = np.random.default_rng(7)
    audio = np.zeros(sample_rate * duration, dtype=np.float32)
    def noise(start: float, end: float, amp: float) -> None:
        a = int(start * sample_rate)
        b = int(end * sample_rate)
        audio[a:b] += rng.normal(0, amp, b - a).astype(np.float32)
    noise(0, 85, 0.04)
    noise(110, 148, 0.04)
    noise(172, 180, 0.04)
    for burst in (20, 70, 130):
        a = int(burst * sample_rate)
        b = int((burst + 1.0) * sample_rate)
        times = np.arange(b - a) / sample_rate
        audio[a:b] += (0.75 * np.sin(2 * np.pi * 3000 * times)).astype(np.float32)
    return audio


def build_signal_fixture(directory: Path, config: AppConfig, *, with_video: bool = False) -> dict[str, Path]:
    """3-minute audio: bursts, a silent loading stretch, and a dead-air stretch."""
    directory.mkdir(parents=True, exist_ok=True)
    wav = directory / "signal.wav"
    video = directory / "signal.mp4"
    write_wav(wav, signal_audio(), 16000)
    if with_video:
        run_ffmpeg(
            config,
            [
                "-f", "lavfi", "-i", "testsrc=size=160x90:rate=8:duration=90",
                "-f", "lavfi", "-i", "color=c=gray:size=160x90:rate=8:duration=20",
                "-f", "lavfi", "-i", "testsrc=size=160x90:rate=8:duration=70",
                "-i", str(wav),
                "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]",
                "-map", "[v]", "-map", "3:a",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-shortest",
                str(video),
            ],
        )
    chat = directory / "chat.json"
    messages = []
    # One message in every analysis bin keeps the baseline flat. Spikes add extra lines.
    t = 0.0
    while t < 180:
        messages.append({"t": round(t, 3), "user": "baseline", "text": "hello", "emotes": [], "badges": []})
        t += 0.1
    for spike in (25.0, 75.0, 135.0):
        for offset in range(40):
            messages.append(
                {
                    "t": round(spike + (offset % 8) * 0.1, 3),
                    "user": f"viewer{offset}",
                    "text": "KEKW clip it",
                    "emotes": ["KEKW"],
                    "badges": [],
                }
            )
    chat.write_text(json.dumps({"messages": messages}), encoding="utf-8")
    words = []
    index = 0
    for punch, token in ((20.0, "haha"), (70.0, "clutch"), (130.0, "wow")):
        t = punch - 12
        while t < punch + 16:
            text = "ready." if abs(t - (punch - 8)) < 0.2 else token if abs(t - punch) < 0.2 else "going"
            words.append({"text": text, "start": round(t, 3), "end": round(t + 0.35, 3), "confidence": 0.95, "index": index})
            index += 1
            t += 0.5
    transcript = directory / "transcript.json"
    transcript.write_text(json.dumps({"words": words, "language": "en", "source": "fixture"}), encoding="utf-8")
    return {"video": video, "wav": wav, "chat": chat, "transcript": transcript}


def build_render_fixture(directory: Path, config: AppConfig) -> dict[str, Path]:
    """Short dark 720p clip with one shout, speech noise, chat lag, and a transcript."""
    directory.mkdir(parents=True, exist_ok=True)
    duration = 45
    sample_rate = 16000
    rng = np.random.default_rng(3)
    audio = np.zeros(sample_rate * duration, dtype=np.float32)
    a, b = int(4 * sample_rate), int(40 * sample_rate)
    audio[a:b] += rng.normal(0, 0.04, b - a).astype(np.float32)
    punch = 16.0
    start = int(punch * sample_rate)
    end = int((punch + 1.0) * sample_rate)
    times = np.arange(end - start) / sample_rate
    audio[start:end] += (0.8 * np.sin(2 * np.pi * 3000 * times)).astype(np.float32)
    wav = directory / "render.wav"
    write_wav(wav, audio, sample_rate)
    video = directory / "render.mp4"
    run_ffmpeg(
        config,
        [
            "-f", "lavfi", "-i", f"color=c=0x808080:s=1280x720:r=30:d={duration}",
            "-i", str(wav),
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest",
            str(video),
        ],
    )
    words = []
    t = 6.0
    index = 0
    while t < 40:
        if abs(t - 8.0) < 0.15:
            text = "ready."
        elif abs(t - punch) < 0.15:
            text = "haha"
        else:
            text = "moment"
        words.append({"text": text, "start": round(t, 3), "end": round(t + 0.3, 3), "confidence": 0.99, "index": index})
        index += 1
        t += 0.45
    transcript = directory / "transcript.json"
    transcript.write_text(json.dumps({"words": words, "language": "en", "source": "fixture"}), encoding="utf-8")
    messages = [{"t": 21.0 + i * 0.08, "user": f"u{i}", "text": "KEKW", "emotes": ["KEKW"], "badges": []} for i in range(10)]
    chat = directory / "chat.json"
    chat.write_text(json.dumps({"messages": messages}), encoding="utf-8")
    return {"video": video, "transcript": transcript, "chat": chat, "punchline": punch}
