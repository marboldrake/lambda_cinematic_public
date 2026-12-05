"""Perfiles de canal: qué personaje y qué assets puede usar cada canal.

El mismo pipeline sirve para cualquier canal. Un canal restringe:

* el personaje (``locked_character``): ``None`` deja que el LLM elija;
* las familias de fondos, grupos de efectos y grupos de overlays permitidos;
* el tema y el tono, que se inyectan en el prompt;
* la voz del TTS y la duración objetivo.

El perfil activo se elige con la variable de entorno ``CHANNEL`` (por defecto
``what_if``). Los perfiles viven en ``config/channels/*.json``.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parent.parent
CHANNELS_DIR: Final[Path] = PROJECT_ROOT / "config" / "channels"
DEFAULT_CHANNEL: Final[str] = "what_if"


class ChannelError(RuntimeError):
    """El perfil de canal no existe o no es válido."""


@dataclass(frozen=True)
class Channel:
    """Perfil de un canal de YouTube."""

    id: str
    name: str
    description: str = ""
    #: Si no es ``None``, todos los vídeos usan este personaje.
    locked_character: str | None = None
    #: Familias de fondos permitidas (vacío = todas).
    background_families: tuple[str, ...] = ()
    #: Grupos de efectos permitidos (vacío = todos).
    sfx_groups: tuple[str, ...] = ()
    #: Grupos de overlays permitidos (vacío = todos).
    overlay_groups: tuple[str, ...] = ()
    #: Dominio temático para el prompt.
    topic_domain: str = ""
    #: Voz del TTS; ``None`` deja la de ``TTS_VOICE``.
    tts_voice: str | None = None
    target_sec: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def allows_background(self, background_id: str) -> bool:
        """Indica si el fondo pertenece a una familia permitida.

        Args:
            background_id: Identificador del catálogo (``familia/variante``).

        Returns:
            ``True`` si el canal lo permite.
        """
        if not self.background_families:
            return True
        family = background_id.split("/")[0]
        return family in self.background_families

    def allows_sfx_group(self, group: str) -> bool:
        """Indica si el grupo de efectos está permitido."""
        return not self.sfx_groups or group in self.sfx_groups

    def allows_overlay_group(self, group: str) -> bool:
        """Indica si el grupo de overlays está permitido."""
        return not self.overlay_groups or group in self.overlay_groups


def _as_tuple(value: Any) -> tuple[str, ...]:
    """Convierte una lista JSON en tupla de cadenas."""
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(str(item).strip() for item in value if str(item).strip())


def load_channel(channel_id: str | None = None, *, directory: Path | None = None) -> Channel:
    """Carga el perfil de canal indicado (o el de ``CHANNEL``).

    Args:
        channel_id: Identificador del perfil; si falta se usa ``CHANNEL``.
        directory: Carpeta alternativa de perfiles, solo para tests.

    Returns:
        El perfil cargado.

    Raises:
        ChannelError: Si el archivo no existe o le faltan campos obligatorios.
    """
    resolved = (channel_id or os.environ.get("CHANNEL") or DEFAULT_CHANNEL).strip()
    folder = directory or CHANNELS_DIR
    path = folder / f"{resolved}.json"
    if not path.is_file():
        available = ", ".join(sorted(p.stem for p in folder.glob("*.json"))) or "ninguno"
        raise ChannelError(
            f"No existe el perfil de canal {path} (disponibles: {available})."
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ChannelError(f"Perfil de canal ilegible ({path}): {exc}") from exc

    if not isinstance(payload, dict) or not payload.get("id"):
        raise ChannelError(f"El perfil {path} no declara 'id'.")

    channel = Channel(
        id=str(payload["id"]),
        name=str(payload.get("name") or payload["id"]),
        description=str(payload.get("description") or ""),
        locked_character=(str(payload["locked_character"]).strip() or None)
        if payload.get("locked_character")
        else None,
        background_families=_as_tuple(payload.get("background_families")),
        sfx_groups=_as_tuple(payload.get("sfx_groups")),
        overlay_groups=_as_tuple(payload.get("overlay_groups")),
        topic_domain=str(payload.get("topic_domain") or ""),
        tts_voice=(str(payload["tts_voice"]).strip() or None)
        if payload.get("tts_voice")
        else None,
        target_sec=int(payload["target_sec"]) if payload.get("target_sec") else None,
        extra=payload,
    )
    LOGGER.info(
        "Canal activo: %s (%s)%s",
        channel.id,
        channel.name,
        f", personaje fijo {channel.locked_character}" if channel.locked_character else "",
    )
    return channel


def list_channels(directory: Path | None = None) -> list[str]:
    """Lista los identificadores de perfil disponibles."""
    folder = directory or CHANNELS_DIR
    return sorted(p.stem for p in folder.glob("*.json"))
