"""Tests del esquema del guion."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.models import VideoScript
from src.script_provider import load_offline_script, shared_assets


def test_valid_script(valid_script_payload: dict[str, object]) -> None:
    script = VideoScript.model_validate(valid_script_payload)
    assert len(script.scenes) == 5
    assert script.scenes[0].template.value == "hook"
    assert script.scenes[1].template.value == "context"
    assert script.scenes[-1].template.value == "close"


def test_first_scene_must_be_hook(valid_script_payload: dict[str, object]) -> None:
    payload = copy.deepcopy(valid_script_payload)
    payload["scenes"][0]["template"] = "development"  # type: ignore[index]
    with pytest.raises(ValidationError, match="hook"):
        VideoScript.model_validate(payload)


def test_second_scene_must_be_context(valid_script_payload: dict[str, object]) -> None:
    payload = copy.deepcopy(valid_script_payload)
    payload["scenes"][1]["template"] = "development"  # type: ignore[index]
    with pytest.raises(ValidationError, match="context"):
        VideoScript.model_validate(payload)


def test_consecutive_camera_repeat_rejected(valid_script_payload: dict[str, object]) -> None:
    payload = copy.deepcopy(valid_script_payload)
    payload["scenes"][1]["camera_move"] = "dolly_in"  # type: ignore[index]
    with pytest.raises(ValidationError, match="repiten el movimiento"):
        VideoScript.model_validate(payload)


def test_needs_three_distinct_emotions(valid_script_payload: dict[str, object]) -> None:
    payload = copy.deepcopy(valid_script_payload)
    for scene in payload["scenes"]:  # type: ignore[union-attr]
        scene["character_emotion"] = "neutral"
    with pytest.raises(ValidationError, match="emociones distintas"):
        VideoScript.model_validate(payload)


def test_title_length_limit(valid_script_payload: dict[str, object]) -> None:
    payload = copy.deepcopy(valid_script_payload)
    payload["title"] = "x" * 71
    with pytest.raises(ValidationError):
        VideoScript.model_validate(payload)


def test_extra_fields_rejected(valid_script_payload: dict[str, object]) -> None:
    payload = copy.deepcopy(valid_script_payload)
    payload["campo_inventado"] = "no permitido"
    with pytest.raises(ValidationError):
        VideoScript.model_validate(payload)


def test_last_scene_must_be_close(valid_script_payload: dict[str, object]) -> None:
    payload = copy.deepcopy(valid_script_payload)
    payload["scenes"][-1]["template"] = "development"  # type: ignore[index]
    with pytest.raises(ValidationError, match="close"):
        VideoScript.model_validate(payload)


def test_needs_all_five_templates(valid_script_payload: dict[str, object]) -> None:
    payload = copy.deepcopy(valid_script_payload)
    # Quitar el climax deja el vídeo sin una de las cinco plantillas.
    payload["scenes"][3]["template"] = "development"  # type: ignore[index]
    with pytest.raises(ValidationError, match="plantillas"):
        VideoScript.model_validate(payload)


def test_needs_two_backgrounds(valid_script_payload: dict[str, object]) -> None:
    payload = copy.deepcopy(valid_script_payload)
    for scene in payload["scenes"]:  # type: ignore[union-attr]
        scene["background_asset"] = "nature/nature_1"
    with pytest.raises(ValidationError, match="fondos distintos"):
        VideoScript.model_validate(payload)


def test_needs_three_poses(valid_script_payload: dict[str, object]) -> None:
    payload = copy.deepcopy(valid_script_payload)
    for scene in payload["scenes"]:  # type: ignore[union-attr]
        scene["character_pose"] = "explicativo"
    with pytest.raises(ValidationError, match="poses distintas"):
        VideoScript.model_validate(payload)


def test_needs_sfx_cues(valid_script_payload: dict[str, object]) -> None:
    payload = copy.deepcopy(valid_script_payload)
    for scene in payload["scenes"]:  # type: ignore[union-attr]
        scene["sfx_cues"] = []
    with pytest.raises(ValidationError, match="efectos de sonido"):
        VideoScript.model_validate(payload)


def test_publish_at_must_be_iso_with_timezone(valid_script_payload: dict[str, object]) -> None:
    payload = copy.deepcopy(valid_script_payload)
    payload["publish_at_utc"] = "mañana a las seis"
    with pytest.raises(ValidationError, match="ISO 8601"):
        VideoScript.model_validate(payload)


def test_publish_at_requires_timezone(valid_script_payload: dict[str, object]) -> None:
    payload = copy.deepcopy(valid_script_payload)
    payload["publish_at_utc"] = "2030-01-01T10:00:00"
    with pytest.raises(ValidationError, match="zona horaria"):
        VideoScript.model_validate(payload)


def test_music_progression_must_be_diatonic(valid_script_payload: dict[str, object]) -> None:
    payload = copy.deepcopy(valid_script_payload)
    payload["music"]["progression"] = [0, 5, 9]  # type: ignore[index]
    with pytest.raises(ValidationError, match="grados entre 0 y 6"):
        VideoScript.model_validate(payload)


def test_music_progression_cannot_repeat_following_degree(
    valid_script_payload: dict[str, object],
) -> None:
    payload = copy.deepcopy(valid_script_payload)
    payload["music"]["progression"] = [0, 3, 3, 4]  # type: ignore[index]
    with pytest.raises(ValidationError, match="mismo grado seguido"):
        VideoScript.model_validate(payload)


def test_music_impacts_must_be_relative(valid_script_payload: dict[str, object]) -> None:
    payload = copy.deepcopy(valid_script_payload)
    payload["music"]["impact_positions"] = [0.5, 1.5]  # type: ignore[index]
    with pytest.raises(ValidationError, match="0.0 a 1.0"):
        VideoScript.model_validate(payload)


def test_phase_energy_returns_per_template(valid_script_payload: dict[str, object]) -> None:
    script = VideoScript.model_validate(valid_script_payload)
    assert script.music.phase_energy.for_template("climax") == pytest.approx(0.9)
    assert script.music.phase_energy.for_template("close") == pytest.approx(0.3)
    assert script.music.phase_energy.for_template("desconocida") == pytest.approx(0.6)


def test_fixture_scripts_are_valid_offline() -> None:
    fixtures = sorted((Path(__file__).resolve().parent / "fixtures").glob("*.json"))
    assert fixtures
    for path in fixtures:
        script = load_offline_script(path)
        templates = {scene.template.value for scene in script.scenes}
        assert templates == {"hook", "context", "development", "climax", "close"}
        assert script.character


def test_fixture_scripts_do_not_share_assets() -> None:
    fixtures = sorted((Path(__file__).resolve().parent / "fixtures").glob("*.json"))
    first, second = (load_offline_script(path) for path in fixtures[:2])
    assert shared_assets(first, second) == []
