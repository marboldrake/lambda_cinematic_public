"""Rasgos de audio para comparar composiciones (sin dependencias nuevas).

Se usan en las pruebas y en el diagnóstico del motor musical: dos músicas no son
"distintas" porque lo diga la semilla, sino porque su espectro, su ritmo y su
perfil armónico se diferencian de forma medible.

Todo se calcula con ``numpy`` sobre el archivo ya decodificado a WAV.
"""

from __future__ import annotations

import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import numpy as np

SR_TARGET: Final[int] = 22_050
FRAME: Final[int] = 2048
HOP: Final[int] = 512
#: Nombres de las 12 clases de altura, en orden de semitonos desde Do.
PITCH_CLASSES: Final[tuple[str, ...]] = (
    "C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B",
)


@dataclass(frozen=True)
class AudioFeatures:
    """Resumen medible de una pista."""

    duration_sec: float
    rms: float
    spectral_centroid: float
    spectral_flatness: float
    band_low: float
    band_mid: float
    band_high: float
    onset_rate: float
    pitch_classes: tuple[float, ...]

    def as_dict(self) -> dict[str, object]:
        """Devuelve el resumen como diccionario serializable."""
        return {
            "duration_sec": round(self.duration_sec, 3),
            "rms": round(self.rms, 4),
            "spectral_centroid": round(self.spectral_centroid, 1),
            "spectral_flatness": round(self.spectral_flatness, 4),
            "band_low": round(self.band_low, 4),
            "band_mid": round(self.band_mid, 4),
            "band_high": round(self.band_high, 4),
            "onset_rate": round(self.onset_rate, 3),
            "pitch_classes": tuple(round(value, 4) for value in self.pitch_classes),
        }


def load_wav(path: Path, *, target_rate: int = SR_TARGET) -> np.ndarray:
    """Lee un WAV y devuelve una señal mono normalizada.

    Args:
        path: Archivo WAV (8/16/32 bits, uno o dos canales).
        target_rate: Frecuencia de muestreo deseada.

    Returns:
        Señal mono en ``float32`` con valores en ``[-1, 1]``.

    Raises:
        ValueError: Si el archivo no es WAV PCM válido.
    """
    with wave.open(str(path), "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        frames = handle.readframes(handle.getnframes())

    if width == 2:
        data = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768
    elif width == 4:
        data = np.frombuffer(frames, dtype="<i4").astype(np.float32) / 2147483648
    elif width == 1:
        data = (np.frombuffer(frames, dtype="<u1").astype(np.float32) - 128) / 128
    else:
        raise ValueError(f"Ancho de muestra no soportado: {width}")

    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)

    if rate != target_rate and data.size:
        new_length = int(round(data.size * target_rate / rate))
        indices = np.linspace(0, data.size - 1, new_length)
        data = np.interp(indices, np.arange(data.size), data).astype(np.float32)

    return data


def _frames(signal: np.ndarray) -> np.ndarray:
    """Parte la señal en ventanas con solape (Hanning)."""
    if signal.size < FRAME:
        padded = np.zeros(FRAME, dtype=np.float32)
        padded[: signal.size] = signal
        signal = padded
    count = 1 + (signal.size - FRAME) // HOP
    windows = np.lib.stride_tricks.sliding_window_view(signal, FRAME)[::HOP][:count]
    return windows * np.hanning(FRAME).astype(np.float32)


def pitch_class_histogram(signal: np.ndarray, *, rate: int = SR_TARGET) -> tuple[float, ...]:
    """Perfil de clases de altura (aproximación tipo croma).

    Args:
        signal: Señal mono.
        rate: Frecuencia de muestreo.

    Returns:
        Vector normalizado de 12 valores (Do..Si).
    """
    if signal.size == 0:
        return tuple(0.0 for _ in PITCH_CLASSES)

    windows = _frames(signal)
    spectrum = np.abs(np.fft.rfft(windows, axis=1))
    freqs = np.fft.rfftfreq(FRAME, d=1.0 / rate)

    energy = np.zeros(12, dtype=np.float64)
    band = (freqs > 55) & (freqs < 2000)
    band_energy = spectrum[:, band].sum(axis=0)
    for index, frequency in enumerate(freqs[band]):
        midi = 69 + 12 * np.log2(frequency / 440.0)
        pitch_class = int(round(midi)) % 12
        energy[pitch_class] += float(band_energy[index])

    total = energy.sum()
    if total <= 0:
        return tuple(0.0 for _ in PITCH_CLASSES)
    return tuple(float(value) for value in energy / total)


