"""Subida a YouTube (Data API v3) opcional y tolerante a fallos.

Reglas del pipeline: el vídeo se sube como **privado** y se programa con
``publishAt`` a partir de la hora ideal que calculó el modelo. Cualquier error
de la API se registra y se devuelve ``None``: el job de GitHub Actions no debe
caerse por la subida, porque los artefactos siguen siendo válidos.

Credenciales esperadas en el entorno (secretos del repo):

* ``YT_CLIENT_ID``
* ``YT_CLIENT_SECRET``
* ``YT_REFRESH_TOKEN``
"""

from __future__ import annotations

import logging
import os
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final

try:  # Ejecución como módulo: python -m src.main
    from src.models import VideoScript
    from src.utils import get_bool_env
except ModuleNotFoundError:  # Ejecución directa: python src/main.py
    from models import VideoScript  # type: ignore[no-redef]
    from utils import get_bool_env  # type: ignore[no-redef]

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

_TOKEN_URI: Final[str] = "https://oauth2.googleapis.com/token"
_VIDEO_CATEGORY_ID: Final[str] = "22"  # People & Blogs
_MIN_LEAD_MINUTES: Final[int] = 15
#: YouTube no admite programar publicaciones a más de 60 días vista.
_MAX_LEAD_DAYS: Final[int] = 60
_HHMM_RE: Final[re.Pattern[str]] = re.compile(r"(\d{1,2})\s*[:.]\s*(\d{2})")


def _canary_timezone() -> object:
    """Devuelve la zona de Canarias o UTC si ``zoneinfo`` no la conoce.

    Returns:
        Un ``tzinfo`` utilizable.
    """
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("Atlantic/Canary")
    except Exception:  # tzdata ausente (habitual en Windows)
        LOGGER.warning(
            "No se pudo cargar Atlantic/Canary; se interpreta la hora como UTC"
        )
        return UTC


def next_publish_iso(ideal_time_text: str) -> str | None:
    """Convierte la hora ideal de Canarias en el ``publishAt`` de YouTube.

    Interpreta el primer ``HH:MM`` del texto como hora local de Canarias y
    devuelve la próxima aparición de esa hora en UTC, en formato RFC 3339.

    Args:
        ideal_time_text: Texto del guion, p. ej. ``"18:30 (Canarias)"``.

    Returns:
        Instante ISO 8601 en UTC (``2026-12-03T18:30:00Z``) o ``None`` si el
        texto no contiene una hora.
    """
    match = _HHMM_RE.search(ideal_time_text or "")
    if match is None:
        LOGGER.warning("No se encontró una hora en %r", ideal_time_text)
        return None

    hour = int(match.group(1))
    minute = int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        LOGGER.warning("Hora fuera de rango en %r", ideal_time_text)
        return None

    tz = _canary_timezone()
    now = datetime.now(tz)
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= now + timedelta(minutes=_MIN_LEAD_MINUTES):
        candidate += timedelta(days=1)

    return candidate.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def upload_enabled() -> bool:
    """Indica si la subida está pedida por el entorno.

    Returns:
        ``True`` solo si ``UPLOAD_TO_YOUTUBE`` es un booleano verdadero.
    """
    return get_bool_env("UPLOAD_TO_YOUTUBE", default=False)


