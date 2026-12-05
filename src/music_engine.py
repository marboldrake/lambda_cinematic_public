"""Motor de composición y síntesis musical procedural para los Shorts.

A diferencia del generador histórico, este motor no lleva una progresión ni un
motivo melódico fijos: los acordes se construyen sobre los grados de la escala
elegida (``key_root`` + ``scale`` + ``progression``) y la melodía nace de una
caminata aleatoria sobre esa misma escala, condicionada por la densidad, la
tensión y la energía de cada sección. El resultado cambia de verdad según la
dirección musical.

Todo se sintetiza con ``numpy`` y se procesa de forma vectorizada: los únicos
bucles son por nota o por evento rítmico, nunca por muestra.

Claves de ``config`` (todas opcionales; entre paréntesis el valor por defecto):

Args:
    duration: Duración en segundos, 5..180 (30.0).
    bpm: Pulsos por minuto, 60..190 (108).
    key_root: Tónica, ``"C"``..``"B"`` con sostenidos; se aceptan bemoles
        equivalentes (``"Bb"``, ``"Db"``...) (``"A"``).
    scale: ``minor``, ``major``, ``dorian``, ``phrygian``, ``lydian`` o
        ``mixolydian`` (``"minor"``).
    progression: Grados 0..6 de la escala, 2..8 elementos (``(0, 5, 3, 4)``).
    chords: ``triads``, ``sevenths`` o ``power`` (``"triads"``).
    genre: ``cinematic``, ``electronic``, ``ambient``, ``mystery``,
        ``corporate`` o ``trap`` (``"cinematic"``).
    percussion: ``cinematic``, ``electronic``, ``sparse``, ``four_on_floor`` o
        ``none`` (``"cinematic"``).
    bass_style: ``sub``, ``pluck``, ``saw`` o ``none`` (``"sub"``).
    lead: ``bell``, ``flute``, ``synth``, ``piano`` o ``none`` (``"bell"``).
    pad: ``warm``, ``dark``, ``bright`` o ``none`` (``"warm"``).
    melody_density: Densidad melódica 0..1 (0.45).
    harmonic_rhythm_bars: Cada cuántos compases cambia el acorde, 1..4 (2).
    sections: Lista de ``{"name", "start_sec", "end_sec", "energy", "density"}``.
        Si falta, una sola sección que ocupa toda la pieza (energía = ``energy``
        y densidad = ``melody_density``).
    impact_times: Segundos donde suena un golpe grave (vacío).
    ending: ``resolve``, ``cut`` o ``riser`` (``"resolve"``).
    seed: Semilla entera; se normaliza a 32 bits (7).
    tension: Tensión 0..1; abre los intervalos de la melodía y los armónicos
        (0.45).
    brightness: Brillo 0..1; reparte armónicos entre pad, bajo y melodía (0.5).
    energy: Energía global 0..1; sólo actúa como energía por defecto de la
        sección cuando no se envían ``sections`` (0.55).

Los valores continuos fuera de rango se acotan; las claves enumeradas, los
grados y los rangos de duración y BPM se validan y lanzan ``ValueError``.

Ejemplo:
    >>> audio = render_music({"duration": 20, "key_root": "D", "scale": "minor"})
    >>> audio.shape[0] == round(20 * 44100) and audio.dtype == np.float32
    True
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

import numpy as np

DEFAULT_SAMPLE_RATE: Final[int] = 44_100
MIN_DURATION_SEC: Final[float] = 5.0
MAX_DURATION_SEC: Final[float] = 180.0
MIN_BPM: Final[int] = 60
MAX_BPM: Final[int] = 190
BEATS_PER_BAR: Final[int] = 4
TWO_PI: Final[float] = 2.0 * math.pi

#: Valores por defecto de todas las claves de configuración.
DEFAULT_CONFIG: Final[dict[str, Any]] = {
    "duration": 30.0,
    "bpm": 108,
    "key_root": "A",
    "scale": "minor",
    "progression": (0, 5, 3, 4),
    "chords": "triads",
    "genre": "cinematic",
    "percussion": "cinematic",
    "bass_style": "sub",
    "lead": "bell",
    "pad": "warm",
    "melody_density": 0.45,
    "harmonic_rhythm_bars": 2,
    "sections": None,
    "impact_times": (),
    "ending": "resolve",
    "seed": 7,
    "tension": 0.45,
    "brightness": 0.5,
    "energy": 0.55,
}

#: Clase de altura (0 = Do) de cada nombre de tónica aceptado.
_KEY_TO_PITCH_CLASS: Final[dict[str, int]] = {
    "C": 0,
    "B#": 0,
    "C#": 1,
    "DB": 1,
    "D": 2,
    "D#": 3,
    "EB": 3,
    "E": 4,
    "FB": 4,
    "F": 5,
    "E#": 5,
    "F#": 6,
    "GB": 6,
    "G": 7,
    "G#": 8,
    "AB": 8,
    "A": 9,
    "A#": 10,
    "BB": 10,
    "B": 11,
    "CB": 11,
}

#: Semitonos de cada escala desde la tónica.
_SCALE_INTERVALS: Final[dict[str, tuple[int, ...]]] = {
    "major": (0, 2, 4, 5, 7, 9, 11),
    "minor": (0, 2, 3, 5, 7, 8, 10),
    "dorian": (0, 2, 3, 5, 7, 9, 10),
    "phrygian": (0, 1, 3, 5, 7, 8, 10),
    "lydian": (0, 2, 4, 6, 7, 9, 11),
    "mixolydian": (0, 2, 4, 5, 7, 9, 10),
}

#: Grados de escala (respecto a la fundamental del acorde) de cada cifrado.
_CHORD_OFFSETS: Final[dict[str, tuple[int, ...]]] = {
    "triads": (0, 2, 4),
    "sevenths": (0, 2, 4, 6),
    "power": (0, 4),
}

#: Instrumentos y patrones admitidos.
_GENRES: Final[tuple[str, ...]] = (
    "cinematic",
    "electronic",
    "ambient",
    "mystery",
    "corporate",
    "trap",
)
_PERCUSSIONS: Final[tuple[str, ...]] = (
    "cinematic",
    "electronic",
    "sparse",
    "four_on_floor",
    "none",
)
_BASS_STYLES: Final[tuple[str, ...]] = ("sub", "pluck", "saw", "none")
_LEADS: Final[tuple[str, ...]] = ("bell", "flute", "synth", "piano", "none")
_PADS: Final[tuple[str, ...]] = ("warm", "dark", "bright", "none")
_ENDINGS: Final[tuple[str, ...]] = ("resolve", "cut", "riser")


@dataclass(frozen=True)
class _Section:
    """Tramo de la pieza con su nivel de energía y densidad."""

    name: str
    start_sec: float
    end_sec: float
    energy: float
    density: float


@dataclass(frozen=True)
class _Chord:
    """Acorde programado: grados y semitonos desde su fundamental."""

    start_sec: float
    end_sec: float
    degree: int
    intervals: tuple[int, ...]


@dataclass(frozen=True)
class _PadProfile:
    """Parciales y desafinación estéreo de un pad."""

    partials: tuple[tuple[float, float], ...]
    detune: float


@dataclass(frozen=True)
class _GenreProfile:
    """Peso de cada capa y cantidad de espacio (eco) por género."""

    pad_gain: float
    bass_gain: float
    drum_gain: float
    lead_gain: float
    space_send: float


@dataclass(frozen=True)
class _BassProfile:
    """Patrón rítmico y timbre base de un bajo."""

    offsets: tuple[float, ...]
    length_beats: float
    gain: float
    octave_jump: bool


@dataclass(frozen=True)
class _DrumHit:
    """Golpe de percusión relativo al inicio del compás."""

    offset_beats: float
    instrument: str
    velocity: float


@dataclass(frozen=True)
class _Settings:
    """Configuración validada que consume el resto del motor."""

    duration: float
    bpm: int
    key_pc: int
    key_name: str
    scale_name: str
    scale_intervals: tuple[int, ...]
    progression: tuple[int, ...]
    chords: str
    genre: str
    percussion: str
    bass_style: str
    lead: str
    pad: str
    melody_density: float
    harmonic_rhythm_bars: int
    sections: tuple[_Section, ...]
    impact_times: tuple[float, ...]
    ending: str
    seed: int
    tension: float
    brightness: float
    energy: float
    sample_rate: int


#: Parciales (ratio, amplitud) y desafinación de cada color de pad.
_PAD_PROFILES: Final[dict[str, _PadProfile]] = {
    "warm": _PadProfile(
        partials=((1.0, 1.0), (2.0, 0.22), (3.0, 0.09), (4.0, 0.03)),
        detune=0.0012,
    ),
    "dark": _PadProfile(
        partials=((1.0, 1.0), (2.0, 0.07), (3.0, 0.02)),
        detune=0.0008,
    ),
    "bright": _PadProfile(
        partials=((1.0, 1.0), (2.0, 0.40), (3.0, 0.22), (4.0, 0.12), (5.0, 0.06)),
        detune=0.0018,
    ),
}

#: Amplitud base de cada pad antes de aplicar energía y género.
_PAD_GAIN: Final[dict[str, float]] = {"warm": 0.38, "dark": 0.36, "bright": 0.36}

#: Perfiles de género: reparto de capas y cantidad de eco.
_GENRE_PROFILES: Final[dict[str, _GenreProfile]] = {
    "cinematic": _GenreProfile(1.15, 1.00, 1.00, 0.90, 0.22),
    "electronic": _GenreProfile(0.85, 1.15, 1.10, 1.05, 0.06),
    "ambient": _GenreProfile(1.35, 0.70, 0.55, 0.75, 0.32),
    "mystery": _GenreProfile(1.10, 0.85, 0.70, 1.00, 0.26),
    "corporate": _GenreProfile(0.90, 0.95, 0.90, 1.00, 0.08),
    "trap": _GenreProfile(0.75, 1.30, 1.05, 0.95, 0.04),
}

#: Patrón de cada bajo (posiciones en pulsos dentro del compás).
_BASS_PROFILES: Final[dict[str, _BassProfile]] = {
    "sub": _BassProfile(offsets=(0.0, 2.0), length_beats=1.9, gain=0.38, octave_jump=False),
    "pluck": _BassProfile(
        offsets=(0.0, 0.75, 1.5, 2.5, 3.25),
        length_beats=0.42,
        gain=0.40,
        octave_jump=False,
    ),
    "saw": _BassProfile(
        offsets=(0.0, 0.5, 1.0, 2.0, 2.5, 3.0),
        length_beats=0.48,
        gain=0.38,
        octave_jump=True,
    ),
}

#: Amplitud base de cada instrumento de melodía.
_LEAD_GAIN: Final[dict[str, float]] = {
    "bell": 0.35,
    "flute": 0.31,
    "synth": 0.31,
    "piano": 0.35,
}

#: Amplitud base de cada pieza de batería.
_DRUM_GAIN: Final[dict[str, float]] = {"kick": 0.34, "snare": 0.26, "hat": 0.10}


def _gate(value: float, low: float, high: float) -> float:
    """Puerta suave (smoothstep) para que las capas entren y salgan.

    Args:
        value: Nivel actual (energía o densidad).
        low: Umbral por debajo del cual la capa está cerrada.
        high: Umbral por encima del cual la capa está abierta del todo.

    Returns:
        Factor en ``[0, 1]``.
    """
    if high <= low:
        return 1.0
    normalized = min(max((value - low) / (high - low), 0.0), 1.0)
    return normalized * normalized * (3.0 - 2.0 * normalized)


def _clip01(value: float) -> float:
    """Acota un valor continuo al rango ``[0, 1]``.

    Args:
        value: Valor de entrada.

    Returns:
        El valor acotado.

    Raises:
        ValueError: Si el valor no es finito.
    """
    if not math.isfinite(value):
        raise ValueError("el valor debe ser finito")
    return min(max(value, 0.0), 1.0)


def _raw(config: Mapping[str, Any], key: str) -> Any:
    """Lee una clave de la configuración aplicando el valor por defecto."""
    value = config.get(key, DEFAULT_CONFIG[key])
    return DEFAULT_CONFIG[key] if value is None else value


def _number(value: object, *, name: str, minimum: float, maximum: float) -> float:
    """Convierte y valida un número dentro de un rango cerrado."""
    try:
        parsed = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} debe ser numérico") from exc
    if not math.isfinite(parsed) or not minimum <= parsed <= maximum:
        raise ValueError(f"{name} debe estar entre {minimum:g} y {maximum:g}")
    return parsed


def _integer(value: object, *, name: str, minimum: int, maximum: int) -> int:
    """Convierte y valida un entero dentro de un rango cerrado."""
    try:
        parsed = int(round(float(value)))  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} debe ser entero") from exc
    if not minimum <= parsed <= maximum:
        raise ValueError(f"{name} debe estar entre {minimum} y {maximum}")
    return parsed


def _unit_value(config: Mapping[str, Any], key: str) -> float:
    """Lee un valor continuo y lo acota al rango ``[0, 1]``."""
    try:
        value = float(_raw(config, key))  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{key} debe ser numérico") from exc
    return _clip01(value)


def _choice(value: object, options: tuple[str, ...], *, name: str) -> str:
    """Valida una clave enumerada."""
    text = str(value).strip().lower()
    if text not in options:
        raise ValueError(f"{name} debe ser uno de: {', '.join(options)}")
    return text


def _key_pitch_class(value: object) -> tuple[int, str]:
    """Traduce el nombre de la tónica a clase de altura.

    Args:
        value: Nombre de nota, con sostenidos o bemoles.

    Returns:
        Tupla ``(clase_de_altura, nombre_normalizado)``.

    Raises:
        ValueError: Si el nombre no es una nota válida.
    """
    text = str(value).strip().replace("♯", "#").replace("♭", "b").upper()
    if text not in _KEY_TO_PITCH_CLASS:
        raise ValueError(f"key_root no es una nota válida: {value!r}")
    return _KEY_TO_PITCH_CLASS[text], text


def _progression(value: object) -> tuple[int, ...]:
    """Valida la lista de grados de la progresión."""
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise ValueError("progression debe ser una lista de grados 0..6")
    try:
        degrees = tuple(int(degree) for degree in value)
    except (TypeError, ValueError) as exc:
        raise ValueError("progression debe contener enteros") from exc
    if not 2 <= len(degrees) <= 8:
        raise ValueError("progression debe tener entre 2 y 8 grados")
    if any(not 0 <= degree <= 6 for degree in degrees):
        raise ValueError("progression debe contener grados entre 0 y 6")
    return degrees


def _sections(
    value: object,
    *,
    duration: float,
    default_energy: float,
    default_density: float,
) -> tuple[_Section, ...]:
    """Normaliza la lista de secciones y garantiza que cubre la pieza."""
    if value is None:
        return (_Section("completa", 0.0, duration, default_energy, default_density),)
    try:
        items = list(value)  # type: ignore[call-overload]
    except TypeError as exc:
        raise ValueError("sections debe ser una lista de diccionarios") from exc
    if not items:
        return (_Section("completa", 0.0, duration, default_energy, default_density),)

    prepared: list[_Section] = []
    for index, item in enumerate(items):
        if not isinstance(item, Mapping):
            raise ValueError("cada sección de sections debe ser un diccionario")
        try:
            start = float(item.get("start_sec", 0.0))
            end = float(item.get("end_sec", duration))
            energy = _clip01(float(item.get("energy", default_energy)))
            density = _clip01(float(item.get("density", default_density)))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"la sección {index} tiene valores no numéricos") from exc
        start = min(max(start, 0.0), duration)
        end = min(max(end, start), duration)
        if end - start < 1e-3:
            continue
        name = str(item.get("name", f"seccion_{index}"))
        prepared.append(_Section(name, start, end, energy, density))

    if not prepared:
        raise ValueError("sections no contiene ninguna sección con duración positiva")
    prepared.sort(key=lambda section: section.start_sec)
    return tuple(prepared)


def _impact_times(value: object, *, duration: float) -> tuple[float, ...]:
    """Valida y ordena los instantes de impacto dentro de la pieza."""
    if value is None:
        return ()
    try:
        items = list(value)  # type: ignore[call-overload]
    except TypeError as exc:
        raise ValueError("impact_times debe ser una lista de segundos") from exc
    times: list[float] = []
    for item in items:
        try:
            moment = float(item)
        except (TypeError, ValueError) as exc:
            raise ValueError("impact_times debe contener números") from exc
        if math.isfinite(moment) and 0.0 <= moment <= duration:
            times.append(moment)
    return tuple(sorted(times))


def _settings_from_mapping(config: Mapping[str, Any], sample_rate: int) -> _Settings:
    """Valida la configuración y construye los ajustes internos.

    Args:
        config: Dirección musical recibida.
        sample_rate: Frecuencia de muestreo en hercios.

    Returns:
        Los ajustes ya normalizados.

    Raises:
        ValueError: Si alguna clave no es válida.
        TypeError: Si ``config`` no es un mapeo.
    """
    if not isinstance(config, Mapping):
        raise TypeError("config debe ser un Mapping")
    if sample_rate <= 0:
        raise ValueError("sample_rate debe ser positivo")

    duration = _number(
        _raw(config, "duration"),
        name="duration",
        minimum=MIN_DURATION_SEC,
        maximum=MAX_DURATION_SEC,
    )
    bpm = _integer(_raw(config, "bpm"), name="bpm", minimum=MIN_BPM, maximum=MAX_BPM)
    key_pc, key_name = _key_pitch_class(_raw(config, "key_root"))
    scale_name = _choice(_raw(config, "scale"), tuple(_SCALE_INTERVALS), name="scale")
    progression = _progression(_raw(config, "progression"))

    melody_density = _unit_value(config, "melody_density")
    tension = _unit_value(config, "tension")
    brightness = _unit_value(config, "brightness")
    energy = _unit_value(config, "energy")

    seed = int(_number(_raw(config, "seed"), name="seed", minimum=-2**63, maximum=2**63)) % (2**32)

    return _Settings(
        duration=duration,
        bpm=bpm,
        key_pc=key_pc,
        key_name=key_name,
        scale_name=scale_name,
        scale_intervals=_SCALE_INTERVALS[scale_name],
        progression=progression,
        chords=_choice(_raw(config, "chords"), tuple(_CHORD_OFFSETS), name="chords"),
        genre=_choice(_raw(config, "genre"), _GENRES, name="genre"),
        percussion=_choice(_raw(config, "percussion"), _PERCUSSIONS, name="percussion"),
        bass_style=_choice(_raw(config, "bass_style"), _BASS_STYLES, name="bass_style"),
        lead=_choice(_raw(config, "lead"), _LEADS, name="lead"),
        pad=_choice(_raw(config, "pad"), _PADS, name="pad"),
        melody_density=melody_density,
        harmonic_rhythm_bars=_integer(
            _raw(config, "harmonic_rhythm_bars"),
            name="harmonic_rhythm_bars",
            minimum=1,
            maximum=4,
        ),
        sections=_sections(
            _raw(config, "sections"),
            duration=duration,
            default_energy=energy,
            default_density=melody_density,
        ),
        impact_times=_impact_times(_raw(config, "impact_times"), duration=duration),
        ending=_choice(_raw(config, "ending"), _ENDINGS, name="ending"),
        seed=seed,
        tension=tension,
        brightness=brightness,
        energy=energy,
        sample_rate=int(sample_rate),
    )


def _sample_index(seconds: float, sample_rate: int) -> int:
    """Convierte segundos a índice de muestra redondeado."""
    return int(round(seconds * sample_rate))


def _midi_to_freq(midi: float) -> float:
    """Frecuencia en hercios de una nota MIDI."""
    return 440.0 * 2.0 ** ((midi - 69.0) / 12.0)


def _note_time(seconds: float, sample_rate: int) -> np.ndarray:
    """Eje temporal (en segundos) de una nota."""
    count = max(1, int(round(seconds * sample_rate)))
    return np.arange(count, dtype=np.float64) / sample_rate


def _edge_fade(signal: np.ndarray, sample_rate: int, attack: float, release: float) -> np.ndarray:
    """Aplica rampas cortas de ataque y liberación para evitar clics.

    Args:
        signal: Señal ya sintetizada.
        sample_rate: Frecuencia de muestreo.
        attack: Duración de la rampa de ataque en segundos.
        release: Duración de la rampa de liberación en segundos.

    Returns:
        La misma señal, modificada in situ, en ``float32``.
    """
    count = signal.size
    attack_samples = min(count, max(1, int(round(attack * sample_rate))))
    attack_ramp = np.linspace(0.0, 1.0, attack_samples, endpoint=False, dtype=np.float32)
    signal[:attack_samples] *= attack_ramp
    release_samples = min(count, max(1, int(round(release * sample_rate))))
    signal[-release_samples:] *= np.linspace(1.0, 0.0, release_samples, dtype=np.float32)
    return signal.astype(np.float32, copy=False)


def _envelope(
    count: int,
    sample_rate: int,
    *,
    attack: float,
    release: float,
    decay: float = 0.0,
    sustain: float = 1.0,
) -> np.ndarray:
    """Envolvente con ataque lineal, decaimiento exponencial y liberación."""
    t = np.arange(count, dtype=np.float64) / sample_rate
    if decay > 0.0:
        envelope = sustain + (1.0 - sustain) * np.exp(-t / decay)
    else:
        envelope = np.ones(count, dtype=np.float64)
    attack_samples = min(count, max(1, int(round(attack * sample_rate))))
    envelope[:attack_samples] *= np.linspace(0.0, 1.0, attack_samples, endpoint=False)
    release_samples = min(count, max(1, int(round(release * sample_rate))))
    envelope[-release_samples:] *= np.linspace(1.0, 0.0, release_samples)
    return envelope.astype(np.float32)


def _normalize_peak(signal: np.ndarray) -> np.ndarray:
    """Normaliza una señal corta para que su pico sea la unidad."""
    peak = float(np.max(np.abs(signal))) if signal.size else 0.0
    if peak > 1e-9:
        signal = signal / peak
    return signal.astype(np.float32, copy=False)


def _moving_average(signal: np.ndarray, width: int) -> np.ndarray:
    """Media móvil simple (paso bajo barato) sobre una señal corta."""
    kernel = np.ones(width, dtype=np.float64) / float(width)
    return np.convolve(signal, kernel, mode="same")


def _add(
    mix: np.ndarray,
    signal: np.ndarray,
    start: int,
    gain: float,
    pan: float = 0.0,
) -> None:
    """Suma una señal mono a la mezcla estéreo con paneo de potencia constante.

    Args:
        mix: Mezcla ``(n, 2)`` que se modifica in situ.
        signal: Señal mono en ``float32``.
        start: Muestra de inicio.
        gain: Amplitud global del evento.
        pan: Posición estéreo en ``[-1, 1]`` (0 = centro).
    """
    if gain <= 0.0 or signal.size == 0:
        return
    total = mix.shape[0]
    if start < 0:
        signal = signal[-start:]
        start = 0
    if start >= total or signal.size == 0:
        return
    count = min(signal.size, total - start)
    angle = (float(pan) + 1.0) * math.pi / 4.0
    left_gain = gain * math.cos(angle)
    right_gain = gain * math.sin(angle)
    mix[start : start + count, 0] += signal[:count] * left_gain
    mix[start : start + count, 1] += signal[:count] * right_gain


def _curve_at(curve: np.ndarray, sample_rate: int, seconds: float) -> float:
    """Consulta una curva por muestra en un instante dado."""
    index = int(round(seconds * sample_rate))
    if index < 0:
        index = 0
    elif index >= curve.size:
        index = curve.size - 1
    return float(curve[index])


def _section_curves(settings: _Settings) -> tuple[np.ndarray, np.ndarray]:
    """Curvas de energía y densidad, interpoladas entre secciones.

    Args:
        settings: Ajustes validados.

    Returns:
        Dos arrays ``float32`` de ``n`` muestras (energía y densidad).
    """
    sample_rate = settings.sample_rate
    n = max(1, int(round(settings.duration * sample_rate)))
    times = np.arange(n, dtype=np.float64) / sample_rate

    xs: list[float] = []
    energies: list[float] = []
    densities: list[float] = []
    for section in settings.sections:
        middle = min(max(0.5 * (section.start_sec + section.end_sec), 0.0), settings.duration)
        if xs and middle <= xs[-1]:
            middle = xs[-1] + 1e-4
        xs.append(middle)
        energies.append(section.energy)
        densities.append(section.density)

    energy = np.interp(times, np.asarray(xs), np.asarray(energies))
    density = np.interp(times, np.asarray(xs), np.asarray(densities))
    return energy.astype(np.float32), density.astype(np.float32)


def _chord_intervals(
    scale: tuple[int, ...],
    degree: int,
    voicing: str,
) -> tuple[int, ...]:
    """Semitonos de un acorde construido sobre un grado de la escala.

    Args:
        scale: Semitonos de la escala.
        degree: Grado base (0 = tónica).
        voicing: ``triads``, ``sevenths`` o ``power``.

    Returns:
        Intervalos en semitonos desde la fundamental del acorde.
    """
    root = scale[degree]
    intervals: list[int] = []
    for offset in _CHORD_OFFSETS[voicing]:
        index = degree + offset
        intervals.append(scale[index % 7] + 12 * (index // 7) - root)
    if voicing == "power":
        intervals.append(12)
    return tuple(intervals)


def _build_chords(settings: _Settings) -> tuple[_Chord, ...]:
    """Programa los acordes según el ritmo armónico y la progresión."""
    bar_seconds = BEATS_PER_BAR * 60.0 / settings.bpm
    total_bars = max(1, int(math.ceil(settings.duration / bar_seconds - 1e-9)))
    step = settings.harmonic_rhythm_bars
    chords: list[_Chord] = []
    for bar_index in range(0, total_bars, step):
        start = bar_index * bar_seconds
        end = min(settings.duration, start + step * bar_seconds)
        if end - start <= 1e-6:
            continue
        degree = settings.progression[(bar_index // step) % len(settings.progression)]
        if settings.ending == "resolve" and end >= settings.duration - 1e-6:
            degree = 0
        chords.append(
            _Chord(
                start_sec=start,
                end_sec=end,
                degree=degree,
                intervals=_chord_intervals(settings.scale_intervals, degree, settings.chords),
            )
        )
    if not chords:
        chords.append(
            _Chord(
                start_sec=0.0,
                end_sec=settings.duration,
                degree=0,
                intervals=_chord_intervals(settings.scale_intervals, 0, settings.chords),
            )
        )
    return tuple(chords)


def _chord_at(chords: tuple[_Chord, ...], seconds: float) -> _Chord:
    """Devuelve el acorde vigente en un instante."""
    for chord in chords:
        if seconds < chord.end_sec:
            return chord
    return chords[-1]


def _chord_pitch_classes(settings: _Settings, chord: _Chord) -> set[int]:
    """Clases de altura de un acorde, para guiar la melodía."""
    root_pc = (settings.key_pc + settings.scale_intervals[chord.degree]) % 12
    return {(root_pc + interval) % 12 for interval in chord.intervals}


def _degree_pitch_class(settings: _Settings, degree: int) -> int:
    """Clase de altura de un grado absoluto de la escala."""
    return (settings.key_pc + settings.scale_intervals[degree % 7]) % 12


def _degree_midi(settings: _Settings, degree: int) -> int:
    """Nota MIDI de un grado absoluto (0 = tónica de la octava central)."""
    octave, step = divmod(degree, 7)
    return 60 + settings.key_pc + settings.scale_intervals[step] + 12 * octave


def _snap_to_chord(settings: _Settings, degree: int, chord_pcs: set[int]) -> int:
    """Acerca la caminata melódica a una nota del acorde vigente."""
    for delta in (0, 1, -1, 2, -2):
        candidate = min(max(degree + delta, 0), 15)
        if _degree_pitch_class(settings, candidate) in chord_pcs:
            return candidate
    return degree


def _chord_voicing(
    root_midi: int,
    intervals: tuple[int, ...],
    *,
    low: int,
    high: int,
) -> tuple[int, ...]:
    """Coloca un acorde en un registro cómodo."""
    notes = sorted({root_midi + interval for interval in intervals})
    while min(notes) < low:
        notes = [note + 12 for note in notes]
    while max(notes) > high:
        notes = [note - 12 for note in notes]
    return tuple(notes)


def _bass_root_midi(settings: _Settings, chord: _Chord) -> int:
    """Nota MIDI de la fundamental del acorde en registro de bajo."""
    root_pc = (settings.key_pc + settings.scale_intervals[chord.degree]) % 12
    midi = 36 + root_pc
    while midi < 33:
        midi += 12
    while midi > 47:
        midi -= 12
    return midi


# ---------------------------------------------------------------------------
# Sintetizadores de melodía
# ---------------------------------------------------------------------------


def _lead_bell(
    frequency: float,
    t: np.ndarray,
    sample_rate: int,
    brightness: float,
) -> np.ndarray:
    """Campana con parciales inarmónicos y caída exponencial."""
    partials = (
        (1.0, 1.0),
        (2.0, 0.42),
        (2.76, 0.22),
        (4.07, 0.10),
        (5.43, 0.05),
        (8.10, 0.02),
    )
    signal = np.zeros_like(t)
    for ratio, amplitude in partials:
        decay = 1.6 + ratio * (1.0 + 1.1 * (1.0 - brightness))
        signal += amplitude * np.sin(TWO_PI * frequency * ratio * t + ratio) * np.exp(-t * decay)
    signal /= sum(amplitude for _, amplitude in partials)
    return _edge_fade(signal.astype(np.float32), sample_rate, 0.004, 0.06)


def _lead_flute(
    frequency: float,
    t: np.ndarray,
    sample_rate: int,
    rng: np.random.Generator,
    brightness: float,
) -> np.ndarray:
    """Flauta: seno con vibrato, aire filtrado y ataque lento."""
    phase = TWO_PI * frequency * t + 0.75 * np.sin(TWO_PI * 5.1 * t)
    signal = np.sin(phase) + 0.12 * np.sin(2.0 * phase) + 0.05 * np.sin(3.0 * phase)
    breath = _moving_average(rng.normal(0.0, 1.0, t.size), 23)
    signal += breath * (0.10 + 0.10 * brightness)
    envelope = 0.75 + 0.25 * np.exp(-t * 2.2)
    return _edge_fade((signal * envelope).astype(np.float32), sample_rate, 0.045, 0.09)


def _lead_synth(
    frequency: float,
    t: np.ndarray,
    sample_rate: int,
    brightness: float,
) -> np.ndarray:
    """Synth de sierra aditiva con caída hacia un sustain medio."""
    harmonics = max(4, int(round(4 + 7 * brightness)))
    signal = np.zeros_like(t)
    for index in range(1, harmonics + 1):
        signal += np.sin(TWO_PI * frequency * index * t) / (index**1.25)
    signal /= np.sum([1.0 / (index**1.25) for index in range(1, harmonics + 1)])
    detuned = 0.35 * np.sin(TWO_PI * frequency * 1.0035 * t + 0.5)
    envelope = 0.55 + 0.45 * np.exp(-t * 3.0)
    return _edge_fade(((signal + detuned) * envelope).astype(np.float32), sample_rate, 0.008, 0.06)


def _lead_piano(
    frequency: float,
    t: np.ndarray,
    sample_rate: int,
    rng: np.random.Generator,
    brightness: float,
) -> np.ndarray:
    """Piano: parciales casi armónicos que caen a distinta velocidad."""
    partials = ((1.0, 1.0), (2.0, 0.45), (3.0, 0.22), (4.0, 0.11), (5.0, 0.06))
    signal = np.zeros_like(t)
    for ratio, amplitude in partials:
        signal += amplitude * np.sin(TWO_PI * frequency * ratio * t) * np.exp(
            -t * (2.0 + 2.4 * ratio * (1.2 - brightness))
        )
    signal /= sum(amplitude for _, amplitude in partials)
    hammer = np.diff(rng.normal(0.0, 1.0, t.size), prepend=0.0) * np.exp(-t * 160.0) * 0.12
    return _edge_fade((signal + hammer).astype(np.float32), sample_rate, 0.002, 0.06)


def _lead_signal(
    instrument: str,
    frequency: float,
    t: np.ndarray,
    sample_rate: int,
    rng: np.random.Generator,
    brightness: float,
    tension: float,
) -> np.ndarray:
    """Genera la señal de un instrumento de melodía."""
    if instrument == "flute":
        return _lead_flute(frequency, t, sample_rate, rng, brightness)
    if instrument == "synth":
        return _lead_synth(frequency, t, sample_rate, brightness)
    if instrument == "piano":
        return _lead_piano(frequency, t, sample_rate, rng, brightness)
    return _lead_bell(frequency, t, sample_rate, brightness)


# ---------------------------------------------------------------------------
# Sintetizadores de bajo y percusión
# ---------------------------------------------------------------------------


def _bass_sub(frequency: float, t: np.ndarray, sample_rate: int) -> np.ndarray:
    """Bajo profundo: seno con segundo armónico y saturación suave."""
    signal = np.sin(TWO_PI * frequency * t) + 0.15 * np.sin(TWO_PI * 2.0 * frequency * t)
    envelope = 0.82 + 0.18 * np.exp(-t * 1.8)
    return _edge_fade(np.tanh(signal * 1.1).astype(np.float32) * envelope, sample_rate, 0.018, 0.08)


def _bass_pluck(frequency: float, t: np.ndarray, sample_rate: int, brightness: float) -> np.ndarray:
    """Bajo pulsado: parciales con caída rápida."""
    partials = ((1.0, 1.0), (2.0, 0.55), (3.0, 0.30), (4.0, 0.16), (5.0, 0.09))
    signal = np.zeros_like(t)
    for ratio, amplitude in partials:
        decay = 5.0 + ratio * (2.5 + 2.0 * (1.0 - brightness))
        signal += amplitude * np.sin(TWO_PI * frequency * ratio * t) * np.exp(-t * decay)
    signal /= sum(amplitude for _, amplitude in partials)
    return _edge_fade(signal.astype(np.float32), sample_rate, 0.004, 0.05)


def _bass_saw(
    frequency: float,
    t: np.ndarray,
    sample_rate: int,
    brightness: float,
) -> np.ndarray:
    """Bajo de sierra aditiva, más brillante cuanto mayor es ``brightness``."""
    harmonics = max(3, int(round(4 + 6 * brightness)))
    signal = np.zeros_like(t)
    for index in range(1, harmonics + 1):
        signal += np.sin(TWO_PI * frequency * index * t) / index
    signal /= np.sum([1.0 / index for index in range(1, harmonics + 1)])
    envelope = 0.55 + 0.45 * np.exp(-t * 6.0)
    return _edge_fade(np.tanh(signal * 1.3).astype(np.float32) * envelope, sample_rate, 0.006, 0.05)


def _kick(rng: np.random.Generator, sample_rate: int) -> np.ndarray:
    """Bombo con barrido de frecuencia descendente y clic de ataque."""
    t = _note_time(0.42, sample_rate)
    frequency = 44.0 + 120.0 * np.exp(-t * 32.0)
    phase = TWO_PI * np.cumsum(frequency) / sample_rate
    body = np.sin(phase) * np.exp(-t * 7.0)
    click = np.diff(rng.normal(0.0, 1.0, t.size), prepend=0.0) * np.exp(-t * 130.0) * 0.22
    signal = np.tanh((body + click) * 1.15)
    return _edge_fade(_normalize_peak(signal), sample_rate, 0.0008, 0.012)


def _snare(rng: np.random.Generator, sample_rate: int) -> np.ndarray:
    """Caja: ruido agudo más un cuerpo tonal corto."""
    t = _note_time(0.25, sample_rate)
    noise = rng.normal(0.0, 1.0, t.size)
    bright_noise = np.diff(noise, prepend=0.0)
    tone = 0.5 * np.sin(TWO_PI * 185.0 * t) + 0.2 * np.sin(TWO_PI * 330.0 * t)
    signal = (0.75 * bright_noise + 0.55 * tone) * np.exp(-t * 16.0)
    return _edge_fade(_normalize_peak(signal), sample_rate, 0.0008, 0.02)


def _hat(rng: np.random.Generator, sample_rate: int) -> np.ndarray:
    """Charles: ruido muy agudo y muy corto."""
    t = _note_time(0.09, sample_rate)
    noise = rng.normal(0.0, 1.0, t.size)
    bright_noise = np.diff(np.diff(noise, prepend=0.0), prepend=0.0)
    signal = bright_noise * np.exp(-t * 70.0)
    return _edge_fade(_normalize_peak(signal), sample_rate, 0.0005, 0.01)


def _impact(rng: np.random.Generator, sample_rate: int) -> np.ndarray:
    """Impacto grave: subida de frecuencia descendente más retumbo filtrado."""
    t = _note_time(1.1, sample_rate)
    frequency = 38.0 + 80.0 * np.exp(-t * 3.5)
    phase = TWO_PI * np.cumsum(frequency) / sample_rate
    boom = np.sin(phase) * np.exp(-t * 3.2)
    rumble = _moving_average(rng.normal(0.0, 1.0, t.size), 48) * np.exp(-t * 4.5) * 2.4
    signal = np.tanh((0.9 * boom + 0.55 * rumble) * 1.2)
    return _edge_fade(_normalize_peak(signal), sample_rate, 0.001, 0.03)


def _drum_pattern(percussion: str) -> tuple[_DrumHit, ...]:
    """Devuelve el patrón base de cada estilo de percusión.

    Args:
        percussion: Estilo validado.

    Returns:
        Golpes relativos al inicio del compás.
    """
    if percussion == "four_on_floor":
        hits = [_DrumHit(float(beat), "kick", 1.0) for beat in range(4)]
        hits += [_DrumHit(1.0, "snare", 0.80), _DrumHit(3.0, "snare", 0.85)]
        hits += [_DrumHit(beat + 0.5, "hat", 0.70) for beat in range(4)]
        hits += [_DrumHit(3.75, "hat", 0.45)]
        return tuple(hits)
    if percussion == "electronic":
        hits = [
            _DrumHit(0.0, "kick", 1.0),
            _DrumHit(2.0, "kick", 0.90),
            _DrumHit(2.75, "kick", 0.55),
            _DrumHit(1.0, "snare", 0.80),
            _DrumHit(3.0, "snare", 0.85),
        ]
        hits += [_DrumHit(beat + 0.5, "hat", 0.65) for beat in range(4)]
        hits += [_DrumHit(0.0, "hat", 0.40), _DrumHit(2.0, "hat", 0.40)]
        return tuple(hits)
    if percussion == "sparse":
        return (
            _DrumHit(0.0, "kick", 0.90),
            _DrumHit(2.0, "snare", 0.60),
            _DrumHit(1.5, "hat", 0.35),
            _DrumHit(3.5, "hat", 0.30),
        )
    if percussion == "none":
        return ()
    return (
        _DrumHit(0.0, "kick", 1.0),
        _DrumHit(2.0, "kick", 0.85),
        _DrumHit(2.5, "kick", 0.50),
        _DrumHit(3.5, "snare", 0.75),
        _DrumHit(3.75, "hat", 0.50),
    )


# ---------------------------------------------------------------------------
# Capas
# ---------------------------------------------------------------------------


def _pad_pair(
    frequency: float,
    t: np.ndarray,
    partials: tuple[tuple[float, float], ...],
    detune: float,
    phase: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Genera el par estéreo desafinado de una nota de pad."""
    left = np.zeros_like(t)
    right = np.zeros_like(t)
    for ratio, amplitude in partials:
        left += amplitude * np.sin(TWO_PI * frequency * ratio * (1.0 + detune) * t + phase * ratio)
        right += amplitude * np.sin(
            TWO_PI * frequency * ratio * (1.0 - detune) * t + phase * ratio * 1.7 + 0.6
        )
    normalizer = sum(amplitude for _, amplitude in partials)
    return left / normalizer, right / normalizer


