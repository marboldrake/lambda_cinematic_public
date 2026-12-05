"""Proveedor de guiones: Gemini en producción, JSON local para pruebas.

Mantiene el pipeline desacoplado del origen del guion y permite ejecutar la
producción completa sin clave de API (modo `offline`), imprescindible para
probar el sistema en local y para un smoke test de CI sin secretos.

Además implementa la comprobación de similitud entre los guiones de una misma
tanda: dos vídeos del mismo run no deben contar la misma historia ni reutilizar
los mismos fondos o la misma música.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections.abc import Sequence
from pathlib import Path
from typing import Final

try:  # Ejecución como módulo: python -m src.main
    from src.asset_catalog import load_catalog
    from src.asset_validation import AssetPlanError, check_assets
    from src.channels import Channel, load_channel
    from src.gemini_agent import generate_video_script
    from src.models import VideoScript
except ModuleNotFoundError:  # Ejecución directa: python src/main.py
    from asset_catalog import load_catalog  # type: ignore[no-redef]
    from asset_validation import AssetPlanError, check_assets  # type: ignore[no-redef]
    from channels import Channel, load_channel  # type: ignore[no-redef]
    from gemini_agent import generate_video_script  # type: ignore[no-redef]
    from models import VideoScript  # type: ignore[no-redef]

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

#: Jaccard por encima del cual dos guiones se consideran el mismo tema.
SIMILARITY_THRESHOLD: Final[float] = 0.6
_WORD_RE: Final[re.Pattern[str]] = re.compile(r"[a-záéíóúñü0-9]{4,}")


def _normalize(text: str) -> str:
    """Normaliza texto para comparar palabras."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _tokens(text: str) -> set[str]:
    """Extrae el conjunto de palabras significativas de un texto."""
    return set(_WORD_RE.findall(_normalize(text)))


def similarity(first: VideoScript, second: VideoScript) -> float:
    """Calcula la similitud léxica entre dos guiones.

    Args:
        first: Primer guion.
        second: Segundo guion.

    Returns:
        Índice de Jaccard entre 0 y 1 sobre las palabras de título y narración.
    """
    text_a = " ".join([first.title, first.hook, *(s.narration for s in first.scenes)])
    text_b = " ".join([second.title, second.hook, *(s.narration for s in second.scenes)])
    tokens_a, tokens_b = _tokens(text_a), _tokens(text_b)
    if not tokens_a or not tokens_b:
        return 0.0
    return len(tokens_a & tokens_b) / len(tokens_a | tokens_b)


def too_similar(first: VideoScript, second: VideoScript) -> bool:
    """Indica si dos guiones cuentan esencialmente la misma historia.

    Args:
        first: Primer guion.
        second: Segundo guion.

    Returns:
        ``True`` si superan ``SIMILARITY_THRESHOLD``.
    """
    score = similarity(first, second)
    LOGGER.debug("Similitud entre guiones: %.2f", score)
    return score >= SIMILARITY_THRESHOLD


def shared_assets(first: VideoScript, second: VideoScript) -> list[str]:
    """Lista los assets visuales y musicales compartidos por dos guiones.

    Se comparan los fondos y la firma musical (género y semilla). Dos
    vídeos de la misma tanda no deben compartir ninguno de los dos.

    Args:
        first: Primer guion.
        second: Segundo guion.

    Returns:
        Lista de coincidencias, vacía si son independientes.
    """
    first_backgrounds = {scene.background_asset for scene in first.scenes}
    second_backgrounds = {scene.background_asset for scene in second.scenes}
    shared = sorted(first_backgrounds & second_backgrounds)

    if first.music.variation_seed == second.music.variation_seed:
        shared.append(f"music_seed:{first.music.variation_seed}")
    return shared


def load_offline_script(path: Path, *, channel: Channel | None = None) -> VideoScript:
    """Carga, valida y canonicaliza un guion desde JSON (modo sin API).

    Args:
        path: Archivo JSON con la forma de ``VideoScript``.
        channel: Perfil de canal para validar los assets.

    Returns:
        El guion validado.

    Raises:
        FileNotFoundError: Si el archivo no existe.
        ValueError: Si el JSON no cumple el esquema o el plan de assets falla.
    """
    if not path.is_file():
        raise FileNotFoundError(f"No existe el guion offline: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    script = VideoScript.model_validate(payload)
    active_channel = channel if channel is not None else load_channel()
    try:
        return check_assets(script, load_catalog(), active_channel)
    except AssetPlanError as exc:
        raise ValueError(f"{path.name}: plan de assets no válido: {exc}") from exc


def offline_scripts(directory: Path, *, channel: Channel | None = None) -> list[VideoScript]:
    """Carga todos los guiones ``*.json`` de un directorio, en orden.

    Args:
        directory: Carpeta con los JSON.
        channel: Perfil de canal para validar los assets.

    Returns:
        Lista de guiones validados (puede ser vacía).
    """
    if not directory.is_dir():
        return []
    scripts = [load_offline_script(p, channel=channel) for p in sorted(directory.glob("*.json"))]
    LOGGER.info("Modo offline: %d guion(es) cargados de %s", len(scripts), directory)
    return scripts


def next_script(
    *,
    index: int,
    topic: str | None,
    history: Sequence[str],
    offline: Sequence[VideoScript],
    channel: Channel | None = None,
    avoid_assets: Sequence[str] = (),
    style_hint: str = "",
) -> VideoScript:
    """Obtiene el guion del vídeo ``index``.

    Args:
        index: Posición del vídeo en la tanda (0-based).
        topic: Tema forzado, si lo hay.
        history: Temas ya publicados.
        offline: Guiones precargados; si hay, se usan en orden.
        channel: Perfil de canal activo.
        avoid_assets: Assets ya usados en esta tanda.
        style_hint: Nota de estilo para esta entrega.

    Returns:
        El guion del vídeo.

    Raises:
        IndexError: Si se piden más vídeos que guiones offline hay.
    """
    if offline:
        if index >= len(offline):
            raise IndexError(
                f"Solo hay {len(offline)} guion(es) offline para {index + 1} vídeos"
            )
        return offline[index]

    topic_for_video = topic
    if topic and index > 0:
        # El segundo vídeo no repite el tema forzado: pide una variante.
        topic_for_video = f"{topic} (enfoque distinto, historia independiente)"

    return generate_video_script(
        topic=topic_for_video,
        history=list(history),
        channel=channel,
        avoid_assets=avoid_assets,
        style_hint=style_hint,
    )
