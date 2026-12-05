"""Generación de la narración por escena con ``edge-tts``.

Una llamada a ``generate_audio`` produce un ``.mp3`` por escena, **actualiza**
``Scene.duration_sec`` con la duración real medida por ``ffprobe`` más un pequeño
padding y guarda junto al audio los tiempos de cada palabra
(``scene_XX.words.json``), que alimentan los subtítulos animados.

Los tiempos se piden en la misma llamada que el audio (``Communicate.stream``
devuelve eventos ``WordBoundary``), así que no hay una segunda pasada ni un
servicio extra.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import Final

try:  # Ejecución como módulo: python -m src.main
    from src.models import Scene
    from src.utils import ensure_dir, get_audio_duration
except ModuleNotFoundError:  # Ejecución directa: python src/main.py
    from models import Scene  # type: ignore[no-redef]
    from utils import ensure_dir, get_audio_duration  # type: ignore[no-redef]

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

#: Voz por defecto: masculina, grave y con tono narrativo (es-CO, la más grave
#: de las voces masculinas en español medidas con scripts/probe_voice.py).
DEFAULT_VOICE: Final[str] = "es-CO-GonzaloNeural"
#: Voz de respaldo si la primera falla de forma persistente.
FALLBACK_VOICE: Final[str] = "es-US-AlonsoNeural"
#: Silencio añadido al final de cada escena para que no se corte la narración.
PADDING_SEC: Final[float] = 0.2
#: Velocidad de habla (formato de edge-tts: "+10%", "-5%", "+0%").
DEFAULT_RATE: Final[str] = "-5%"
#: Tono: los valores negativos hacen la voz más grave (formato "+0Hz", "-10Hz").
DEFAULT_PITCH: Final[str] = "-10Hz"
MAX_ATTEMPTS: Final[int] = 3
RETRY_SLEEP_SEC: Final[float] = 2.0
#: edge-tts expresa los tiempos en unidades de 100 nanosegundos.
TICKS_PER_SECOND: Final[int] = 10_000_000


class TTSGenerationError(RuntimeError):
    """edge-tts no pudo generar el audio de una escena."""


def _voice() -> str:
    """Devuelve la voz configurada en ``TTS_VOICE`` o la de por defecto."""
    return (
        os.environ.get("TTS_VOICE", DEFAULT_VOICE).strip()
        or DEFAULT_VOICE
    )


def _rate() -> str:
    """Devuelve la velocidad configurada en ``TTS_RATE`` o ``-5%``."""
    return os.environ.get("TTS_RATE", DEFAULT_RATE).strip() or DEFAULT_RATE


def _pitch() -> str:
    """Devuelve el tono configurado en ``TTS_PITCH`` o ``-10Hz``."""
    return os.environ.get("TTS_PITCH", DEFAULT_PITCH).strip() or DEFAULT_PITCH


async def _synthesize(
    text: str,
    voice: str,
    rate: str,
    output_path: Path,
    words_path: Path,
) -> None:
    """Sintetiza un texto a MP3 y guarda los tiempos de cada palabra.

    Args:
        text: Texto a narrar.
        voice: Nombre corto de la voz (p. ej. ``es-CO-GonzaloNeural``).
        rate: Ajuste de velocidad aceptado por edge-tts (``+10%``, ``-5%``).
        output_path: Ruta del ``.mp3`` a escribir.
        words_path: Ruta del JSON con los tiempos por palabra.

    Raises:
        ImportError: Si ``edge-tts`` no está instalado.
    """
    import edge_tts  # import perezoso: el módulo debe poder importarse sin la lib

    communicate = edge_tts.Communicate(
        text,
        voice,
        rate=rate,
        pitch=_pitch(),
        # Sin esto edge-tts devuelve límites de frase (SentenceBoundary) y no
        # hay tiempos por palabra para los subtítulos animados.
        boundary="WordBoundary",
    )
    words: list[dict[str, object]] = []

    with output_path.open("wb") as audio_file:
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                audio_file.write(chunk["data"])
            elif chunk.get("type") == "WordBoundary":
                start = int(chunk.get("offset", 0)) / TICKS_PER_SECOND
                duration = int(chunk.get("duration", 0)) / TICKS_PER_SECOND
                words.append(
                    {
                        "text": str(chunk.get("text", "")).strip(),
                        "start": round(start, 3),
                        "end": round(start + duration, 3),
                    }
                )

    words_path.write_text(
        json.dumps(
            [word for word in words if word["text"]],
            ensure_ascii=False,
            indent=1,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    LOGGER.debug(
        "%s: %d palabras con tiempo (última hasta %.2f s)",
        output_path.name,
        len(words),
        max((float(word["end"]) for word in words), default=0.0),
    )


def _synthesize_with_retry(
    text: str, output_path: Path, words_path: Path, scene_id: int
) -> None:
    """Sintetiza con reintentos y cambio de voz de respaldo.

    Args:
        text: Texto a narrar.
        output_path: Ruta del ``.mp3`` de salida.
        words_path: Ruta del JSON de tiempos.
        scene_id: Identificador de escena, solo para los logs.

    Raises:
        TTSGenerationError: Si se agotan los intentos con las dos voces.
    """
    voices = [_voice()]
    if voices[0] != FALLBACK_VOICE:
        voices.append(FALLBACK_VOICE)

    last_error: Exception | None = None
    for voice in voices:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                asyncio.run(_synthesize(text, voice, _rate(), output_path, words_path))
                if output_path.is_file() and output_path.stat().st_size > 0:
                    LOGGER.debug(
                        "Escena %02d sintetizada con %s (%d bytes)",
                        scene_id,
                        voice,
                        output_path.stat().st_size,
                    )
                    return
                raise TTSGenerationError("edge-tts generó un archivo vacío")
            except Exception as exc:  # red, cuota, servicio caído
                last_error = exc
                LOGGER.warning(
                    "Escena %02d: intento %d/%d con %s falló: %s",
                    scene_id,
                    attempt,
                    MAX_ATTEMPTS,
                    voice,
                    exc,
                )
                time.sleep(RETRY_SLEEP_SEC * attempt)

    raise TTSGenerationError(
        f"No se pudo sintetizar la escena {scene_id}: {last_error}"
    )


def generate_audio(scenes: list[Scene], output_dir: Path) -> list[Path]:
    """Genera un ``.mp3`` por escena y fija su duración real.

    Args:
        scenes: Escenas del guion. Se mutan: ``duration_sec`` pasa a ser la
            duración medida más ``PADDING_SEC``.
        output_dir: Carpeta donde se escriben los audios (se crea si falta).

    Returns:
        Rutas de los ``.mp3``, en el mismo orden que ``scenes``.

    Raises:
        TTSGenerationError: Si alguna escena no se puede sintetizar.
        RuntimeError: Si ``ffprobe`` no está disponible para medir el audio.
    """
    target_dir = ensure_dir(output_dir)
    audio_paths: list[Path] = []

    for scene in scenes:
        output_path = target_dir / f"scene_{scene.id:02d}.mp3"
        words_path = target_dir / f"scene_{scene.id:02d}.words.json"
        _synthesize_with_retry(scene.narration, output_path, words_path, scene.id)

        measured = get_audio_duration(output_path)
        scene.duration_sec = round(measured + PADDING_SEC, 3)
        LOGGER.info(
            "Escena %02d: audio de %.3f s -> duration_sec=%.3f s (%s)",
            scene.id,
            measured,
            scene.duration_sec,
            output_path.name,
        )
        audio_paths.append(output_path)

    total = sum(scene.duration_sec for scene in scenes)
    LOGGER.info("Audio generado: %d escenas, %.2f s de narración", len(scenes), total)
    return audio_paths
