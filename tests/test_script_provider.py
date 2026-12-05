"""Tests del proveedor de guiones y de la detección de duplicados."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.models import VideoScript
from src.script_provider import (
    load_offline_script,
    offline_scripts,
    similarity,
    too_similar,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_identical_scripts_are_similar(valid_script_payload: dict[str, object]) -> None:
    script = VideoScript.model_validate(valid_script_payload)
    assert similarity(script, script) == pytest.approx(1.0)
    assert too_similar(script, script)


def test_different_scripts_are_not_similar() -> None:
    first = load_offline_script(FIXTURES / "script_01.json")
    second = load_offline_script(FIXTURES / "script_02.json")
    assert similarity(first, second) < 0.6
    assert not too_similar(first, second)


def test_offline_loading_returns_both_fixtures() -> None:
    scripts = offline_scripts(FIXTURES)
    assert len(scripts) == 2
    assert all(isinstance(item, VideoScript) for item in scripts)


def test_missing_offline_script_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_offline_script(tmp_path / "no-existe.json")


def test_offline_directory_missing_returns_empty(tmp_path: Path) -> None:
    assert offline_scripts(tmp_path / "vacia") == []
