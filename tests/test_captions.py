"""Tests de los subtítulos animados y del rótulo de cierre."""

from __future__ import annotations

from pathlib import Path

from src.captions import (
    CaptionLine,
    Word,
    build_ass,
    build_captions,
    caption_payload,
    closing_title,
    closing_title_payload,
    group_words,
    load_words,
)
from src.models import VideoScript
from src.timeline import build_timeline


def test_group_words_respects_limits() -> None:
    words = [
        Word(text=f"palabra{i}", start_sec=float(i), end_sec=float(i) + 0.4)
        for i in range(10)
    ]
    groups = group_words(words, max_words=3, max_chars=100, max_sec=5.0)
    assert len(groups) >= 4
    assert all(len(group) <= 3 for group in groups)


def test_group_words_starts_new_group_on_gap() -> None:
    words = [
        Word(text="uno", start_sec=0.0, end_sec=0.3),
        Word(text="dos", start_sec=0.4, end_sec=0.7),
        Word(text="tres", start_sec=5.0, end_sec=5.4),
    ]
    groups = group_words(words, max_sec=1.0)
    assert [len(group) for group in groups] == [2, 1]


def test_build_captions_offsets_by_scene_start() -> None:
    words = [Word(text="hola", start_sec=0.5, end_sec=0.9)]
    lines = build_captions(words, scene_start_sec=10.0, scene_end_sec=13.0)
    assert len(lines) == 1
    assert lines[0].start_sec == 10.5
    assert lines[0].end_sec == 10.9


def test_build_captions_clamps_to_scene_bounds() -> None:
    words = [Word(text="hola", start_sec=0.0, end_sec=9.0)]
    lines = build_captions(words, scene_start_sec=2.0, scene_end_sec=4.0)
    assert lines[0].end_sec <= 4.0


def test_build_ass_writes_karaoke_and_pop(tmp_path: Path) -> None:
    lines = [
        CaptionLine(
            words=(
                Word(text="uno", start_sec=0.0, end_sec=0.4),
                Word(text="dos", start_sec=0.4, end_sec=0.9),
            ),
            start_sec=0.0,
            end_sec=0.9,
            highlight_index=0,
        )
    ]
    path = build_ass(lines, tmp_path / "subs.ass", width=1080, height=1920)
    content = path.read_text(encoding="utf-8")
    assert "[Script Info]" in content
    assert "PlayResY: 1920" in content
    assert "\\fscx78" in content  # entrada con pop
    assert "\\c&H0000E5FF" in content  # palabra activa resaltada
    assert content.count("Dialogue:") == 2


def test_build_ass_has_one_event_per_word(tmp_path: Path) -> None:
    words = tuple(
        Word(text=f"w{i}", start_sec=float(i) * 0.5, end_sec=float(i) * 0.5 + 0.4)
        for i in range(4)
    )
    lines = [CaptionLine(words=words, start_sec=0.0, end_sec=2.0)]
    path = build_ass(lines, tmp_path / "subs.ass", width=1080, height=1920)
    assert path.read_text(encoding="utf-8").count("Dialogue:") == 4


def test_load_words_reads_tts_output(tmp_path: Path) -> None:
    path = tmp_path / "scene_01.words.json"
    path.write_text(
        '[{"text": "hola", "start": 0.1, "end": 0.4}]', encoding="utf-8"
    )
    words = load_words(path)
    assert len(words) == 1
    assert words[0].text == "hola"
    assert words[0].start_sec == 0.1


def test_load_words_missing_returns_empty(tmp_path: Path) -> None:
    assert load_words(tmp_path / "no-existe.json") == []


def test_caption_payload_serializes_times() -> None:
    lines = [
        CaptionLine(
            words=(Word(text="hola", start_sec=1.0, end_sec=1.5),),
            start_sec=1.0,
            end_sec=1.5,
        )
    ]
    payload = caption_payload(lines)
    assert payload[0]["startSec"] == 1.0
    assert payload[0]["words"][0]["text"] == "hola"

def test_closing_title_extracts_last_question(valid_script_payload: dict[str, object]) -> None:
    payload = dict(valid_script_payload)
    payload["scenes"] = [dict(scene) for scene in valid_script_payload["scenes"]]  # type: ignore[arg-type]
    payload["scenes"][-1]["narration"] = "Eso es todo. ¿Te atreverías a probarlo?"  # type: ignore[index]
    script = VideoScript.model_validate(payload)
    timeline = build_timeline(script.scenes, 24)
    title = closing_title(script, timeline)
    assert title is not None
    assert title.text == "¿Te atreverías a probarlo?"
    span = timeline.span_for(script.scenes[-1].id)
    assert span.start_sec <= title.start_sec < title.end_sec


