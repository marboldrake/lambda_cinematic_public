"""Validación del plan de assets de un guion contra el catálogo y el canal.

``VideoScript`` valida la *forma*; este módulo valida el *contenido*: que cada
fondo, pose, overlay y efecto exista de verdad en ``assets/asset_catalog.json`` y
que el canal activo los permita.

La estrategia es tolerante con la forma de escribir del LLM y estricta con la
existencia del asset: normaliza lo que se parece (``astronauta`` ->
``astonauta``, ``walking`` -> ``caminando``) y solo pide repetir la generación
cuando el asset no existe.
"""

from __future__ import annotations

import logging
from typing import Final

try:  # Ejecución como módulo: python -m src.main
    from src.asset_catalog import (
        EMOTION_TO_POSE,
        background_hero,
        character_image,
        resolve_background,
        resolve_overlay,
        resolve_pose,
        resolve_sfx,
        sfx_ids_by_group,
    )
    from src.asset_catalog import (
        resolve_character as resolve_character_id,
    )
    from src.channels import Channel
    from src.models import VideoScript
except ModuleNotFoundError:  # Ejecución directa: python src/main.py
    from asset_catalog import (  # type: ignore[no-redef]
        EMOTION_TO_POSE,
        background_hero,
        character_image,
        resolve_background,
        resolve_overlay,
        resolve_pose,
        resolve_sfx,
        sfx_ids_by_group,
    )
    from asset_catalog import (
        resolve_character as resolve_character_id,
    )
    from channels import Channel  # type: ignore[no-redef]
    from models import VideoScript  # type: ignore[no-redef]

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

#: Cuántos identificadores válidos se listan en un mensaje de error.
MAX_SUGGESTIONS: Final[int] = 40


class AssetPlanError(RuntimeError):
    """El plan de assets del guion no se puede resolver contra el catálogo."""


def _suggestions(ids: list[str]) -> str:
    """Formatea una lista corta de identificadores válidos."""
    shown = ids[:MAX_SUGGESTIONS]
    suffix = "" if len(shown) == len(ids) else f" ... (+{len(ids) - len(shown)})"
    return ", ".join(shown) + suffix


def resolve_video_character(
    catalog: dict[str, object], channel: Channel, requested: str
) -> str | None:
    """Resuelve el personaje del vídeo aplicando el candado del canal.

    Args:
        catalog: Catálogo cargado.
        channel: Perfil de canal activo.
        requested: Personaje pedido por el guion.

    Returns:
        Identificador canónico, o ``None`` si el canal no lo fija y el pedido no
        existe en el catálogo.
    """
    if channel.locked_character:
        return channel.locked_character
    if not requested.strip():
        return None
    return resolve_character_id(catalog, requested)


