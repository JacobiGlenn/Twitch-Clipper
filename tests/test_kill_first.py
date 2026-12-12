"""Kill-first ranking, clip-count fill, caption timing, and the subtitle off switch."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtWidgets import QApplication

from clipforge.core.models import Candidate, JobOptions, MomentJudgement, Transcript, WordToken
from clipforge.core.pipeline import Pipeline
from clipforge.edit.captions import align_caption_words, chunk_words, write_ass
from clipforge.edit.edl import make_edl
from clipforge.edit.remap import remap_words
from clipforge.gui.main_window import MainWindow, _RunThread
from clipforge.ingest.fast_take import ProbeHit, _rank_kill_windows
from clipforge.select.blocks import fill_to_count
from clipforge.select.scoring import score_window
from clipforge.signals.fights import apply_game
from clipforge.signals.hud import HudReading


def _candidate(start: float, score: float, *, kills: int = 0, hud: float = 0.0, action: float = 0.0) -> Candidate:
    judgement = MomentJudgement(
        keep=True,
        start=start,
        end=start + 20,
        punchline_ts=start + 4,
        hook_title="Watch This Moment",
    )
    return Candidate(
        clip_id=0,
        start=start,
        end=start + 20,
        punchline_ts=start + 4,
        score=score,
        judgement=judgement,
        kill_count=kills,
        hud_score=hud,
        action_score=action,
    )


def test_valorant_kill_window_outranks_talk(app_config) -> None:
    cfg = apply_game(app_config, "valorant")
    hz = cfg.sample_rate_hz
    count = int(40 * hz)
    talk = {
        "audio_loudness": np.full(count, 2.4),
        "audio_shout": np.full(count, 1.8),
        "speech_energy": np.ones(count),
        "transcript_excitement": np.full(count, 2.0),
        "audio_burst": np.zeros(count),
        "visual_motion": np.full(count, 0.2),
    }
    fight = dict(talk)
    fight["audio_burst"] = np.zeros(count)
    fight["audio_burst"][80:110] = 8.0
    fight["visual_motion"] = np.full(count, 0.2)
    fight["visual_motion"][80:110] = 4.0
    talk_score = score_window(4, 28, 12, talk, cfg, speech_fraction=0.9, silence_fraction=0.05, music_fraction=0.0, combo=True)
    fight_score = score_window(4, 28, 12, fight, cfg, speech_fraction=0.4, silence_fraction=0.05, music_fraction=0.0, combo=True)
    assert fight_score.score > talk_score.score


def test_three_minute_kill_count_lifts_the_busy_window(app_config) -> None:
    hits = [
        ProbeHit(0, 100, 20, kill_count=0),
        ProbeHit(60, 160, 18, kill_count=3),
        ProbeHit(120, 220, 18, kill_count=2),
        ProbeHit(400, 460, 22, kill_count=0),
    ]
    ranked = _rank_kill_windows(hits, app_config)
    by_peak = {hit.peak_s: hit.score for hit in ranked}
    assert by_peak[160] > by_peak[100]
    assert by_peak[160] > by_peak[460]


def test_fill_uses_the_next_best_when_the_first_pick_is_short() -> None:
    kept = [_candidate(10, 9.0, kills=2)]
    review = [
        _candidate(80, 6.0, kills=1),
        _candidate(140, 5.5, kills=0),
        _candidate(200, 4.0, kills=4),
    ]
    filled = fill_to_count(
        kept,
        review,
        3,
        overlaps_used=lambda item: False,
        overlaps_kept=lambda item, chosen: any(abs(item.start - other.start) < 30 for other in chosen),
    )
    assert len(filled) == 3
    assert filled[1].kill_count == 4


def test_caption_lead_and_trim_keep_words_on_the_spoken_time(app_config) -> None:
    words = [WordToken(index=0, text="clutch", start=2.40, end=2.80)]
    aligned = align_caption_words(words, app_config, duration_s=8)
    assert aligned[0].start == words[0].start - app_config.captions.lead_s
    edl = make_edl(1.0, 6.0, 2.5, [(1.0, 1.8)])
    remapped = remap_words(words, edl)
    shifted = align_caption_words(remapped, app_config, edl.duration_s)
    assert shifted
    assert shifted[0].start >= 0
    assert shifted[0].end <= edl.duration_s + 0.05


def test_subtitles_off_writes_no_spoken_ass_lines(tmp_path, app_config) -> None:
    preset = next(iter(app_config.platforms.values()))
    style = next(iter(app_config.caption_styles.values()))
    dest = tmp_path / "off.ass"
    write_ass([], dest, style, preset, app_config, "Watch This Moment")
    text = dest.read_text(encoding="utf-8")
    assert "Dialogue: 0," not in text
    words = [
        WordToken(index=0, text="one", start=0.2, end=0.4),
        WordToken(index=1, text="tap", start=0.45, end=0.7),
        WordToken(index=2, text="him", start=0.75, end=1.0),
    ]
    chunks = chunk_words(words, 4, 2, 32)
    on = tmp_path / "on.ass"
    write_ass(chunks, on, style, preset, app_config, "Watch This Moment")
    assert "Dialogue: 0," in on.read_text(encoding="utf-8")


def test_home_subtitle_toggle_reaches_the_job(tmp_path, app_config, monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    window = MainWindow(app_config, skip_wizard=True)
    window.set_destination(tmp_path)
    monkeypatch.setattr(_RunThread, "start", lambda self: None)
    window.link_input.setText("https://www.twitch.tv/videos/2956233994")
    window.captions_toggle.setChecked(False)
    window._begin(test=False)
    assert window._last_request is not None
    assert window._last_request.options.captions_enabled is False
    app.processEvents()


def test_captions_off_skips_whisper_when_nothing_else_needs_speech(tmp_path, app_config, monkeypatch) -> None:
    called = {"n": 0}

    def boom(*_args, **_kwargs):
        called["n"] += 1
        raise AssertionError("whisper should stay off")

    monkeypatch.setattr("clipforge.core.pipeline.transcribe", boom)
    pipeline = Pipeline(app_config)
    options = JobOptions(captions_enabled=False, llm_provider="off", mode="local_analysis")
    transcript = pipeline._transcript(options, tmp_path / "missing.wav", {}, 12.0, app_config, [])
    assert isinstance(transcript, Transcript)
    assert transcript.words == []
    assert called["n"] == 0
    on = JobOptions(captions_enabled=True, llm_provider="off", transcript_path=None)
    assert pipeline._needs_transcript(on) is True
    assert pipeline._needs_transcript(options) is False


def test_hud_reading_counts_rising_skulls() -> None:
    reading = HudReading(12.0, 3, 2, 4)
    assert reading.kill_count == 3
    assert reading.peak_skulls >= 2