def _render_pad(
    mix: np.ndarray,
    settings: _Settings,
    chords: tuple[_Chord, ...],
    energy: np.ndarray,
    rng: np.random.Generator,
) -> None:
    """Añade el colchón armónico: un acorde sostenido por cada tramo."""
    if settings.pad == "none":
        return
    sample_rate = settings.sample_rate
    profile = _PAD_PROFILES[settings.pad]
    base_gain = _PAD_GAIN[settings.pad] * _GENRE_PROFILES[settings.genre].pad_gain
    global_factor = 0.75 + 0.25 * settings.energy
    total = mix.shape[0]

    for chord in chords:
        start = _sample_index(chord.start_sec, sample_rate)
        if start >= total:
            continue
        chord_seconds = chord.end_sec - chord.start_sec
        span = chord_seconds + 0.25
        count = max(2, min(total - start, int(round(span * sample_rate))))
        t = np.arange(count, dtype=np.float64) / sample_rate
        level = _curve_at(energy, sample_rate, 0.5 * (chord.start_sec + chord.end_sec))
        gain = base_gain * global_factor * (0.32 + 0.68 * level)
        root_pc = (settings.key_pc + settings.scale_intervals[chord.degree]) % 12
        chord_notes = _chord_voicing(72 + root_pc, chord.intervals, low=67, high=96)
        voices = [(60 + root_pc, 0.5)] + [(midi, 1.0) for midi in chord_notes]
        total_weight = sum(weight for _, weight in voices)
        attack = min(0.6, max(0.12, 0.35 * chord_seconds))
        envelope = _envelope(count, sample_rate, attack=attack, release=0.35)
        for index, (midi, weight) in enumerate(voices):
            frequency = _midi_to_freq(midi)
            phase = float(rng.uniform(0.0, TWO_PI))
            detune = profile.detune * (0.6 + 0.8 * settings.brightness)
            tremolo = 1.0 + 0.035 * np.sin(TWO_PI * (0.13 + 0.05 * index) * t + phase)
            left, right = _pad_pair(frequency, t, profile.partials, detune, phase)
            voice_gain = gain * weight / total_weight
            mono_left = (left * envelope * tremolo).astype(np.float32)
            mono_right = (right * envelope * tremolo).astype(np.float32)
            _add(mix, mono_left, start, voice_gain, pan=-0.5)
            _add(mix, mono_right, start, voice_gain, pan=0.5)


