"""Pruebas del motor musical procedural de ``src.music_engine``.

Se comprueba el contrato de :func:`render_music` (forma, duración, rango,
determinismo) y, sobre todo, que dos direcciones musicales distintas producen
señales mediblemente distintas: perfil de clases de altura, RMS y tasa de
ataques. Los rasgos armónicos se calculan con el utilitario ya existente
:func:`src.audio_features.pitch_class_histogram`.
"""

from __future__ import annotations

import numpy as np
import pytest

from src.audio_features import pitch_class_histogram
from src.music_engine import render_music

SAMPLE_RATE = 44_100

#: Dirección musical base reutilizada por varias pruebas.
BASE: dict[str, object] = {
    "duration": 10.0,
    "bpm": 110,
    "key_root": "A",
    "scale": "major",
    "progression": [0, 2, 5, 4],
    "chords": "triads",
    "genre": "cinematic",
    "percussion": "cinematic",
    "bass_style": "sub",
    "lead": "bell",
    "pad": "warm",
    "melody_density": 0.5,
    "harmonic_rhythm_bars": 2,
    "ending": "resolve",
    "seed": 7,
    "tension": 0.5,
    "brightness": 0.6,
    "energy": 0.7,
}

#: Catástrofe: Re menor, 90 BPM, percusión y pad cinematográficos.
CATASTROPHE: dict[str, object] = {
    "duration": 14.0,
    "bpm": 90,
    "key_root": "D",
    "scale": "minor",
    "progression": [0, 5, 3, 4],
    "chords": "triads",
    "genre": "cinematic",
    "percussion": "cinematic",
    "bass_style": "sub",
    "lead": "bell",
    "pad": "dark",
    "melody_density": 0.35,
    "harmonic_rhythm_bars": 2,
    "ending": "resolve",
    "seed": 11,
    "tension": 0.8,
    "brightness": 0.25,
    "energy": 0.8,
    "sections": [
        {"name": "calma", "start_sec": 0.0, "end_sec": 6.0, "energy": 0.25, "density": 0.2},
        {"name": "caida", "start_sec": 6.0, "end_sec": 14.0, "energy": 0.95, "density": 0.5},
    ],
    "impact_times": [6.0],
}

#: Tecnología: La mayor, 128 BPM, electrónica con bombo a cuatro tiempos.
TECHNOLOGY: dict[str, object] = {
    "duration": 14.0,
    "bpm": 128,
    "key_root": "A",
    "scale": "major",
    "progression": [0, 2, 5, 4],
    "chords": "sevenths",
    "genre": "electronic",
    "percussion": "electronic",
    "bass_style": "saw",
    "lead": "synth",
    "pad": "bright",
    "melody_density": 0.7,
    "harmonic_rhythm_bars": 1,
    "ending": "cut",
    "seed": 11,
    "tension": 0.35,
    "brightness": 0.85,
    "energy": 0.8,
    "sections": [
        {"name": "intro", "start_sec": 0.0, "end_sec": 3.0, "energy": 0.55, "density": 0.55},
        {"name": "drop", "start_sec": 3.0, "end_sec": 14.0, "energy": 0.95, "density": 0.85},
    ],
    "impact_times": [3.0],
}


def _mono(audio: np.ndarray) -> np.ndarray:
    """Mezcla la señal estéreo a mono.

    Args:
        audio: Señal ``(n, 2)``.

    Returns:
        Señal mono en ``float32``.
    """
    return audio.mean(axis=1)


def _rms(signal: np.ndarray) -> float:
    """Energía RMS de una señal (acepta mono o estéreo)."""
    data = signal.astype(np.float64)
    return float(np.sqrt(np.mean(np.square(data))))


def _onset_rate(signal: np.ndarray, rate: int = SAMPLE_RATE) -> float:
    """Ataques detectados por segundo, con la misma idea que ``audio_features``.

    Args:
        signal: Señal mono.
        rate: Frecuencia de muestreo.

    Returns:
        Tasa de ataques en ataques/segundo.
    """
    frame = 2048
    hop = 512
    if signal.size < frame:
        signal = np.pad(signal, (0, frame - signal.size))
    count = 1 + (signal.size - frame) // hop
    windows = np.lib.stride_tricks.sliding_window_view(signal, frame)[::hop][:count]
    windows = windows * np.hanning(frame).astype(np.float32)
    envelope = np.sqrt(np.mean(windows**2, axis=1))
    difference = np.diff(envelope)
    threshold = 0.25 * float(np.std(difference)) + 1e-6
    return float((difference > threshold).sum()) / (signal.size / rate)


