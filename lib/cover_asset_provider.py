"""Proveedor de recursos de Coverr (API oficial de vídeos de stock).

Documentación verificada en `https://api.coverr.co/docs` (2026-12-05):

* Base: ``https://api.coverr.co``.
* ``GET /videos`` con ``page``, ``page_size``, ``query``, ``filter``, ``sort``
  (``date`` | ``popular`` | ``trending``) y ``urls`` (boolean).
* ``GET /videos/:id`` devuelve siempre ``urls``.
* Descarga: ``urls.mp4_download``.
* Autenticación: cabecera ``x-api-key`` (recomendada), ``api_key`` por query o
  ``Authorization: Bearer``. Solo una por petición.
* Claves demo: 50 llamadas por hora y **sin** acceso premium (los vídeos premium
  salen con marca de agua), por eso se filtra ``is_premium:false``.

Licencia y atribución: la API es gratuita siempre que no se revenda ni se cobre
por ella, y exige mostrar el logotipo enlazado de Coverr donde se muestren los
vídeos (ver ``ATTRIBUTION``). Antes de usar los clips en un canal monetizado hay
que confirmar las condiciones en `https://coverr.co/license`.

La clave se lee de ``COVER_API_KEY`` y nunca se escribe en disco, se imprime ni
se guarda en la biblioteca.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final
from urllib.parse import quote

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

API_BASE: Final[str] = "https://api.coverr.co"
KEY_ENV: Final[str] = "COVER_API_KEY"
#: Límite del plan demo.
MAX_REQUESTS_PER_HOUR: Final[int] = 50
#: Fichero donde se persiste el contador de peticiones.
RATE_FILE: Final[str] = "state/cover_rate.json"
#: Caché de búsquedas y detalles.
CACHE_FILE: Final[str] = "state/cover_cache.json"
#: Caché de descargas por id.
ASSETS_DIR: Final[str] = "output/cover_assets"
REQUEST_TIMEOUT_SEC: Final[float] = 30.0
MAX_RETRIES: Final[int] = 3
RETRY_BASE_SEC: Final[float] = 2.0
#: Atribución exigida por Coverr.
ATTRIBUTION: Final[str] = "Vídeos: Coverr (coverr.co)"


class CoverError(RuntimeError):
    """La API de Coverr falló o no está configurada."""


class CoverLimitError(CoverError):
    """Se ha agotado la cuota de peticiones por hora."""


@dataclass
class CoverAsset:
    """Un vídeo de Coverr listo para usar."""

    id: str
    title: str
    description: str = ""
    tags: list[str] = field(default_factory=list)
    duration_sec: float = 0.0
    is_vertical: bool = False
    is_premium: bool = False
    aspect_ratio: str = ""
    poster: str = ""
    thumbnail: str = ""
    mp4: str = ""
    mp4_preview: str = ""
    mp4_download: str = ""
    license_note: str = "coverr"

    def to_dict(self) -> dict[str, Any]:
        """Devuelve el recurso como diccionario serializable."""
        return asdict(self)


def api_key() -> str | None:
    """Lee la clave de Coverr del entorno.

    Returns:
        La clave, o ``None`` si no está definida.
    """
    value = (os.environ.get(KEY_ENV) or "").strip()
    return value or None


def is_configured() -> bool:
    """Indica si hay clave de Coverr disponible."""
    return api_key() is not None


class RateLimiter:
    """Contador persistente de peticiones por hora."""

    def __init__(self, path: Path) -> None:
        """Inicializa el contador.

        Args:
            path: Archivo JSON donde se guarda el historial de marcas de tiempo.
        """
        self.path = path

    def _load(self) -> list[float]:
        """Carga las marcas de tiempo vigentes.

        Returns:
            Lista de timestamps de la última hora.
        """
        if not self.path.is_file():
            return []
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        stamps = payload.get("requests", []) if isinstance(payload, dict) else []
        cutoff = time.time() - 3600
        return [float(value) for value in stamps if float(value) > cutoff]

    def _save(self, stamps: list[float]) -> None:
        """Guarda las marcas de tiempo.

        Args:
            stamps: Marcas vigentes.
        """
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(
                {
                    "updated_at": datetime.now(UTC).isoformat(timespec="seconds"),
                    "requests": stamps,
                    "limit": MAX_REQUESTS_PER_HOUR,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    def used(self) -> int:
        """Peticiones realizadas en la última hora."""
        return len(self._load())

    def remaining(self) -> int:
        """Peticiones disponibles antes del límite."""
        return max(0, MAX_REQUESTS_PER_HOUR - self.used())

    def acquire(self) -> None:
        """Registra una petición o falla si no quedan.

        Raises:
            CoverLimitError: Si se alcanzó el límite horario.
        """
        stamps = self._load()
        if len(stamps) >= MAX_REQUESTS_PER_HOUR:
            raise CoverLimitError(
                f"Límite de {MAX_REQUESTS_PER_HOUR} peticiones/hora alcanzado; "
                "se usará la biblioteca local y las alternativas procedurales"
            )
        stamps.append(time.time())
        self._save(stamps)


class CoverProvider:
    """Cliente de la API de Coverr con caché y límite de peticiones."""

    def __init__(
        self,
        *,
        project_root: Path,
        session: Any | None = None,
        limiter: RateLimiter | None = None,
    ) -> None:
        """Inicializa el proveedor.

        Args:
            project_root: Raíz del proyecto (para caché y descargas).
            session: Objeto con ``get`` compatible con ``requests`` (para pruebas).
            limiter: Contador alternativo (para pruebas).
        """
        self.root = Path(project_root)
        self._session = session
        self.limiter = limiter or RateLimiter(self.root / RATE_FILE)
        self.cache_path = self.root / CACHE_FILE

    # ------------------------------------------------------------------ http
    def _http(self) -> Any:
        """Devuelve la sesión HTTP.

        Returns:
            La sesión inyectada o una de ``requests``.

        Raises:
            CoverError: Si ``requests`` no está instalado.
        """
        if self._session is not None:
            return self._session
        try:
            import requests  # noqa: PLC0415
        except ModuleNotFoundError as exc:  # pragma: no cover - dependencia base
            raise CoverError("requests no está instalado") from exc
        self._session = requests.Session()
        return self._session

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Hace una petición GET autenticada con reintentos.

        Args:
            path: Ruta relativa (``/videos``).
            params: Parámetros de consulta.

        Returns:
            El JSON de respuesta.

        Raises:
            CoverError: Si falta la clave o la API falla tras los reintentos.
            CoverLimitError: Si se agota el límite horario.
        """
        key = api_key()
        if key is None:
            raise CoverError(f"Falta {KEY_ENV}")

        last_error: Exception | None = None
        for attempt in range(1, MAX_RETRIES + 1):
            self.limiter.acquire()
            try:
                response = self._http().get(
                    f"{API_BASE}{path}",
                    params=params or {},
                    headers={"x-api-key": key},
                    timeout=REQUEST_TIMEOUT_SEC,
                )
            except Exception as exc:  # noqa: BLE001 - red
                last_error = exc
                LOGGER.warning("Coverr: fallo de red (intento %d/%d): %s", attempt, MAX_RETRIES, exc)
                time.sleep(RETRY_BASE_SEC * attempt)
                continue

            status = int(getattr(response, "status_code", 0))
            if status == 429:
                LOGGER.warning("Coverr: 429 en el intento %d; esperando", attempt)
                time.sleep(RETRY_BASE_SEC * attempt * 2)
                last_error = CoverError("límite de peticiones (429)")
                continue
            if status >= 500:
                LOGGER.warning("Coverr: %s en el intento %d", status, attempt)
                time.sleep(RETRY_BASE_SEC * attempt)
                last_error = CoverError(f"HTTP {status}")
                continue
            if status != 200:
                body = (getattr(response, "text", "") or "")[:200]
                raise CoverError(f"Coverr HTTP {status}: {body}")

            try:
                return response.json()
            except Exception as exc:  # noqa: BLE001 - JSON inválido
                raise CoverError(f"Respuesta no JSON de Coverr: {exc}") from exc

        raise CoverError(f"Coverr no respondió tras {MAX_RETRIES} intentos: {last_error}")

    # ------------------------------------------------------------------ cache
    def _load_cache(self) -> dict[str, Any]:
        """Carga la caché de búsquedas y detalles."""
        if not self.cache_path.is_file():
            return {"searches": {}, "videos": {}}
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"searches": {}, "videos": {}}
        return payload if isinstance(payload, dict) else {"searches": {}, "videos": {}}

    def _save_cache(self, cache: dict[str, Any]) -> None:
        """Guarda la caché."""
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(
            json.dumps(cache, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    # ------------------------------------------------------------------ api
    def search_assets(
        self,
        query: str,
        *,
        page_size: int = 6,
        vertical_only: bool = False,
        free_only: bool = True,
        sort: str = "popular",
        use_cache: bool = True,
    ) -> list[CoverAsset]:
        """Busca vídeos en Coverr.

        Args:
            query: Texto de búsqueda.
            page_size: Tamaño de página (1-20).
            vertical_only: Filtrar solo verticales.
            free_only: Excluir vídeos premium (marca de agua en claves demo).
            sort: ``popular``, ``date`` o ``trending``.
            use_cache: Reutilizar una búsqueda idéntica reciente.

        Returns:
            Lista de recursos ordenados por relevancia del proveedor.

        Raises:
            CoverError: Si la API falla.
            CoverLimitError: Si se agota la cuota.
        """
        clean = " ".join(query.split())[:120]
        if not clean:
            return []

        cache_key = f"{clean}|{page_size}|{vertical_only}|{free_only}|{sort}"
        cache = self._load_cache()
        if use_cache and cache_key in cache.get("searches", {}):
            LOGGER.info("Coverr: búsqueda reutilizada de caché (%s)", clean)
            return [CoverAsset(**item) for item in cache["searches"][cache_key]]

        filters = []
        if vertical_only:
            filters.append("is_vertical:true")
        if free_only:
            filters.append("is_premium:false")
        params: dict[str, Any] = {
            "query": clean,
            "page_size": max(1, min(page_size, 20)),
            "sort": sort,
            "urls": "true",
        }
        if filters:
            params["filter"] = ",".join(filters)

        payload = self._get("/videos", params)
        assets = [_parse_video(hit) for hit in payload.get("hits", []) if isinstance(hit, dict)]
        cache.setdefault("searches", {})[cache_key] = [asset.to_dict() for asset in assets]
        self._save_cache(cache)
        LOGGER.info("Coverr: %d resultados para %r", len(assets), clean)
        return assets

    def get_asset_details(self, asset_id: str, *, use_cache: bool = True) -> CoverAsset:
        """Obtiene un vídeo por id (con ``urls`` siempre presentes).

        Args:
            asset_id: Identificador de Coverr.
            use_cache: Reutilizar el detalle cacheado.

        Returns:
            El recurso.

        Raises:
            CoverError: Si la API falla o el id no existe.
        """
        cache = self._load_cache()
        if use_cache and asset_id in cache.get("videos", {}):
            return CoverAsset(**cache["videos"][asset_id])

        payload = self._get(f"/videos/{quote(asset_id, safe='')}")
        if not isinstance(payload, dict) or not payload.get("id"):
            raise CoverError(f"Coverr no devolvió el vídeo {asset_id}")
        asset = _parse_video(payload)
        cache.setdefault("videos", {})[asset_id] = asset.to_dict()
        self._save_cache(cache)
        return asset

    # --------------------------------------------------------------- download
    def get_cached_asset(self, asset_id: str) -> Path | None:
        """Busca un vídeo ya descargado.

        Args:
            asset_id: Identificador de Coverr.

        Returns:
            Ruta del archivo o ``None``.
        """
        target = self.root / ASSETS_DIR / f"{asset_id}.mp4"
        return target if target.is_file() and target.stat().st_size > 0 else None

    def download_asset(self, asset: CoverAsset, *, max_bytes: int = 60 * 1024 * 1024) -> Path:
        """Descarga el ``mp4_download`` de un recurso.

        Args:
            asset: Recurso con ``mp4_download``.
            max_bytes: Tamaño máximo aceptado.

        Returns:
            Ruta del archivo descargado.

        Raises:
            CoverError: Si no hay URL, el archivo es demasiado grande o falla.
        """
        cached = self.get_cached_asset(asset.id)
        if cached is not None:
            return cached
        if not asset.mp4_download:
            raise CoverError(f"El recurso {asset.id} no trae mp4_download")

        target = self.root / ASSETS_DIR / f"{asset.id}.mp4"
        target.parent.mkdir(parents=True, exist_ok=True)
        self.limiter.acquire()
        response = self._http().get(asset.mp4_download, timeout=REQUEST_TIMEOUT_SEC, stream=True)
        status = int(getattr(response, "status_code", 0))
        if status != 200:
            raise CoverError(f"Descarga de Coverr falló (HTTP {status})")

        content_length = int(getattr(response, "headers", {}).get("content-length", 0) or 0)
        if content_length > max_bytes:
            raise CoverError(f"El vídeo {asset.id} pesa {content_length} bytes; se descarta")

        data = response.content if hasattr(response, "content") else b""
        if not data:
            raise CoverError(f"Descarga vacía de {asset.id}")
        target.write_bytes(data)
        LOGGER.info("Coverr: descargado %s (%.1f MB)", target.name, len(data) / 1024**2)
        return target

    def validate_asset(self, path: Path) -> dict[str, Any]:
        """Comprueba que un vídeo descargado se puede usar.

        Args:
            path: Archivo descargado.

        Returns:
            ``{"ok": bool, "duration_sec": float, "width": int, "height": int}``.
        """
        try:
            import subprocess  # noqa: PLC0415

            completed = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=width,height:format=duration",
                    "-of",
                    "json",
                    str(path),
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
            payload = json.loads(completed.stdout or "{}")
        except Exception as exc:  # noqa: BLE001 - ffprobe ausente
            LOGGER.warning("Coverr: ffprobe no disponible (%s); validación básica", exc)
            try:
                blob = Path(path).read_bytes()[:64]
            except OSError:
                return {"ok": False, "duration_sec": 0.0, "width": 0, "height": 0}
            ok = len(blob) >= 24 and b"ftyp" in blob
            return {"ok": ok, "duration_sec": 0.0, "width": 0, "height": 0}

        streams = payload.get("streams") or [{}]
        stream = streams[0] if streams else {}
        duration = float((payload.get("format") or {}).get("duration", 0) or 0)
        width = int(stream.get("width", 0) or 0)
        height = int(stream.get("height", 0) or 0)
        return {
            "ok": duration > 1.0 and width >= 480 and height >= 480,
            "duration_sec": round(duration, 3),
            "width": width,
            "height": height,
        }

    def check_api_limit(self) -> dict[str, int]:
        """Resume el consumo de la cuota horaria.

        Returns:
            ``{"used": n, "remaining": n, "limit": n}``.
        """
        used = self.limiter.used()
        return {
            "used": used,
            "remaining": max(0, MAX_REQUESTS_PER_HOUR - used),
            "limit": MAX_REQUESTS_PER_HOUR,
        }


def _parse_video(hit: dict[str, Any]) -> CoverAsset:
    """Convierte un ``hit``/detalle de Coverr en :class:`CoverAsset`.

    Args:
        hit: Objeto JSON del proveedor.

    Returns:
        El recurso normalizado.
    """
    urls = hit.get("urls") if isinstance(hit.get("urls"), dict) else {}
    return CoverAsset(
        id=str(hit.get("id", "")),
        title=str(hit.get("title", "")),
        description=str(hit.get("description", "")),
        tags=[str(tag) for tag in (hit.get("tags") or [])],
        duration_sec=float(hit.get("duration", 0) or 0),
        is_vertical=bool(hit.get("is_vertical", False)),
        is_premium=bool(hit.get("is_premium", False)),
        aspect_ratio=str(hit.get("aspect_ratio", "")),
        poster=str(hit.get("poster", "")),
        thumbnail=str(hit.get("thumbnail", "")),
        mp4=str(urls.get("mp4", "")),
        mp4_preview=str(urls.get("mp4_preview", "")),
        mp4_download=str(urls.get("mp4_download", "")),
    )
