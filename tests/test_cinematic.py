"""Pruebas del motor cinematográfico: perfiles, payload y configuración."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from src.models import VideoScript
from src.renderer import DEFAULT_VISUAL_PROFILE, VISUAL_PROFILES

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_default_profile_is_medium() -> None:
    assert DEFAULT_VISUAL_PROFILE == "medium"
    assert set(VISUAL_PROFILES) == {"low", "medium", "high"}


def test_payload_includes_visual_profile(valid_script_payload: dict[str, object]) -> None:
    from src.asset_catalog import load_catalog
    from src.renderer import _scene_payload

    script = VideoScript.model_validate(valid_script_payload)
    catalog = load_catalog()
    payload = _scene_payload(
        script.scenes[0],
        1080,
        1920,
        character_id=script.character,
        root=PROJECT_ROOT,
        catalog=catalog,
        visual_profile="high",
    )
    assert payload["visual_profile"] == "high"
    assert isinstance(payload["grade"], dict)
    assert payload["grade"]["strength"] > 0


def test_invalid_profile_falls_back_in_javascript() -> None:
    """El perfil inválido no rompe la página: el JS resuelve a medium."""
    source = (PROJECT_ROOT / "lib" / "cinematic" / "profiles.js").read_text(encoding="utf-8")
    assert "resolveProfile" in source
    assert "'medium'" in source or '"medium"' in source


def test_profiles_have_monotonic_cost() -> None:
    """HIGH no puede costar menos que MEDIUM, y MEDIUM menos que LOW."""
    source = (PROJECT_ROOT / "lib" / "cinematic" / "profiles.js").read_text(encoding="utf-8")

    def block(name: str) -> str:
        start = source.index(f"{name}: {{")
        end = source.index("},", start)
        return source[start:end]

    def setting(block_text: str, key: str) -> int:
        for line in block_text.splitlines():
            if line.strip().startswith(f"{key}:"):
                value = line.split(":", 1)[1].strip().rstrip(",")
                return int(value)
        raise AssertionError(f"falta {key}")

    low = block("low")
    medium = block("medium")
    high = block("high")

    for key in ("particles", "lightShafts", "depthLayers"):
        assert setting(low, key) <= setting(medium, key) <= setting(high, key)


def test_cinematic_modules_exist() -> None:
    expected = {
        "profiles.js",
        "dof.js",
        "lighting.js",
        "camera_rig.js",
        "ink.js",
        "stage.js",
    }
    found = {path.name for path in (PROJECT_ROOT / "lib" / "cinematic").glob("*.js")}
    assert expected <= found


def test_templates_are_cinematic() -> None:
    template = (PROJECT_ROOT / "templates" / "index.html").read_text(encoding="utf-8")
    assert "createCinematicStage" in template
    assert "createCinematicCharacter" in template
    assert "resolveProfile" in template
    scene = (PROJECT_ROOT / "templates" / "cinematic_scene.js").read_text(encoding="utf-8")
    for name in ("buildHook", "buildContext", "buildDevelopment", "buildClimax", "buildClose"):
        assert name in scene


def test_javascript_syntax() -> None:
    """Todos los módulos ES deben parsear con Node (si Node está disponible)."""
    if shutil.which("node") is None:
        pytest.skip("node no está en PATH")
    completed = subprocess.run(
        ["python", str(PROJECT_ROOT / "scripts" / "check_js.py")],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(PROJECT_ROOT),
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_workflow_is_manual_only() -> None:
    workflow = (PROJECT_ROOT / ".github" / "workflows" / "cinematic.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch" in workflow
    assert "schedule:" not in workflow or "# schedule:" in workflow
    assert "UPLOAD_TO_YOUTUBE: \"false\"" in workflow
    assert "VISUAL_PROFILE" in workflow


def test_summary_records_profile(tmp_path: Path) -> None:
    """El resumen de la tanda debe poder registrar el perfil visual."""
    source = (PROJECT_ROOT / "src" / "main.py").read_text(encoding="utf-8")
    assert '"visual_profile": visual_profile' in source
