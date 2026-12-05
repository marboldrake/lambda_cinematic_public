"""Pruebas de los módulos nuevos: assets 2.5D, descubrimiento, SFX y subtítulos."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("PIL", reason="Pillow es necesario para generar assets 2.5D")

from lib.asset_discovery import (
    ALLOWED_ANIMATIONS,
    detect_overlays,
    detect_primitive,
    discover_assets,
)
from lib.procedural_assets import SUPPORTED_KINDS, generate_asset, generate_set
from lib.sfx_engine import MAX_TOTAL, MIN_SEPARATION_SEC, plan_sfx
from src.asset_catalog import load_catalog
from src.captions import build_ass, caption_band, caption_payload
from src.models import VideoScript
from src.timeline import build_timeline

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture()
def script() -> VideoScript:
    import json as _json

    payload = _json.loads((FIXTURES / "script_01.json").read_text(encoding="utf-8"))
    return VideoScript.model_validate(payload)


@pytest.fixture()
def catalog() -> dict[str, object]:
    return load_catalog()


def test_generate_asset_creates_sheet_and_metadata(tmp_path: Path) -> None:
    record = generate_asset("pulse", tmp_path, frames=8, size=64)
    sheet = Path(record.sheet_path)
    assert sheet.is_file()
    assert record.frames == 8
    assert record.animation == "inflate_object"

    from PIL import Image

    with Image.open(sheet) as image:
        assert image.size == (64 * 8, 64)

    meta = json.loads(sheet.with_suffix(".json").read_text(encoding="utf-8"))
    assert meta["kind"] == "pulse"
    assert meta["animation"] in ALLOWED_ANIMATIONS


def test_generate_asset_is_cached(tmp_path: Path) -> None:
    first = generate_asset("fall", tmp_path, frames=6, size=48)
    second = generate_asset("fall", tmp_path, frames=6, size=48)
    assert first.id == second.id
    assert first.sheet_path == second.sheet_path


def test_generate_asset_rejects_unknown_kind(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        generate_asset("hologram", tmp_path)


def test_generate_set_covers_all_kinds(tmp_path: Path) -> None:
    records = generate_set(list(SUPPORTED_KINDS), tmp_path)
    assert {record.kind for record in records} == set(SUPPORTED_KINDS)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Los pulmones se expanden para respirar", "pulse"),
        ("Newton descubrió que la gravedad atrae los objetos", "fall"),
        ("El procesador ejecuta datos por sus circuitos", "flow"),
        ("El imperio romano construyó una red de calzadas", "reveal"),
    ],
)
def test_detect_primitive(text: str, expected: str) -> None:
    primitive, reason = detect_primitive(text)
    assert primitive == expected
    assert reason


def test_detect_primitive_without_concepts() -> None:
    primitive, reason = detect_primitive("Hola.")
    assert primitive is None
    assert "sin conceptos" in reason


def test_detect_overlays_matches_catalog(catalog: dict[str, object]) -> None:
    overlays = detect_overlays("El precio del bitcoin y el oro subieron", catalog)
    assert overlays
    assert all(item in (catalog.get("overlays") or {}) for item in overlays)


def test_discover_assets_generates_animations(
    tmp_path: Path, script: VideoScript, catalog: dict[str, object]
) -> None:
    plan = discover_assets(script, catalog, tmp_path / "anim", use_ai=False)
    assert plan.source == "heuristica"
    assert len(plan.scenes) == len(script.scenes)
    animated = [item for item in plan.scenes if item.animation]
    assert animated, "alguna escena debe recibir animación"
    assert Path(animated[0].animation.sheet_path).is_file()


def test_discover_assets_uses_cache(
    tmp_path: Path, script: VideoScript, catalog: dict[str, object]
) -> None:
    cache = tmp_path / "cache"
    first = discover_assets(script, catalog, tmp_path / "anim", use_ai=False, cache_dir=cache)
    second = discover_assets(script, catalog, tmp_path / "anim", use_ai=False, cache_dir=cache)
    assert list(cache.glob("discovery_*.json"))
    assert first.source == "heuristica"
    assert second.source == "heuristica" or second.source == "heuristica"


def test_sfx_respects_separation_and_cap(script: VideoScript, catalog: dict[str, object]) -> None:
    timeline = build_timeline(script.scenes, 24)
    items = plan_sfx(script, timeline, catalog)
    assert 0 < len(items) <= MAX_TOTAL
    times = [item.at_sec for item in items]
    assert times == sorted(times)
    for first, second in zip(times, times[1:], strict=False):
        assert second - first >= MIN_SEPARATION_SEC
    assert all(item.gain <= 0.9 for item in items)
    assert all(item.asset in (catalog.get("sfx") or {}) for item in items)


def test_sfx_adds_climax_impact(script: VideoScript, catalog: dict[str, object]) -> None:
    timeline = build_timeline(script.scenes, 24)
    items = plan_sfx(script, timeline, catalog)
    climax = next(
        (span for span, scene in zip(timeline.spans, script.scenes, strict=False)
         if scene.template.value == "climax"),
        None,
    )
    assert climax is not None
    assert any(climax.start_sec <= item.at_sec < climax.end_sec for item in items)


def test_sfx_animation_event(script: VideoScript, catalog: dict[str, object]) -> None:
    timeline = build_timeline(script.scenes, 24)
    scene_id = script.scenes[1].id
    items = plan_sfx(script, timeline, catalog, animations={scene_id: 0.4})
    span = timeline.span_for(scene_id)
    assert any(abs(item.at_sec - (span.start_sec + 0.4)) < 0.01 for item in items)


def test_caption_band_keeps_text_off_character() -> None:
    anchor, vertical = caption_band("development")
    assert anchor == "top"
    assert vertical <= 0.2

    anchor_close, vertical_close = caption_band("close")
    assert anchor_close == "top"
    assert vertical_close <= 0.2


def test_ass_places_caption_by_band(tmp_path: Path, script: VideoScript) -> None:
    from src.captions import CaptionLine, Word

    line = CaptionLine(
        words=(Word(text="hola", start_sec=0.0, end_sec=0.5),),
        start_sec=0.0,
        end_sec=0.5,
        anchor="top",
        vertical=0.17,
    )
    content = build_ass([line], tmp_path / "s.ass", width=1080, height=1920).read_text(
        encoding="utf-8"
    )
    assert "\\an8" in content
    assert "\\pos(540,326)" in content


def test_caption_payload_includes_band(script: VideoScript) -> None:
    from src.captions import CaptionLine, Word

    payload = caption_payload(
        [
            CaptionLine(
                words=(Word(text="hola", start_sec=0.0, end_sec=0.4),),
                start_sec=0.0,
                end_sec=0.4,
            )
        ]
    )
    assert payload[0]["anchor"] in {"top", "bottom"}
    assert 0.0 < float(payload[0]["vertical"]) < 1.0