def resolve_publish_at(script: VideoScript) -> str | None:
    """Decide el ``publishAt`` definitivo del vídeo.

    Prioridad:

    1. La fecha exacta que eligió Gemini (``script.publish_at_utc``), si está en
       el futuro y dentro de la ventana admitida por YouTube.
    2. Si no sirve, la próxima aparición de la hora ideal de Canarias.

    Args:
        script: Guion del vídeo.

    Returns:
        Instante RFC 3339 en UTC (``2026-12-05T18:30:00Z``) o ``None`` si no hay
        una hora utilizable.
    """
    raw = (script.publish_at_utc or "").strip()
    if not raw:
        return next_publish_iso(script.ideal_publish_time_canarias)

    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        LOGGER.warning("publish_at_utc no interpretable (%r); se usa la hora ideal", raw)
        return next_publish_iso(script.ideal_publish_time_canarias)

    now = datetime.now(UTC)
    if parsed <= now + timedelta(minutes=_MIN_LEAD_MINUTES):
        LOGGER.warning(
            "publish_at_utc (%s) ya pasó o no deja margen; se usa la hora ideal", raw
        )
        return next_publish_iso(script.ideal_publish_time_canarias)
    if parsed > now + timedelta(days=_MAX_LEAD_DAYS):
        LOGGER.warning(
            "publish_at_utc (%s) supera los %d días; se usa la hora ideal",
            raw,
            _MAX_LEAD_DAYS,
        )
        return next_publish_iso(script.ideal_publish_time_canarias)

    return parsed.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _build_service() -> object:
    """Construye el cliente de YouTube Data API v3.

    Returns:
        Recurso ``youtube`` de ``googleapiclient``.

    Raises:
        RuntimeError: Si faltan credenciales OAuth en el entorno.
    """
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    client_id = os.environ.get("YT_CLIENT_ID", "").strip()
    client_secret = os.environ.get("YT_CLIENT_SECRET", "").strip()
    refresh_token = os.environ.get("YT_REFRESH_TOKEN", "").strip()

    missing = [
        name
        for name, value in (
            ("YT_CLIENT_ID", client_id),
            ("YT_CLIENT_SECRET", client_secret),
            ("YT_REFRESH_TOKEN", refresh_token),
        )
        if not value
    ]
    if missing:
        raise RuntimeError(
            "Faltan credenciales de YouTube: " + ", ".join(missing)
        )

    credentials = Credentials(
        token=None,
        refresh_token=refresh_token,
        client_id=client_id,
        client_secret=client_secret,
        token_uri=_TOKEN_URI,
    )
    return build("youtube", "v3", credentials=credentials, cache_discovery=False)


def upload_video(
    video_path: Path,
    script: VideoScript,
    *,
    thumbnail_path: Path | None = None,
) -> str | None:
    """Sube el vídeo como privado y programa su publicación.

    Args:
        video_path: Ruta del ``short.mp4``.
        script: Guion del que salen título, descripción y hora de publicación.
        thumbnail_path: Miniatura opcional (se ignora si no existe).

    Returns:
        El ``videoId`` de YouTube, o ``None`` si la subida está desactivada o
        falló (en ese caso queda registrado en el log).
    """
    if not upload_enabled():
        LOGGER.info("UPLOAD_TO_YOUTUBE desactivado: no se sube el vídeo")
        return None

    if not video_path.is_file():
        LOGGER.error("No existe el vídeo a subir: %s", video_path)
        return None

    try:
        from googleapiclient.http import MediaFileUpload

        service = _build_service()
        publish_at = resolve_publish_at(script)

        status: dict[str, object] = {
            "privacyStatus": "private",
            "selfDeclaredMadeForKids": False,
        }
        if publish_at is not None:
            status["publishAt"] = publish_at

        body = {
            "snippet": {
                "title": script.title,
                "description": script.description,
                "categoryId": _VIDEO_CATEGORY_ID,
                "defaultLanguage": "es",
                "defaultAudioLanguage": "es",
            },
            "status": status,
        }

        media = MediaFileUpload(
            str(video_path),
            mimetype="video/mp4",
            chunksize=4 * 1024 * 1024,
            resumable=True,
        )
        request = service.videos().insert(  # type: ignore[attr-defined]
            part="snippet,status",
            body=body,
            media_body=media,
        )

        response: dict[str, object] | None = None
        while response is None:
            status_progress, response = request.next_chunk()
            if status_progress is not None:
                LOGGER.info(
                    "Subida a YouTube: %d%%",
                    int(status_progress.progress() * 100),
                )

        video_id = str(response.get("id", "")) if response else ""
        LOGGER.info(
            "Vídeo subido: id=%s, publishAt=%s", video_id or "desconocido", publish_at
        )

        if thumbnail_path is not None and thumbnail_path.is_file():
            try:
                service.thumbnails().set(  # type: ignore[attr-defined]
                    videoId=video_id,
                    media_body=MediaFileUpload(str(thumbnail_path)),
                ).execute()
                LOGGER.info("Miniatura subida para %s", video_id)
            except Exception as exc:  # la miniatura nunca debe romper la subida
                LOGGER.error("No se pudo subir la miniatura: %s", exc)

        return video_id or None

    except Exception as exc:  # credenciales, cuota, red, API
        LOGGER.error("La subida a YouTube falló: %s", exc)
        return None
