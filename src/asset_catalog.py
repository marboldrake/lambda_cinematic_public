"""Acceso al catálogo de assets generado por ``scripts/build_asset_catalog.py``.

El catálogo se lee **una sola vez** por proceso (``lru_cache``): es un archivo de
cien mil caracteres y el pipeline lo consulta para cada escena. No se recorre el
disco de assets en tiempo de ejecución ni se vuelve a medir ningún audio con
``ffprobe``: todo está en el JSON.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any, Final

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parent.parent
CATALOG_PATH: Final[Path] = PROJECT_ROOT / "assets" / "asset_catalog.json"

#: Alias tolerados porque el propio repositorio nombra las carpetas con erratas.
CHARACTER_ALIASES: Final[dict[str, str]] = {
    "astronauta": "astonauta",
    "astronaut": "astonauta",
    "guerrero": "guerro_romano",
    "guerrero_romano": "guerro_romano",
    "roman": "guerro_romano",
    "doctor": "medico",
    "medico": "medico",
    "policia": "policia",
    "yo": "yo",
    "avatar": "yo",
}

#: Sinónimos de pose que Gemini puede usar en español o inglés.
POSE_ALIASES: Final[dict[str, str]] = {
    "neutral": "explicativo",
    "idle": "explicativo",
    "explicando": "explicativo",
    "explicar": "explicativo",
    "pointing": "indicando",
    "señalando": "indicando",
    "senalando": "indicando",
    "walking": "caminando",
    "running": "corriendo",
    "correr": "corriendo",
    "falling": "cayendo",
    "crouching": "agachado",
    "waving": "saludando",
    "saludo": "saludando",
    "happy": "feliz",
    "sad": "triste",
    "angry": "enfadado",
    "enojado": "enfadado",
    "thinking": "pensativo",
    "surprised": "sorprendido",
    "asombrado": "sorprendido",
}

#: Emoción -> pose por defecto cuando el guion no nombra una pose.
EMOTION_TO_POSE: Final[dict[str, str]] = {
    "happy": "feliz",
    "angry": "enfadado",
    "thinking": "pensativo",
    "surprised": "sorprendido",
    "neutral": "explicativo",
}


class CatalogError(RuntimeError):
    """El catálogo de assets falta o está corrupto."""


def slug(text: str) -> str:
    """Normaliza un texto a un identificador (minúsculas, sin acentos)."""
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_text = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "_", ascii_text.lower()).strip("_")


@lru_cache(maxsize=1)
def load_catalog(path: str | None = None) -> dict[str, Any]:
    """Carga el catálogo de assets (una vez por proceso).

    Args:
        path: Ruta alternativa, solo para tests.

    Returns:
        El catálogo completo como diccionario.

    Raises:
        CatalogError: Si el archivo no existe o no es JSON válido.
    """
    catalog_path = Path(path) if path else CATALOG_PATH
    if not catalog_path.is_file():
        raise CatalogError(
            f"No existe {catalog_path}. Ejecuta: python scripts/build_asset_catalog.py"
        )
    try:
        payload: dict[str, Any] = json.loads(catalog_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CatalogError(f"Catálogo ilegible ({catalog_path}): {exc}") from exc
    LOGGER.info(
        "Catálogo cargado: %d personajes, %d fondos, %d sfx, %d overlays",
        len(payload.get("characters", {})),
        len(payload.get("background_ids", [])),
        len(payload.get("sfx", {})),
        len(payload.get("overlays", {})),
    )
    return payload


def character_ids(catalog: dict[str, Any]) -> list[str]:
    """Devuelve los identificadores de personaje disponibles."""
    return sorted(catalog.get("characters", {}))


def background_ids(catalog: dict[str, Any]) -> list[str]:
    """Devuelve los identificadores de fondo disponibles."""
    return list(catalog.get("background_ids", []))


def resolve_character(catalog: dict[str, Any], raw: str) -> str | None:
    """Normaliza un personaje pedido por el LLM al identificador del catálogo.

    Args:
        catalog: Catálogo cargado.
        raw: Nombre devuelto por el LLM (``astronauta``, ``guerrero romano``...).

    Returns:
        Identificador canónico o ``None`` si no existe.
    """
    characters = catalog.get("characters", {})
    cleaned = slug(raw)
    if cleaned in characters:
        return cleaned
    alias = CHARACTER_ALIASES.get(cleaned)
    if alias and alias in characters:
        return alias
    for role_id, character in characters.items():
        if slug(str(character.get("display", ""))) == cleaned:
            return role_id
    return None


def resolve_pose(catalog: dict[str, Any], character_id: str, raw: str) -> str | None:
    """Normaliza una pose al nombre que usa el catálogo para ese personaje.

    Args:
        catalog: Catálogo cargado.
        character_id: Personaje ya resuelto.
        raw: Pose pedida por el LLM.

    Returns:
        Pose canónica o ``None`` si el personaje no la tiene.
    """
    character = catalog.get("characters", {}).get(character_id)
    if not character:
        return None
    poses = character.get("poses", [])
    cleaned = slug(raw)
    if cleaned in poses:
        return cleaned
    alias = POSE_ALIASES.get(cleaned)
    if alias and alias in poses:
        return alias
    for pose in poses:
        if slug(pose).startswith(cleaned) and cleaned:
            return pose
    return None


def resolve_background(catalog: dict[str, Any], raw: str) -> str | None:
    """Normaliza un fondo pedido por el LLM al identificador del catálogo.

    Args:
        catalog: Catálogo cargado.
        raw: Identificador o etiqueta devuelta por el LLM.

    Returns:
        Identificador canónico o ``None`` si no existe.
    """
    ids = background_ids(catalog)
    cleaned = raw.strip().strip("/")
    if cleaned in ids:
        return cleaned
    slugged = cleaned.lower().replace(" ", "_")
    for candidate in ids:
        if candidate.lower() == slugged:
            return candidate
    # Acepta "nature_3" o "nature 3" cuando la familia es única.
    short = slug(cleaned)
    matches = [candidate for candidate in ids if slug(candidate.replace("/", "_")) == short]
    if len(matches) == 1:
        return matches[0]
    matches = [candidate for candidate in ids if candidate.endswith("/" + short) or slug(candidate.split("/")[-1]) == short]
    if len(matches) == 1:
        return matches[0]
    return None


def resolve_overlay(catalog: dict[str, Any], raw: str) -> str | None:
    """Normaliza un overlay (IA, marca o finanzas) al identificador del catálogo."""
    overlays = catalog.get("overlays", {})
    if raw in overlays:
        return raw
    short = slug(raw)
    for overlay_id in overlays:
        if slug(overlay_id.replace("/", "_")) == short or overlay_id.endswith("/" + short):
            return overlay_id
    return None


def resolve_sfx(catalog: dict[str, Any], raw: str) -> str | None:
    """Normaliza un efecto de sonido al identificador del catálogo."""
    sfx = catalog.get("sfx", {})
    if raw in sfx:
        return raw
    short = slug(raw)
    for cue_id in sfx:
        if slug(cue_id.replace("/", "_")) == short:
            return cue_id
    matches = [cue_id for cue_id in sfx if cue_id.endswith("/" + short)]
    if len(matches) == 1:
        return matches[0]
    return None


def background_hero(catalog: dict[str, Any], background_id: str) -> str | None:
    """Devuelve la ruta relativa de la imagen principal de un fondo."""
    for family in catalog.get("backgrounds", {}).values():
        variant = family.get("variants", {}).get(background_id)
        if variant:
            return str(variant.get("hero") or "")
    return None


def character_image(
    catalog: dict[str, Any], character_id: str, pose: str
) -> str | None:
    """Devuelve la ruta relativa de la imagen de un personaje en una pose."""
    character = catalog.get("characters", {}).get(character_id)
    if not character:
        return None
    return character.get("images", {}).get(pose)


def overlay_file(catalog: dict[str, Any], overlay_id: str) -> str | None:
    """Devuelve la ruta relativa de un overlay."""
    overlay = catalog.get("overlays", {}).get(overlay_id)
    return str(overlay.get("file") or "") if overlay else None


def sfx_file(catalog: dict[str, Any], cue_id: str) -> str | None:
    """Devuelve la ruta relativa del archivo de un efecto de sonido."""
    cue = catalog.get("sfx", {}).get(cue_id)
    return str(cue.get("file") or "") if cue else None


def sfx_duration(catalog: dict[str, Any], cue_id: str) -> float | None:
    """Devuelve la duración medida de un efecto (``None`` si no se midió)."""
    cue = catalog.get("sfx", {}).get(cue_id)
    if not cue:
        return None
    duration = cue.get("duration_sec")
    return float(duration) if isinstance(duration, (int, float)) else None


def sfx_ids_by_group(catalog: dict[str, Any]) -> dict[str, list[str]]:
    """Agrupa los efectos de sonido por carpeta."""
    groups: dict[str, list[str]] = {}
    for cue_id, cue in catalog.get("sfx", {}).items():
        groups.setdefault(str(cue.get("group", "otros")), []).append(cue_id)
    return {group: sorted(ids) for group, ids in sorted(groups.items())}


def music_defaults(catalog: dict[str, Any]) -> dict[str, Any]:
    """Devuelve la configuración por defecto del generador de música."""
    music = catalog.get("music", {})
    defaults = music.get("defaults") if isinstance(music, dict) else None
    return dict(defaults) if isinstance(defaults, dict) else {}


def music_generator_path(catalog: dict[str, Any]) -> Path | None:
    """Devuelve la ruta absoluta del generador de música, si existe."""
    music = catalog.get("music", {})
    generator = music.get("generator") if isinstance(music, dict) else None
    if not generator:
        return None
    path = PROJECT_ROOT / str(generator)
    return path if path.is_file() else None


def prompt_digest(catalog: dict[str, Any], *, max_sfx: int | None = None) -> str:
    """Resume el catálogo para el prompt de Gemini (nombres, no rutas).

    Args:
        catalog: Catálogo cargado.
        max_sfx: Límite de efectos listados por grupo. ``None`` lista todos.

    Returns:
        Texto compacto con personajes, fondos, poses, overlay y efectos.
    """
    lines: list[str] = ["PERSONAJES (id: poses)"]
    for role_id, character in catalog.get("characters", {}).items():
        poses = ", ".join(character.get("poses", []))
        lines.append(f"- {role_id}: {poses}")

    lines += ["", "FONDOS (id por familia)"]
    for family_id, family in catalog.get("backgrounds", {}).items():
        ids = ", ".join(family.get("ids", []))
        lines.append(f"- {family_id}: {ids}")

    lines += ["", "EFECTOS DE SONIDO (id) agrupados por familia"]
    for group, ids in sfx_ids_by_group(catalog).items():
        shown = ids if max_sfx is None else ids[:max_sfx]
        suffix = "" if len(shown) == len(ids) else f" ... (+{len(ids) - len(shown)} más)"
        lines.append(f"- {group}: " + ", ".join(shown) + suffix)

    lines += ["", "OVERLAYS (id)"]
    by_group: dict[str, list[str]] = {}
    for overlay_id, overlay in catalog.get("overlays", {}).items():
        by_group.setdefault(str(overlay.get("group", "otros")), []).append(overlay_id)
    for group, ids in sorted(by_group.items()):
        lines.append(f"- {group}: " + ", ".join(sorted(ids)))

    return "\n".join(lines)