def _render_bass(
    mix: np.ndarray,
    settings: _Settings,
    chords: tuple[_Chord, ...],
    energy: np.ndarray,
    rng: np.random.Generator,
) -> None:
    """Añade el bajo, siempre sobre la fundamental del acorde vigente."""
    if settings.bass_style == "none":
        return
    sample_rate = settings.sample_rate
    profile = _BASS_PROFILES[settings.bass_style]
    genre_factor = _GENRE_PROFILES[settings.genre].bass_gain
    beat = 60.0 / settings.bpm
    bar = BEATS_PER_BAR * beat
    total_bars = max(1, int(math.ceil(settings.duration / bar - 1e-9)))

    for bar_index in range(total_bars):
        bar_start = bar_index * bar
        for offset in profile.offsets:
            at = bar_start + offset * beat
            if at >= settings.duration - 1e-9:
                continue
            chord = _chord_at(chords, at)
            level = _curve_at(energy, sample_rate, at)
            gate = _gate(level, 0.05, 0.55)
            if gate <= 0.0:
                continue
            length = min(profile.length_beats * beat, settings.duration - at + 0.2)
            midi = _bass_root_midi(settings, chord)
            if profile.octave_jump and rng.random() < 0.12 + 0.25 * settings.tension:
                midi += 12
            t = _note_time(length, sample_rate)
            frequency = _midi_to_freq(midi)
            if settings.bass_style == "sub":
                signal = _bass_sub(frequency, t, sample_rate)
            elif settings.bass_style == "pluck":
                signal = _bass_pluck(frequency, t, sample_rate, settings.brightness)
            else:
                signal = _bass_saw(frequency, t, sample_rate, settings.brightness)
            gain = profile.gain * genre_factor * (0.35 + 0.65 * level) * gate
            _add(mix, signal, _sample_index(at, sample_rate), gain, pan=0.0)