def _chroma(audio: np.ndarray) -> np.ndarray:
    """Perfil de clases de altura de la mezcla mono."""
    return np.asarray(pitch_class_histogram(_mono(audio), rate=SAMPLE_RATE))


def _relative_difference(first: float, second: float) -> float:
    """Diferencia relativa entre dos valores positivos."""
    return abs(first - second) / max(first, second, 1e-9)


@pytest.mark.parametrize("duration", [5.5, 7.3])
def test_forma_duracion_rango_y_sin_nan(duration: float) -> None:
    """La señal cumple forma, duración exacta, dtype y rango."""
    audio = render_music({**BASE, "duration": duration})

    assert audio.dtype == np.float32
    assert audio.ndim == 2
    assert audio.shape[1] == 2
    assert audio.shape[0] == round(duration * SAMPLE_RATE)
    assert np.isfinite(audio).all()
    assert not np.isnan(audio).any()
    assert float(np.max(np.abs(audio))) <= 1.0
    assert 0.02 < _rms(_mono(audio)) < 0.35


def test_determinismo_con_la_misma_semilla() -> None:
    """La misma configuración produce la misma señal; otra semilla, no."""
    config = {**BASE, "duration": 8.0, "melody_density": 0.6}

    first = render_music(config)
    second = render_music(config)
    assert np.array_equal(first, second)

    other = render_music({**config, "seed": 1234})
    assert not np.array_equal(first, other)
    assert _rms(first - other) > 1e-6


def test_direcciones_musicales_distintas() -> None:
    """Catástrofe en Re menor y tecnología en La mayor no son la misma música."""
    catastrophe = render_music(CATASTROPHE)
    technology = render_music(TECHNOLOGY)

    catastrophe_chroma = _chroma(catastrophe)
    technology_chroma = _chroma(technology)
    similarity = float(
        np.dot(catastrophe_chroma, technology_chroma)
        / (np.linalg.norm(catastrophe_chroma) * np.linalg.norm(technology_chroma))
    )
    assert 1.0 - similarity > 0.15

    catastrophe_rms = _rms(_mono(catastrophe))
    technology_rms = _rms(_mono(technology))
    rms_difference = _relative_difference(catastrophe_rms, technology_rms)
    rate_difference = _relative_difference(
        _onset_rate(_mono(catastrophe)),
        _onset_rate(_mono(technology)),
    )
    assert rms_difference > 0.08 or rate_difference > 0.15


def test_genero_y_percusion_cambian_la_senal() -> None:
    """Con la misma tonalidad, cambiar género y percusión cambia la señal."""
    cinematic = _mono(render_music({**BASE, "duration": 10.0}))
    electronic_config = {
        **BASE,
        "duration": 10.0,
        "genre": "electronic",
        "percussion": "four_on_floor",
    }
    electronic = _mono(render_music(electronic_config))

    correlation = float(np.corrcoef(cinematic, electronic)[0, 1])
    rms_difference = _relative_difference(_rms(cinematic), _rms(electronic))
    rate_difference = _relative_difference(_onset_rate(cinematic), _onset_rate(electronic))
    assert correlation < 0.95 or rms_difference > 0.05 or rate_difference > 0.15


def test_secciones_cambian_la_energia() -> None:
    """Una sección de clímax suena bastante más fuerte que una de introducción."""
    config: dict[str, object] = {
        "duration": 20.0,
        "bpm": 90,
        "key_root": "D",
        "scale": "minor",
        "genre": "cinematic",
        "percussion": "cinematic",
        "seed": 3,
        "sections": [
            {"name": "intro", "start_sec": 0.0, "end_sec": 10.0, "energy": 0.05, "density": 0.05},
            {"name": "climax", "start_sec": 10.0, "end_sec": 20.0, "energy": 1.0, "density": 1.0},
        ],
    }
    audio = _mono(render_music(config))
    window = int(8 * SAMPLE_RATE)
    first = audio[:window]
    last = audio[-window:]

    assert _rms(first) > 0.005
    assert _rms(last) > _rms(first) * 1.5
