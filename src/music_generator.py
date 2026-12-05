"""Música de fondo del vídeo: dirección de Gemini y síntesis local.

Flujo:

1. Gemini escribe ``VideoScript.music`` (``MusicSpec``): género, emoción,
   atmósfera, tonalidad, escala, progresión, instrumentación, percusión, final y
   semilla, además de la energía objetivo de cada fase de la historia.
2. Este módulo convierte esa dirección en la configuración que consume
   :func:`src.music_engine.render_music`, **construyendo las secciones con la
   línea temporal real** (hook, contexto, desarrollo, clímax, cierre).
3. Se sintetiza el WAV en local con ``numpy`` y se guarda el
   ``music_config.json`` usado, para poder reproducir la pista.

Respaldo: si el motor nuevo falla, se usa el generador histórico
(``assets/music/lambda_adaptive_music_test/music_generator.py``) con una
configuración compatible. La música nunca invalida un vídeo.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any, Final

import numpy as np

try:  # Ejecución como módulo: python -m src.main
    from src.asset_catalog import load_catalog, music_generator_path
    from src.models import MusicSpec, VideoScript
    from src.timeline import Timeline
except ModuleNotFoundError:  # Ejecución directa: python src/main.py
    from asset_catalog import load_catalog, music_generator_path  # type: ignore[no-redef]
    from models import MusicSpec, VideoScript  # type: ignore[no-redef]
    from timeline import Timeline  # type: ignore[no-redef]

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

GENERATOR_TIMEOUT_SEC: Final[float] = 600.0
#: Margen para que el vídeo pueda recortar la música sin quedarse sin cola.
DURATION_MARGIN_SEC: Final[float] = 1.0
SAMPLE_RATE: Final[int] = 44_100


class MusicGenerationError(RuntimeError):
    """Ni el motor nuevo ni el generador histórico pudieron crear la música."""


def build_engine_config(
    spec: MusicSpec, script: VideoScript, timeline: Timeline
) -> dict[str, Any]:
    """Traduce la dirección musical y el guion a la configuración del motor.

    Args:
        spec: Dirección musical del guion.
        script: Guion completo (para nombrar las secciones por plantilla).
        timeline: Línea temporal con duraciones reales.

    Returns:
        Configuración lista para ``render_music``.
    """
    total = max(timeline.total_sec, 5.0) + DURATION_MARGIN_SEC
    sections: list[dict[str, Any]] = []
    for scene, span in zip(script.scenes, timeline.spans, strict=False):
        energy = spec.phase_energy.for_template(scene.template.value)
        sections.append(
            {
                "name": scene.template.value,
                "start_sec": round(span.start_sec, 3),
                "end_sec": round(min(span.end_sec, total), 3),
                "energy": round(energy, 3),
                "density": round(min(1.0, spec.melody_density * (0.5 + energy / 2)), 3),
            }
        )

    return {
        "duration": round(total, 3),
        "bpm": spec.bpm,
        "key_root": spec.key_root.value,
        "scale": spec.scale.value,
        "progression": list(spec.progression),
        "chords": spec.chords.value,
        "genre": spec.genre.value,
        "percussion": spec.percussion.value,
        "bass_style": spec.bass_style.value,
        "lead": spec.lead.value,
        "pad": spec.pad.value,
        "melody_density": spec.melody_density,
        "harmonic_rhythm_bars": spec.harmonic_rhythm_bars,
        "sections": sections,
        "impact_times": [round(position * total, 3) for position in spec.impact_positions],
        "ending": spec.ending.value,
        "seed": spec.variation_seed,
        "tension": spec.tension,
        "brightness": spec.brightness,
        "energy": spec.energy,
    }


def _write_wav(samples: np.ndarray, path: Path, *, sample_rate: int = SAMPLE_RATE) -> Path:
    """Escribe un WAV estéreo de 16 bits con clipping seguro.

    Args:
        samples: Señal ``(n, 2)`` en ``[-1, 1]``.
        path: Ruta del WAV.
        sample_rate: Frecuencia de muestreo.

    Returns:
        La ruta escrita.
    """
    data = np.clip(samples, -1.0, 1.0)
    if data.ndim == 1:
        data = np.column_stack((data, data))
    pcm = (data * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm.tobytes())
    return path


def _legacy_fallback(
    spec: MusicSpec, output_path: Path, *, duration_sec: float, work_dir: Path
) -> Path | None:
    """Genera música con el generador histórico si el motor nuevo falla.

    Args:
        spec: Dirección musical.
        output_path: Ruta del ``.wav``.
        duration_sec: Duración del vídeo.
        work_dir: Carpeta donde dejar la configuración.

    Returns:
        La ruta del audio o ``None`` si tampoco es posible.
    """
    generator = music_generator_path(load_catalog())
    if generator is None:
        return None

    total = round(max(duration_sec, 5.0) + DURATION_MARGIN_SEC, 3)
    legacy = {
        "mood": f"{spec.emotion} / {spec.atmosphere}",
        "music_style": spec.genre.value,
        "bpm": spec.bpm,
        "duration": total,
        "variation_seed": spec.variation_seed,
        "bass": 0.75,
        "drums": 0.6 if spec.percussion.value != "none" else 0.0,
        "melody": spec.melody_density,
        "ambient": 0.7,
        "tension": spec.tension,
        "energy": spec.energy,
        "brightness": spec.brightness,
        "sfx_intensity": 0.4,
        "timeline": [
            {"start": 0.0, "end": round(total * 0.25, 3), "intensity": 0.35},
            {"start": round(total * 0.25, 3), "end": round(total * 0.6, 3), "intensity": 0.6},
            {"start": round(total * 0.6, 3), "end": round(total * 0.85, 3), "intensity": 0.9},
            {"start": round(total * 0.85, 3), "end": total, "intensity": 0.45},
        ],
    }
    config_path = work_dir / "music_config_legacy.json"
    config_path.write_text(json.dumps(legacy, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        completed = subprocess.run(
            [sys.executable, str(generator), str(config_path), str(output_path)],
            cwd=str(generator.parent),
            capture_output=True,
            text=True,
            check=False,
            timeout=GENERATOR_TIMEOUT_SEC,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        LOGGER.warning("El generador de respaldo no se pudo ejecutar: %s", exc)
        return None
    if completed.returncode != 0 or not output_path.is_file():
        tail = "\n".join((completed.stderr or "").splitlines()[-5:])
        LOGGER.warning("El generador de respaldo falló (código %s): %s", completed.returncode, tail)
        return None
    LOGGER.info("Música generada con el generador de respaldo")
    return output_path


def generate_music(
    script: VideoScript,
    timeline: Timeline,
    output_path: Path,
    *,
    work_dir: Path | None = None,
) -> Path | None:
    """Genera la música del vídeo.

    Args:
        script: Guion con la dirección musical.
        timeline: Línea temporal con las duraciones reales.
        output_path: Ruta del ``.wav`` a crear.
        work_dir: Carpeta donde dejar el ``music_config.json`` usado.

    Returns:
        La ruta del audio, o ``None`` si no se pudo generar (el vídeo se produce
        igualmente sin banda sonora).
    """
    folder = work_dir if work_dir is not None else output_path.parent
    folder.mkdir(parents=True, exist_ok=True)
    config = build_engine_config(script.music, script, timeline)
    config_path = folder / "music_config.json"
    config_path.write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    try:
        from src.music_engine import render_music  # noqa: PLC0415
    except ModuleNotFoundError:
        try:
            from music_engine import render_music  # type: ignore[no-redef]  # noqa: PLC0415
        except ModuleNotFoundError:
            LOGGER.warning("No hay motor musical nuevo; se usa el generador de respaldo")
            return _legacy_fallback(
                spec=script.music,
                output_path=output_path,
                duration_sec=timeline.total_sec,
                work_dir=folder,
            )

    LOGGER.info(
        "Componiendo música: %s en %s %s, %d bpm, %.1f s (semilla %d)",
        script.music.genre.value,
        script.music.key_root.value,
        script.music.scale.value,
        script.music.bpm,
        timeline.total_sec,
        script.music.variation_seed,
    )
    try:
        samples = render_music(config, sample_rate=SAMPLE_RATE)
        if samples is None or len(samples) == 0:
            raise MusicGenerationError("el motor devolvió una señal vacía")
        _write_wav(samples, output_path, sample_rate=SAMPLE_RATE)
    except Exception as exc:  # noqa: BLE001 - la música no debe tumbar el vídeo
        LOGGER.warning("El motor musical falló (%s); se usa el respaldo", exc)
        return _legacy_fallback(
            spec=script.music,
            output_path=output_path,
            duration_sec=timeline.total_sec,
            work_dir=folder,
        )

    LOGGER.info(
        "Música lista: %s (%.2f MB)", output_path.name, output_path.stat().st_size / 1024**2
    )
    return output_path