def _render_melody(
    mix: np.ndarray,
    settings: _Settings,
    chords: tuple[_Chord, ...],
    energy: np.ndarray,
    density: np.ndarray,
    rng: np.random.Generator,
) -> None:
    """Genera y sintetiza la melodía con una caminata sobre la escala."""
    if settings.lead == "none":
        return
    sample_rate = settings.sample_rate
    beat = 60.0 / settings.bpm
    use_sixteenths = float(np.max(density)) > 0.55 or settings.genre in ("electronic", "trap")
    grid = (0.25 if use_sixteenths else 0.5) * beat
    if grid <= 0.0:
        return
    lead_gain = _LEAD_GAIN[settings.lead] * _GENRE_PROFILES[settings.genre].lead_gain
    total_slots = int(math.ceil(settings.duration / grid))
    degree = 7 + settings.progression[0]
    previous_degree: int | None = None
    instrument = settings.lead

    for slot in range(total_slots):
        at = slot * grid
        if at >= settings.duration - 1e-6:
            break

        chord = _chord_at(chords, at)
        if chord.degree != previous_degree:
            degree = _snap_to_chord(settings, degree, _chord_pitch_classes(settings, chord))
            previous_degree = chord.degree

        local_energy = _curve_at(energy, sample_rate, at)
        local_density = _curve_at(density, sample_rate, at)

        # Silencio de frase cada dos compases: la melodía respira.
        if slot % 32 == 31:
            continue

        probability = 0.10 + 0.78 * local_density
        if float(rng.random()) >= probability:
            continue

        roll = float(rng.random())
        if roll < 0.50:
            degree += int(rng.choice((-1, 1)))
        elif roll < 0.78:
            degree += int(rng.choice((-2, 2)))
        elif roll < 0.92:
            pass
        else:
            degree += int(rng.choice((-3, 3, 4, -4)))
        if float(rng.random()) < 0.10 + 0.45 * settings.tension:
            degree += int(rng.choice((-4, -3, 3, 4, 5)))
        if degree < 0:
            degree = -degree
        if degree > 15:
            degree = 30 - degree
        degree = int(min(max(degree, 0), 15))

        midi = _degree_midi(settings, degree)
        if settings.tension > 0.55 and float(rng.random()) < 0.06 + 0.10 * settings.tension:
            midi += int(rng.choice((-1, 1)))  # nota de color fuera de la escala

        note_length = min(grid * float(rng.uniform(0.7, 1.9)), 2.0 * beat)
        note_length = min(note_length, settings.duration - at + 0.2)
        t = _note_time(note_length, sample_rate)
        signal = _lead_signal(
            instrument,
            _midi_to_freq(midi),
            t,
            sample_rate,
            rng,
            settings.brightness,
            settings.tension,
        )
        velocity = (0.55 + 0.30 * float(rng.random())) * (0.45 + 0.55 * local_energy)
        gain = lead_gain * velocity * (0.40 + 0.60 * local_density)
        pan = float(rng.uniform(-0.35, 0.35))
        _add(mix, signal, _sample_index(at, sample_rate), gain, pan=pan)