def analyze(path: Path, *, rate: int = SR_TARGET) -> AudioFeatures:
    """Calcula el resumen de rasgos de una pista.

    Args:
        path: Archivo WAV.
        rate: Frecuencia de muestreo de trabajo.

    Returns:
        El resumen con duración, energía, brillo, bandas, densidad de ataques y
        perfil de clases de altura.
    """
    signal = load_wav(path, target_rate=rate)
    duration = signal.size / rate if rate else 0.0
    if signal.size == 0:
        return AudioFeatures(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, tuple(0.0 for _ in PITCH_CLASSES))

    rms = float(np.sqrt(np.mean(signal**2)))

    windows = _frames(signal)
    magnitude = np.abs(np.fft.rfft(windows, axis=1)) + 1e-9
    freqs = np.fft.rfftfreq(FRAME, d=1.0 / rate)
    centroid = float(
        np.mean(np.sum(magnitude * freqs, axis=1) / np.sum(magnitude, axis=1))
    )
    flatness = float(np.mean(np.exp(np.mean(np.log(magnitude), axis=1)) / np.mean(magnitude, axis=1)))

    power = magnitude**2
    total_power = float(power.sum()) or 1.0
    band_low = float(power[:, freqs < 200].sum()) / total_power
    band_mid = float(power[:, (freqs >= 200) & (freqs < 2000)].sum()) / total_power
    band_high = float(power[:, freqs >= 2000].sum()) / total_power

    envelope = np.sqrt(np.mean(windows**2, axis=1))
    if envelope.size > 2:
        difference = np.diff(envelope)
        threshold = 0.25 * float(np.std(difference)) + 1e-6
        onset_rate = float((difference > threshold).sum()) / max(duration, 1e-6)
    else:
        onset_rate = 0.0

    return AudioFeatures(
        duration_sec=duration,
        rms=rms,
        spectral_centroid=centroid,
        spectral_flatness=flatness,
        band_low=band_low,
        band_mid=band_mid,
        band_high=band_high,
        onset_rate=onset_rate,
        pitch_classes=pitch_class_histogram(signal, rate=rate),
    )


def difference(first: AudioFeatures, second: AudioFeatures) -> dict[str, float]:
    """Compara dos resúmenes y devuelve las distancias normalizadas.

    Args:
        first: Rasgos de la primera pista.
        second: Rasgos de la segunda.

    Returns:
        Diccionario con distancias en ``[0, 1]`` (0 = idénticas) y la distancia
        armónica calculada como distancia de coseno entre perfiles de altura.
    """
    centroid_scale = max(first.spectral_centroid, second.spectral_centroid, 1.0)
    return {
        "centroid": abs(first.spectral_centroid - second.spectral_centroid) / centroid_scale,
        "bands": (
            abs(first.band_low - second.band_low)
            + abs(first.band_mid - second.band_mid)
            + abs(first.band_high - second.band_high)
        )
        / 2.0,
        "onsets": abs(first.onset_rate - second.onset_rate)
        / max(first.onset_rate, second.onset_rate, 1e-6),
        "chroma": 1.0 - _cosine(first.pitch_classes, second.pitch_classes),
        "rms": abs(first.rms - second.rms) / max(first.rms, second.rms, 1e-6),
    }


def _cosine(first: tuple[float, ...], second: tuple[float, ...]) -> float:
    """Similitud de coseno entre dos vectores."""
    a = np.asarray(first, dtype=np.float64)
    b = np.asarray(second, dtype=np.float64)
    denominator = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denominator <= 0:
        return 0.0
    return float(np.dot(a, b) / denominator)
