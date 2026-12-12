"""Kill-feed rows and minimap dots are counted without a real VOD."""

from __future__ import annotations

import shutil

import numpy as np

from clipforge.signals.fights import apply_game
from clipforge.signals.hud import _name_hit, count_red_dots, count_text_rows, name_in_image


def test_stacked_rows_and_red_dots() -> None:
    import cv2

    feed = np.zeros((120, 160, 3), dtype=np.uint8)
    feed[10:16, 8:140] = 255
    feed[30:36, 8:140] = 255
    feed[50:56, 8:140] = 255
    assert count_text_rows(feed) >= 2
    mini = np.zeros((120, 160, 3), dtype=np.uint8)
    for x in (30, 70, 110):
        cv2.circle(mini, (x, 60), 6, (0, 0, 255), thickness=-1)
    assert count_red_dots(mini, area_min=0.0015, area_max=0.05) >= 2
    assert count_red_dots(np.zeros_like(mini), area_min=0.0015, area_max=0.05) == 0


def test_watched_name_matches_a_close_read() -> None:
    assert _name_hit("kill ob1cobi", "ob1cobi")
    assert _name_hit("nothing here", "ob1cobi") is False


def test_tesseract_reads_the_name_when_installed() -> None:
    if shutil.which("tesseract") is None:
        return
    import cv2

    image = np.zeros((90, 360, 3), dtype=np.uint8)
    cv2.putText(image, "ob1cobi", (12, 58), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (255, 255, 255), 2, cv2.LINE_AA)
    assert name_in_image(image, "ob1cobi")


def test_valorant_hud_corners(app_config) -> None:
    cfg = apply_game(app_config, "valorant")
    hud = cfg.games["valorant"].hud
    assert hud is not None
    assert hud.watch_name == "ob1cobi"
    assert hud.kill_feed.x == 0
    assert hud.minimap.x > 0.5
    assert hud.red_dots_min == 2