def _render_drums(
    mix: np.ndarray,
    settings: _Settings,
    energy: np.ndarray,
    density: np.ndarray,
    rng: np.random.Generator,
) -> None:
    """Añade la batería sintetizada según el patrón elegido."""
    if settings.percussion == "none":
        return
    sample_rate = settings.sample_rate
    beat = 60.0 / settings.bpm
    bar = BEATS_PER_BAR * beat
    total_bars = max(1, int(math.ceil(settings.duration / bar - 1e-9)))
    pattern = _drum_pattern(settings.percussion)
    genre_factor = _GENRE_PROFILES[settings.genre].drum_gain

    for bar_index in range(total_bars):
        bar_start = bar_index * bar
        hits = list(pattern)
        if settings.percussion == "electronic":
            level_at_bar = _curve_at(energy, sample_rate, min(bar_start, settings.duration))
            if level_at_bar > 0.50:
                hits.extend(_DrumHit(offset + 0.25, "hat", 0.35) for offset in (0.0, 1.0, 2.0, 3.0))
        if settings.percussion == "cinematic":
            level_at_bar = _curve_at(energy, sample_rate, min(bar_start, settings.duration))
            if level_at_bar > 0.65:
                hits.append(_DrumHit(3.0, "snare", 0.45))

        for hit in hits:
            at = bar_start + hit.offset_beats * beat
            if at >= settings.duration - 0.02:
                continue
            level = _curve_at(energy, sample_rate, at)
            local_density = _curve_at(density, sample_rate, at)
            gate = _gate(level, 0.04, 0.50)
            if gate <= 0.0:
                continue
            if hit.instrument == "hat" and local_density < 0.10:
                continue
            velocity = hit.velocity * (0.72 + 0.28 * level) * float(rng.uniform(0.9, 1.1))
            gain = velocity * gate * genre_factor * _DRUM_GAIN[hit.instrument]
            if hit.instrument == "kick":
                signal = _kick(rng, sample_rate)
                pan = 0.0
            elif hit.instrument == "snare":
                signal = _snare(rng, sample_rate)
                pan = float(rng.uniform(-0.12, 0.12))
            else:
                signal = _hat(rng, sample_rate)
                pan = float(rng.uniform(-0.55, 0.55))
            _add(mix, signal, _sample_index(at, sample_rate), gain, pan=pan)