def canonicalize_script(
    script: VideoScript, catalog: dict[str, object], channel: Channel
) -> list[str]:
    """Normaliza los identificadores de assets del guion in situ.

    Args:
        script: Guion ya validado por Pydantic. Se modifica.
        catalog: Catálogo cargado.
        channel: Perfil de canal activo.

    Returns:
        Lista de problemas irresolubles (vacía si todo encaja).
    """
    problems: list[str] = []
    characters = sorted(catalog.get("characters", {}))  # type: ignore[arg-type]

    requested_character = (script.character or "").strip()
    character_id = resolve_video_character(catalog, channel, requested_character)
    if character_id is None:
        problems.append(
            f"Personaje desconocido {requested_character!r}. Válidos: {_suggestions(characters)}"
        )
        return problems
    script.character = character_id

    backgrounds: list[str] = []
    sfx_by_group = sfx_ids_by_group(catalog)
    all_sfx = [cue for ids in sfx_by_group.values() for cue in ids]

    for scene in script.scenes:
        background = resolve_background(catalog, scene.background_asset)
        if background is None:
            problems.append(
                f"Escena {scene.id}: fondo desconocido {scene.background_asset!r}. "
                f"Válidos: {_suggestions(list(catalog.get('background_ids', [])))}"
            )
        elif not channel.allows_background(background):
            problems.append(
                f"Escena {scene.id}: el fondo {background!r} no está permitido en el "
                f"canal {channel.id}. Permitidos: {', '.join(channel.background_families)}"
            )
        else:
            scene.background_asset = background
            backgrounds.append(background)

        pose_raw = (scene.character_pose or "").strip()
        pose = resolve_pose(catalog, character_id, pose_raw) if pose_raw else None
        if pose is None:
            pose = EMOTION_TO_POSE.get(scene.character_emotion.value, "explicativo")
            pose = resolve_pose(catalog, character_id, pose) or pose
        scene.character_pose = pose
        if character_image(catalog, character_id, pose) is None:
            problems.append(
                f"Escena {scene.id}: el personaje {character_id!r} no tiene la pose "
                f"{pose!r}."
            )

        resolved_overlays: list[str] = []
        for raw_overlay in scene.overlays:
            overlay = resolve_overlay(catalog, raw_overlay)
            if overlay is None:
                LOGGER.warning(
                    "Escena %d: overlay desconocido %r, se omite", scene.id, raw_overlay
                )
                continue
            group = str(catalog.get("overlays", {}).get(overlay, {}).get("group", ""))  # type: ignore[union-attr]
            if not channel.allows_overlay_group(group):
                LOGGER.warning(
                    "Escena %d: overlay %r fuera del canal %s, se omite",
                    scene.id,
                    overlay,
                    channel.id,
                )
                continue
            resolved_overlays.append(overlay)
        scene.overlays = resolved_overlays

        for cue in scene.sfx_cues:
            resolved = resolve_sfx(catalog, cue.asset)
            if resolved is None:
                problems.append(
                    f"Escena {scene.id}: efecto desconocido {cue.asset!r}. "
                    f"Válidos: {_suggestions(all_sfx)}"
                )
                continue
            group = str(catalog.get("sfx", {}).get(resolved, {}).get("group", ""))  # type: ignore[union-attr]
            if not channel.allows_sfx_group(group):
                problems.append(
                    f"Escena {scene.id}: el efecto {resolved!r} (grupo {group!r}) no "
                    f"está permitido en el canal {channel.id}. "
                    f"Grupos permitidos: {', '.join(channel.sfx_groups)}"
                )
                continue
            cue.asset = resolved

    if backgrounds and len(set(backgrounds)) < 2:
        problems.append(
            "El vídeo repite un único fondo; usa al menos dos background_asset distintos."
        )

    return problems


def check_assets(
    script: VideoScript, catalog: dict[str, object], channel: Channel
) -> VideoScript:
    """Valida los assets del guion y devuelve el guion canonicalizado.

    Args:
        script: Guion validado por Pydantic.
        catalog: Catálogo cargado.
        channel: Perfil de canal activo.

    Returns:
        El mismo guion, con los identificadores normalizados.

    Raises:
        AssetPlanError: Si algún asset no existe o el canal lo prohíbe.
    """
    problems = canonicalize_script(script, catalog, channel)
    if problems:
        raise AssetPlanError(" | ".join(problems))
    return script


def describe_plan(script: VideoScript, catalog: dict[str, object]) -> dict[str, object]:
    """Resume el plan de assets del guion (para logs, metadatos y diagnóstico).

    Args:
        script: Guion canonicalizado.
        catalog: Catálogo cargado.

    Returns:
        Diccionario serializable con personaje, escenas y assets usados.
    """
    scenes: list[dict[str, object]] = []
    for scene in script.scenes:
        scenes.append(
            {
                "id": scene.id,
                "template": scene.template.value,
                "background": scene.background_asset,
                "background_file": background_hero(catalog, scene.background_asset),
                "pose": scene.character_pose,
                "character_file": character_image(catalog, script.character, scene.character_pose),
                "overlays": list(scene.overlays),
                "sfx": [
                    {
                        "asset": cue.asset,
                        "at_sec": cue.at_sec,
                        "duration_sec": cue.duration_sec,
                        "gain": cue.gain,
                    }
                    for cue in scene.sfx_cues
                ],
            }
        )
    return {
        "channel": "",
        "character": script.character,
        "music": script.music.model_dump(mode="json"),
        "publish_at_utc": script.publish_at_utc,
        "scenes": scenes,
    }
