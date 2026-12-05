"""Caché de respuestas de IA en disco.

Dos motivos, ambos pedidos explícitamente en el proyecto:

* **No consumir IA dos veces por lo mismo.** La clave es el hash de
  (modelo, instrucción de sistema, prompt): si ya se obtuvo una respuesta válida,
  se reutiliza tal cual.
* **Reproducibilidad.** Un vídeo se puede regenerar con el mismo guion aunque la
  API esté caída o la cuota agotada.

La caché vive en ``state/ai_cache/<hash>.json`` y se desactiva con
``AI_CACHE_DISABLE=true``. Cuando una entrada se reutiliza se registra en el log
con la fecha en que se guardó, para que quede claro que no hubo llamada real.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parent.parent
CACHE_DIR: Final[Path] = PROJECT_ROOT / "state" / "ai_cache"
CACHE_VERSION: Final[int] = 1


def cache_enabled() -> bool:
    """Indica si la caché está activa (``AI_CACHE_DISABLE`` la apaga)."""
    value = (os.environ.get("AI_CACHE_DISABLE", "false") or "false").strip().lower()
    return value not in {"1", "true", "yes", "on"}


def cache_key(model: str, system_instruction: str, prompt: str) -> str:
    """Calcula la clave de caché de una petición.

    Args:
        model: Modelo usado.
        system_instruction: Instrucción de sistema completa.
        prompt: Mensaje de usuario.

    Returns:
        SHA-256 hexadecimal de la terna.
    """
    digest = hashlib.sha256()
    for part in (model, system_instruction, prompt):
        digest.update(part.encode("utf-8"))
        digest.update(b"\x00")
    return digest.hexdigest()[:32]


def cache_path(key: str) -> Path:
    """Devuelve la ruta del archivo de una entrada."""
    return CACHE_DIR / f"{key}.json"


def load(key: str) -> dict[str, Any] | None:
    """Recupera una respuesta cacheada.

    Args:
        key: Clave de caché.

    Returns:
        El payload guardado, o ``None`` si no existe o está corrupto.
    """
    if not cache_enabled():
        return None
    path = cache_path(key)
    if not path.is_file():
        return None
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        LOGGER.warning("Caché ilegible (%s): %s", path.name, exc)
        return None
    if entry.get("version") != CACHE_VERSION:
        return None
    payload = entry.get("payload")
    if not isinstance(payload, dict):
        return None
    LOGGER.info(
        "Respuesta de IA reutilizada desde caché (%s, guardada %s)",
        path.name,
        entry.get("created_at", "?"),
    )
    return payload


def save(key: str, payload: dict[str, Any]) -> None:
    """Guarda una respuesta de IA validada.

    Args:
        key: Clave de caché.
        payload: JSON de la respuesta (ya validado por Pydantic).
    """
    if not cache_enabled():
        return
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    entry = {
        "version": CACHE_VERSION,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "payload": payload,
    }
    cache_path(key).write_text(
        json.dumps(entry, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    LOGGER.debug("Respuesta de IA guardada en caché: %s", key)