def _render_impacts(
    mix: np.ndarray,
    settings: _Settings,
    energy: np.ndarray,
    rng: np.random.Generator,
) -> None:
    """Coloca los golpes graves pedidos en ``impact_times``."""
    sample_rate = settings.sample_rate
    for at in settings.impact_times:
        if at >= settings.duration:
            continue
        level = _curve_at(energy, sample_rate, at)
        signal = _impact(rng, sample_rate)
        gain = 0.55 + 0.35 * level
        _add(mix, signal, _sample_index(at, sample_rate), gain, pan=0.0)


def _apply_space(mix: np.ndarray, settings: _Settings) -> np.ndarray:
    """Añade un eco estéreo cruzado cuyo peso depende del género."""
    send = _GENRE_PROFILES[settings.genre].space_send
    if send <= 0.0:
        return mix
    delay = _sample_index(0.75 * (60.0 / settings.bpm), settings.sample_rate)
    if delay <= 0:
        return mix
    total = mix.shape[0]
    wet = np.zeros_like(mix)
    for repeat in (1, 2, 3):
        offset = repeat * delay
        if offset >= total:
            break
        gain = send * (0.55 ** (repeat - 1)) * 0.5
        wet[offset:, 0] += mix[: total - offset, 1] * gain
        wet[offset:, 1] += mix[: total - offset, 0] * gain
    return mix + wet


