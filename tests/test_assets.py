"""Tests de la resolución de assets y de los perfiles de canal."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from src.asset_catalog import (
    background_hero,
    character_image,
    load_catalog,
    resolve_background,
    resolve_character,
    resolve_pose,
    resolve_sfx,
    sfx_duration,
)
from src.asset_validation import AssetPlanError, check_assets
from src.channels import ChannelError, list_channels, load_channel
from src.models import VideoScript

#: En el repositorio público los assets se montan desde la biblioteca privada.
ASSETS_ON_DISK = (
    Path(__file__).resolve().parent.parent
    / "assets"
    / "Personajes"
    / "abogado"
    / "abogado_explicativo.png"
).is_file()
needs_assets = pytest.mark.skipif(not ASSETS_ON_DISK, reason="assets viven en lambda-assets-library")


@pytest.fixture()
def catalog() -> dict[str, object]:
    return load_catalog()


def test_catalog_has_expected_content(catalog: dict[str, object]) -> None:
    characters = catalog.get("characters", {})
    assert isinstance(characters, dict)
    assert len(characters) >= 10
    assert "abogado" in characters
    assert len(catalog.get("background_ids", [])) >= 20  # type: ignore[arg-type]
    assert len(catalog.get("sfx", {})) >= 400  # type: ignore[arg-type]


def test_sfx_durations_were_measured(catalog: dict[str, object]) -> None:
    durations = [
        cue.get("duration_sec")
        for cue in catalog.get("sfx", {}).values()  # type: ignore[union-attr]
    ]
    measured = [value for value in durations if isinstance(value, (int, float))]
    assert measured
    assert all(value > 0 for value in measured)


def test_resolve_character_accepts_typos(catalog: dict[str, object]) -> None:
    assert resolve_character(catalog, "astronauta") == "astonauta"
    assert resolve_character(catalog, "Guerrero Romano") == "guerro_romano"
    assert resolve_character(catalog, "inventado") is None


def test_resolve_pose_aliases(catalog: dict[str, object]) -> None:
    assert resolve_pose(catalog, "abogado", "walking") == "caminando"
    assert resolve_pose(catalog, "abogado", "feliz") == "feliz"
    assert resolve_pose(catalog, "abogado", "bailando") is None


@needs_assets
def test_resolve_background_and_hero(catalog: dict[str, object]) -> None:
    resolved = resolve_background(catalog, "nature 3")
    assert resolved is not None
    hero = background_hero(catalog, resolved)
    assert hero is not None
    assert Path(hero).is_file()


def test_resolve_sfx_and_duration(catalog: dict[str, object]) -> None:
    resolved = resolve_sfx(catalog, "extras/mixkit_air_woosh_1489")
    assert resolved == "extras/mixkit_air_woosh_1489"
    assert (sfx_duration(catalog, resolved) or 0) > 0
    assert resolve_sfx(catalog, "extras/no_existe") is None


@needs_assets
def test_character_image_exists_for_poses(catalog: dict[str, object]) -> None:
    image = character_image(catalog, "abogado", "explicativo")
    assert image is not None
    assert Path(image).is_file()


def test_check_assets_canonicalizes_payload(
    valid_script_payload: dict[str, object], catalog: dict[str, object]
) -> None:
    payload = copy.deepcopy(valid_script_payload)
    payload["character"] = "abogado"
    script = VideoScript.model_validate(payload)
    channel = load_channel("what_if")
    result = check_assets(script, catalog, channel)
    assert result.character == "abogado"
    assert all(scene.background_asset for scene in result.scenes)


def test_unknown_background_is_reported(
    valid_script_payload: dict[str, object], catalog: dict[str, object]
) -> None:
    payload = copy.deepcopy(valid_script_payload)
    # Una sola familia (para pasar la coherencia artística) pero inexistente.
    for index, scene in enumerate(payload["scenes"]):  # type: ignore[union-attr]
        scene["background_asset"] = "marte/crater" if index % 2 == 0 else "marte/duna"
    script = VideoScript.model_validate(payload)
    with pytest.raises(AssetPlanError, match="fondo desconocido"):
        check_assets(script, catalog, load_channel("what_if"))


def test_unknown_sfx_is_reported(
    valid_script_payload: dict[str, object], catalog: dict[str, object]
) -> None:
    payload = copy.deepcopy(valid_script_payload)
    payload["scenes"][0]["sfx_cues"][0]["asset"] = "extras/inventado"  # type: ignore[index]
    script = VideoScript.model_validate(payload)
    with pytest.raises(AssetPlanError, match="efecto desconocido"):
        check_assets(script, catalog, load_channel("what_if"))


def test_locked_channel_forces_character(
    valid_script_payload: dict[str, object], catalog: dict[str, object]
) -> None:
    payload = copy.deepcopy(valid_script_payload)
    payload["character"] = "abogado"
    # El canal astronauta solo admite fondos de sus familias permitidas; se usa
    # una sola familia de las suyas para pasar también la coherencia artística.
    variants = ["postapocalypce1/bright", "postapocalypce2/bright", "postapocalypce3/pale"]
    for index, scene in enumerate(payload["scenes"]):  # type: ignore[union-attr]
        scene["background_asset"] = "apocaliptic/" + variants[index % len(variants)]
    script = VideoScript.model_validate(payload)
    channel = load_channel("astronauta")
    result = check_assets(script, catalog, channel)
    assert result.character == "astonauta"
    assert all(scene.character_pose for scene in result.scenes)


def test_locked_channel_rejects_foreign_background(
    valid_script_payload: dict[str, object], catalog: dict[str, object]
) -> None:
    payload = copy.deepcopy(valid_script_payload)
    for index, scene in enumerate(payload["scenes"]):  # type: ignore[union-attr]
        scene["background_asset"] = "city/city_2" if index % 2 == 0 else "city/city_3"
    script = VideoScript.model_validate(payload)
    with pytest.raises(AssetPlanError, match="no está permitido"):
        check_assets(script, catalog, load_channel("astronauta"))


def test_channel_files_are_listed() -> None:
    assert "what_if" in list_channels()


def test_missing_channel_raises() -> None:
    with pytest.raises(ChannelError):
        load_channel("canal_inexistente")


@needs_assets
def test_pose_sequence_varies_per_scene(catalog: dict[str, object]) -> None:
    from src.models import VideoScript
    from src.renderer import _pose_sequence

    payload = load_offline_payload()
    script = VideoScript.model_validate(payload)
    root = Path.cwd()
    sequences = [_pose_sequence(scene, script.character, catalog, root) for scene in script.scenes]
    assert all(sequence for sequence in sequences)
    poses = [sequence[0]["pose"] for sequence in sequences]
    assert len(set(poses)) >= 3, poses
    # Alguna escena debe cambiar de pose a mitad.
    assert any(len(sequence) > 1 for sequence in sequences)


def load_offline_payload() -> dict[str, object]:
    import json

    path = Path(__file__).resolve().parent / "fixtures" / "script_01.json"
    return json.loads(path.read_text(encoding="utf-8"))