def test_closing_title_falls_back_to_narration(valid_script_payload: dict[str, object]) -> None:
    payload = dict(valid_script_payload)
    payload["scenes"] = [dict(scene) for scene in valid_script_payload["scenes"]]  # type: ignore[arg-type]
    payload["scenes"][-1]["narration"] = "Esto cierra el vídeo sin pregunta."  # type: ignore[index]
    script = VideoScript.model_validate(payload)
    timeline = build_timeline(script.scenes, 24)
    title = closing_title(script, timeline)
    assert title is not None
    assert title.text.startswith("Esto cierra")


def test_closing_title_truncates_long_text(valid_script_payload: dict[str, object]) -> None:
    payload = dict(valid_script_payload)
    payload["scenes"] = [dict(scene) for scene in valid_script_payload["scenes"]]  # type: ignore[arg-type]
    long_text = "¿" + " ".join(["palabra"] * 40) + "?"
    payload["scenes"][-1]["narration"] = long_text  # type: ignore[index]
    script = VideoScript.model_validate(payload)
    timeline = build_timeline(script.scenes, 24)
    title = closing_title(script, timeline)
    assert title is not None
    assert len(title.text) <= 82


def test_ass_contains_title_events(tmp_path: Path) -> None:
    lines = [
        CaptionLine(
            words=(Word(text="hola", start_sec=0.0, end_sec=0.5),),
            start_sec=0.0,
            end_sec=0.5,
        )
    ]
    from src.captions import ClosingTitle

    title = ClosingTitle(text="¿LO SABÍAS?", start_sec=1.0, end_sec=2.0, stagger_sec=0.05)
    path = build_ass(lines, tmp_path / "subs.ass", width=1080, height=1920, title=title)
    content = path.read_text(encoding="utf-8")
    assert "Style: Title" in content
    assert "Montserrat" in content
    title_events = [line for line in content.splitlines() if ",Title," in line]
    assert len(title_events) == len("¿LO SABÍAS?")


def test_closing_title_payload_serializes() -> None:
    from src.captions import ClosingTitle

    payload = closing_title_payload(
        ClosingTitle(text="¿Sí?", start_sec=1.5, end_sec=3.0, stagger_sec=0.04)
    )
    assert payload == {"text": "¿Sí?", "startSec": 1.5, "endSec": 3.0, "staggerSec": 0.04}
    assert closing_title_payload(None) is None

def test_drop_title_duplicates_removes_repeated_question() -> None:
    from src.captions import ClosingTitle, drop_title_duplicates

    title = ClosingTitle(text="¿Lo sabías?", start_sec=10.0, end_sec=15.0)
    lines = [
        CaptionLine(
            words=(Word(text="te", start_sec=9.0, end_sec=9.2), Word(text="contaron.", start_sec=9.2, end_sec=9.6)),
            start_sec=9.0,
            end_sec=9.6,
        ),
        CaptionLine(
            words=(Word(text="¿Lo", start_sec=11.0, end_sec=11.4), Word(text="sabías?", start_sec=11.4, end_sec=12.0)),
            start_sec=11.0,
            end_sec=12.0,
        ),
        CaptionLine(
            words=(Word(text="otra", start_sec=20.0, end_sec=20.4),),
            start_sec=20.0,
            end_sec=20.4,
        ),
    ]
    kept = drop_title_duplicates(lines, title)
    assert [line.text for line in kept] == ["te contaron.", "otra"]
    assert drop_title_duplicates(lines, None) == lines


def test_no_accent_when_group_has_no_highlight(tmp_path: Path) -> None:
    lines = [
        CaptionLine(
            words=(Word(text="uno", start_sec=0.0, end_sec=0.5),),
            start_sec=0.0,
            end_sec=0.5,
        )
    ]
    content = build_ass(lines, tmp_path / "s.ass", width=1080, height=1920).read_text(encoding="utf-8")
    assert "\\c&H0000E5FF" not in content


def test_pick_highlight_prefers_title_keywords() -> None:
    from src.captions import pick_highlight

    words = [
        Word(text="los", start_sec=0, end_sec=0.2),
        Word(text="oceanos", start_sec=0.2, end_sec=0.6),
        Word(text="desaparecerian", start_sec=0.6, end_sec=1.2),
    ]
    index = pick_highlight(words, {"oceanos", "desaparecerian"})
    assert index in (1, 2)
    assert index is not None


def test_pick_highlight_skips_plain_groups() -> None:
    from src.captions import pick_highlight

    words = [Word(text="de", start_sec=0, end_sec=0.2), Word(text="la", start_sec=0.2, end_sec=0.4)]
    assert pick_highlight(words, set()) is None


def test_keywords_of_uses_title_and_hook(valid_script_payload: dict[str, object]) -> None:
    from src.captions import keywords_of

    script = VideoScript.model_validate(valid_script_payload)
    keywords = keywords_of(script)
    assert keywords
    assert all(len(word) >= 5 for word in keywords)