def _add_riser(mix: np.ndarray, settings: _Settings, rng: np.random.Generator) -> None:
    """Añade una subida de tensión al final (final ``riser``)."""
    sample_rate = settings.sample_rate
    duration = min(2.4, max(0.7, settings.duration * 0.18))
    t = _note_time(duration, sample_rate)
    progress = t / max(duration, 1e-6)
    frequency = 170.0 * 2.0 ** (2.3 * progress)
    tone = np.sin(TWO_PI * np.cumsum(frequency) / sample_rate) * (progress**2.0)
    left = np.diff(rng.normal(0.0, 1.0, t.size), prepend=0.0) * (progress**2.6)
    right = np.diff(rng.normal(0.0, 1.0, t.size), prepend=0.0) * (progress**2.6)
    start = mix.shape[0] - t.size
    if start < 0:
        return
    left_signal = _normalize_peak((0.55 * tone + 0.45 * left).astype(np.float32))
    right_signal = _normalize_peak((0.55 * tone + 0.45 * right).astype(np.float32))
    _add(mix, left_signal, start, 0.22, pan=-0.7)
    _add(mix, right_signal, start, 0.22, pan=0.7)


def _apply_ending(mix: np.ndarray, settings: _Settings) -> None:
    """Aplica entradas, finales y fundidos de protección contra clics."""
    total = mix.shape[0]
    sample_rate = settings.sample_rate
    fade_in = min(total, max(1, int(round(0.02 * sample_rate))))
    mix[:fade_in] *= np.linspace(0.0, 1.0, fade_in, dtype=np.float32)[:, None]

    if settings.ending == "resolve":
        seconds = min(3.0, max(0.6, settings.duration * 0.20))
    elif settings.ending == "cut":
        seconds = 0.006
    else:
        seconds = 0.010
    fade_out = min(total, max(2, int(round(seconds * sample_rate))))
    curve = np.linspace(1.0, 0.0, fade_out, dtype=np.float32)
    if settings.ending == "resolve":
        curve = curve**1.4
    mix[-fade_out:] *= curve[:, None]


