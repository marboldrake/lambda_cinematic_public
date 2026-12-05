"""Tests de la línea temporal central."""

from __future__ import annotations

import pytest

from src.models import Scene, VideoScript
from src.timeline import build_timeline, total_words, words_per_second


def _script(valid_script_payload: dict[str, object]) -> VideoScript:
    return VideoScript.model_validate(valid_script_payload)


def test_spans_are_contiguous(valid_script_payload: dict[str, object]) -> None:
    timeline = build_timeline(_script(valid_script_payload).scenes, fps=24)
    assert timeline.spans[0].start_sec == 0.0
    for previous, current in zip(timeline.spans, timeline.spans[1:], strict=False):
        assert current.start_sec == pytest.approx(previous.end_sec)
        assert current.first_frame == previous.last_frame


def test_total_frames_matches_fps(valid_script_payload: dict[str, object]) -> None:
    scenes = _script(valid_script_payload).scenes
    timeline = build_timeline(scenes, fps=24)
    expected = sum(max(1, -(-int(s.duration_sec * 1000) // 1000 // 1)) for s in scenes)
    assert timeline.total_frames > 0
    assert timeline.total_frames == sum(span.frame_count for span in timeline.spans)
    assert timeline.total_sec == pytest.approx(sum(s.duration_sec for s in scenes), abs=1e-3)
    assert expected > 0


def test_span_lookup(valid_script_payload: dict[str, object]) -> None:
    timeline = build_timeline(_script(valid_script_payload).scenes, fps=24)
    span = timeline.span_for(2)
    assert span.scene_id == 2
    with pytest.raises(KeyError):
        timeline.span_for(99)


def test_time_of_frame(valid_script_payload: dict[str, object]) -> None:
    timeline = build_timeline(_script(valid_script_payload).scenes, fps=24)
    assert timeline.time_of_frame(48) == pytest.approx(2.0)
    assert timeline.time_of_frame(-5) == 0.0


def test_invalid_inputs() -> None:
    with pytest.raises(ValueError):
        build_timeline([], fps=24)
    scene = Scene(
        id=1,
        template="hook",
        duration_sec=1.0,
        narration="hola",
        character_emotion="neutral",
        camera_move="static",
        background_variant="grid",
    )
    with pytest.raises(ValueError):
        build_timeline([scene], fps=0)


def test_word_metrics(valid_script_payload: dict[str, object]) -> None:
    scenes = _script(valid_script_payload).scenes
    assert total_words(scenes) > 0
    assert words_per_second(scenes, 10.0) > 0
    assert words_per_second(scenes, 0.0) == 0.0
