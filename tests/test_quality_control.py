"""Tests del control de calidad (sin FFmpeg real)."""

from __future__ import annotations

from pathlib import Path

from src.quality_control import (
    _parse_black,
    _parse_silence,
    save_report,
    validate_video,
)

BLACK_LOG = """
[blackdetect @ 0000] black_start:1.2 black_end:2.7 black_duration:1.5
[blackdetect @ 0000] black_start:8.0 black_end:9.0 black_duration:1.0
"""

SILENCE_LOG = """
[silencedetect @ 0000] silence_start: 0
[silencedetect @ 0000] silence_end: 2.5 | silence_duration: 2.5
[silencedetect @ 0000] silence_start: 12
[silencedetect @ 0000] silence_end: 13.5 | silence_duration: 1.5
"""


def test_parse_black() -> None:
    total, segments = _parse_black(BLACK_LOG)
    assert segments == 2
    assert round(total, 2) == 2.5


def test_parse_silence() -> None:
    assert round(_parse_silence(SILENCE_LOG), 2) == 4.0


def test_missing_file_fails(tmp_path: Path) -> None:
    report = validate_video(tmp_path / "no-existe.mp4", expected_duration_sec=30.0)
    assert report.passed is False
    assert "file_exists" in report.failures


def test_report_serialization(tmp_path: Path) -> None:
    report = validate_video(tmp_path / "no-existe.mp4", expected_duration_sec=30.0)
    payload = report.to_dict()
    assert payload["passed"] is False
    assert isinstance(payload["checks"], list)
    out = save_report(report, tmp_path / "quality.json")
    assert out.is_file()
    assert '"passed": false' in out.read_text(encoding="utf-8")
