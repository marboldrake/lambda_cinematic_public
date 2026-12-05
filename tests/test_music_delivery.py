"""Pruebas de entrega musical: dos vídeos, dos canciones distintas.

No basta con que cambie la semilla: se comparan rasgos de audio reales
(centroide, bandas, ataques y perfil de clases de altura) de las dos músicas que
generaría la tanda de los fixtures.
"""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

from src.audio_features import analyze, difference
from src.models import VideoScript
from src.script_provider import load_offline_script
from src.timeline import build_timeline

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _render(spec_script: VideoScript, output: Path) -> Path:
    """Genera la música de un guion con el motor real."""
    from src.music_engine import render_music
    from src.music_generator import build_engine_config

    timeline = build_timeline(spec_script.scenes, 24)
    config = build_engine_config(spec_script.music, spec_script, timeline)
    samples = render_music(config)
    assert samples.ndim == 2 and samples.shape[1] == 2
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(str(output), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(44_100)
        handle.writeframes(pcm.tobytes())
    return output


def test_two_fixture_videos_get_measurably_different_music(tmp_path: Path) -> None:
    """Las dos direcciones musicales de la tanda no son la misma canción."""
    first = load_offline_script(FIXTURES / "script_01.json")
    second = load_offline_script(FIXTURES / "script_02.json")

    first_music = _render(_shorten(first), tmp_path / "music_01.wav")
    second_music = _render(_shorten(second), tmp_path / "music_02.wav")

    a = analyze(first_music)
    b = analyze(second_music)
    distances = difference(a, b)

    # La armonía (clases de altura) debe cambiar de verdad, no solo la mezcla.
    assert distances["chroma"] > 0.12, f"armonía demasiado parecida: {distances}"
    assert distances["bands"] > 0.02, f"mismas bandas: {distances}"
    assert max(distances["centroid"], distances["onsets"], distances["rms"]) > 0.05


def _shorten(script: VideoScript) -> VideoScript:
    """Reduce las duraciones para que la prueba no tarde (las fases se mantienen)."""
    for scene in script.scenes:
        scene.duration_sec = min(scene.duration_sec, 4.0)
    return script
