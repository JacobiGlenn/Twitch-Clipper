"""Loudness, onset, shout-band energy, silence, and a speech-energy mask."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from scipy import signal

from clipforge.core.config import AppConfig


def read_wav(path: Path) -> tuple[np.ndarray, int]:
    """Read 16-bit PCM wav as float32 in [-1, 1]."""
    import wave

    with wave.open(str(path), "rb") as handle:
        rate = handle.getframerate()
        channels = handle.getnchannels()
        frames = handle.readframes(handle.getnframes())
    data = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return data, rate


def analyze_audio(path: Path, config: AppConfig, progress=None) -> dict[str, np.ndarray]:
    """Return hop-aligned audio features at sample_rate_hz."""
    audio, rate = read_wav(path)
    hz = config.sample_rate_hz
    hop = max(1, int(round(rate / hz)))
    win = max(hop, int(round(rate * config.signals.audio_window_s)))
    if audio.size < win:
        audio = np.pad(audio, (0, win - audio.size))
    shout = _bandpass(audio, rate, config.signals.shout_low_hz, config.signals.shout_high_hz)
    loudness: list[float] = []
    onset_src: list[float] = []
    shout_rms: list[float] = []
    flatness: list[float] = []
    prev_spec: np.ndarray | None = None
    window = np.hanning(win).astype(np.float32)
    hops = max(1, (max(1, audio.size - win + 1) + hop - 1) // hop)
    seen = 0
    for start in range(0, max(1, audio.size - win + 1), hop):
        chunk = audio[start : start + win]
        shout_chunk = shout[start : start + win]
        if chunk.size < win:
            break
        seen += 1
        if progress is not None and seen % 32 == 0:
            progress(min(0.99, seen / hops))
        loudness.append(float(np.sqrt(np.mean(chunk * chunk) + config.signals.mad_epsilon)))
        shout_rms.append(float(np.sqrt(np.mean(shout_chunk * shout_chunk) + config.signals.mad_epsilon)))
        spec = np.abs(np.fft.rfft(chunk * window)) + config.signals.mad_epsilon
        if prev_spec is None:
            onset_src.append(0.0)
        else:
            onset_src.append(float(np.maximum(0, spec - prev_spec).mean()))
        prev_spec = spec
        geo = float(np.exp(np.mean(np.log(spec))))
        flatness.append(geo / float(np.mean(spec)))
    if progress is not None:
        progress(1.0)
    loud = np.asarray(loudness, dtype=np.float64)
    shout_arr = np.asarray(shout_rms, dtype=np.float64)
    onset = np.asarray(onset_src, dtype=np.float64)
    flat = np.asarray(flatness, dtype=np.float64)
    rms_db = 20 * np.log10(np.maximum(loud, config.signals.mad_epsilon))
    silence = (rms_db < config.signals.silence_rms_db).astype(np.float64)
    speech = (rms_db >= config.signals.speech_energy_db).astype(np.float64)
    modulation = _modulation(loud, hz)
    music = (
        (flat < config.signals.music_flatness_max)
        & (rms_db >= config.signals.music_min_rms_db)
        & (modulation < config.signals.music_modulation_max)
    ).astype(np.float64)
    impulse = onset / (loud + config.signals.mad_epsilon)
    win = max(1, int(round(0.6 * hz)))
    burst = np.convolve(impulse, np.ones(win) / win, mode="same")
    return {
        "audio_loudness": loud,
        "audio_onset": onset,
        "audio_shout": shout_arr,
        "audio_burst": burst,
        "silence": silence,
        "speech_energy": speech,
        "music": music,
        "duration_s": np.array([audio.size / rate]),
    }


def _bandpass(audio: np.ndarray, rate: int, low_hz: float, high_hz: float) -> np.ndarray:
    nyquist = rate / 2
    high = min(high_hz, nyquist * 0.95)
    low = max(10.0, min(low_hz, high * 0.5))
    sos = signal.butter(4, [low, high], btype="band", fs=rate, output="sos")
    return signal.sosfilt(sos, audio).astype(np.float32)


def _modulation(loudness: np.ndarray, hz: float) -> np.ndarray:
    win = max(3, int(round(hz)))
    if loudness.size < win:
        return np.zeros_like(loudness)
    kernel = np.ones(win) / win
    mean = np.convolve(loudness, kernel, mode="same")
    var = np.convolve((loudness - mean) ** 2, kernel, mode="same")
    return np.sqrt(np.maximum(var, 0)) / np.maximum(mean, 1e-6)