def _soft_limit(mix: np.ndarray) -> np.ndarray:
    """Limita suavemente los picos y fija un nivel de salida sin clipping."""
    peak = float(np.max(np.abs(mix))) if mix.size else 0.0
    if not math.isfinite(peak):
        mix = np.nan_to_num(mix, nan=0.0, posinf=0.0, neginf=0.0)
        peak = float(np.max(np.abs(mix))) if mix.size else 0.0

    if peak > 0.82:
        magnitude = np.abs(mix)
        over = magnitude > 0.82
        compressed = 0.82 + 0.18 * np.tanh((magnitude[over] - 0.82) / 0.18)
        mix[over] = np.sign(mix[over]) * compressed
        peak = float(np.max(np.abs(mix)))

    if peak > 0.0:
        mix *= min(1.0, 0.95 / peak)

    rms = float(np.sqrt(np.mean(np.square(mix.astype(np.float64)))))
    if 0.0 < rms < 0.045:
        peak = float(np.max(np.abs(mix)))
        gain = min(0.90 / max(peak, 1e-9), 0.050 / rms)
        mix *= gain

    mix = np.nan_to_num(mix, nan=0.0, posinf=0.0, neginf=0.0)
    return np.clip(mix, -1.0, 1.0).astype(np.float32, copy=False)


def render_music(config: Mapping[str, Any], sample_rate: int = DEFAULT_SAMPLE_RATE) -> np.ndarray:
    """Compone y renderiza una pieza estéreo a partir de una dirección musical.

    Args:
        config: Mapeo con la dirección musical. Todas las claves son opcionales;
            véase :data:`DEFAULT_CONFIG` y la documentación del módulo.
        sample_rate: Frecuencia de muestreo en hercios.

    Returns:
        Array ``(n, 2)`` en ``float32`` y ``[-1, 1]``, con
        ``n == round(config["duration"] * sample_rate)``.

    Raises:
        ValueError: Si la configuración no es válida (duración o BPM fuera de
            rango, escala desconocida, progresión vacía, secciones mal formadas).
        TypeError: Si ``config`` no es un mapeo.
    """
    settings = _settings_from_mapping(config, sample_rate)
    total = int(round(settings.duration * settings.sample_rate))
    mix = np.zeros((total, 2), dtype=np.float32)

    rng = np.random.default_rng(settings.seed)
    energy_curve, density_curve = _section_curves(settings)
    chords = _build_chords(settings)

    _render_pad(mix, settings, chords, energy_curve, rng)
    _render_bass(mix, settings, chords, energy_curve, rng)
    _render_melody(mix, settings, chords, energy_curve, density_curve, rng)
    _render_drums(mix, settings, energy_curve, density_curve, rng)
    _render_impacts(mix, settings, energy_curve, rng)

    mix = _apply_space(mix, settings)
    if settings.ending == "riser":
        _add_riser(mix, settings, rng)

    _apply_ending(mix, settings)
    return _soft_limit(mix)
