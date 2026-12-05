"""Resuelve las solicitudes de Gemini en recursos reales.

Orden obligatorio:

1. **Biblioteca privada** (``lambda-assets-library``): se reutiliza lo que ya
   hay, por identificador o por etiquetas.
2. **Coverr**: solo si la biblioteca no tiene nada adecuado y quedan peticiones
   en el presupuesto de la tanda.
3. **Alternativa**: animación 2.5D procedural o se omite el recurso sin romper la
   escena.

El resultado se guarda en ``asset_resolution.json`` y cada recurso nuevo de
Coverr queda registrado en la biblioteca con su procedencia, licencia y hash.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Final

try:  # Ejecución como módulo: python -m src.main
    from src.models import VideoScript
except ModuleNotFoundError:  # Ejecución directa: python src/main.py
    from models import VideoScript  # type: ignore[no-redef]  # noqa: F401

from lib.asset_request import AssetRequest, AssetRequestBatch, AssetType

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

#: Peticiones a Coverr permitidas en una tanda (por debajo del límite de 50/h).
MAX_COVER_CALLS_PER_RUN: Final[int] = 6
#: Coincidencias mínimas de palabras para aceptar un clip.
MIN_MATCH_SCORE: Final[float] = 0.30


@dataclass
class ResolvedAsset:
    """Recurso asignado a una petición."""

    request_id: str
    scene_id: int
    source: str
    path: str = ""
    provider_id: str = ""
    title: str = ""
    license_name: str = ""
    attribution: str = ""
    score: float = 0.0
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Devuelve el recurso como diccionario."""
        return asdict(self)

    @property
    def usable(self) -> bool:
        """Indica si hay archivo utilizable."""
        return bool(self.path) and Path(self.path).is_file()


@dataclass
class ResolutionPlan:
    """Resolución completa de un vídeo."""

    items: list[ResolvedAsset] = field(default_factory=list)
    cover_calls: int = 0
    skipped: int = 0

    def for_scene(self, scene_id: int) -> list[ResolvedAsset]:
        """Recursos de una escena, los utilizables primero."""
        items = [item for item in self.items if item.scene_id == scene_id and item.usable]
        return sorted(items, key=lambda item: (item.source != "library", item.request_id))

    def to_dict(self) -> dict[str, Any]:
        """Devuelve el plan como diccionario."""
        return {
            "cover_calls": self.cover_calls,
            "skipped": self.skipped,
            "items": [item.to_dict() for item in self.items],
        }


def _plain(text: str) -> str:
    """Pasa el texto a minúsculas sin acentos.

    Args:
        text: Texto original.

    Returns:
        Texto normalizado para comparar.
    """
    import unicodedata  # noqa: PLC0415

    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _score(query: str, asset_name: str, tags: list[str]) -> float:
    """Mide el parecido entre la petición y un recurso.

    Args:
        query: Términos pedidos.
        asset_name: Nombre del recurso candidato.
        tags: Etiquetas del recurso.

    Returns:
        Puntuación entre 0 y 1.
    """
    words = {word for word in _plain(query).split() if len(word) > 2}
    if not words:
        return 0.0
    haystack = _plain(f"{asset_name} {' '.join(tags)}")
    hits = sum(1 for word in words if word in haystack)
    return hits / len(words)


def _library_search(
    library: Any, request: AssetRequest
) -> tuple[dict[str, Any] | None, float]:
    """Busca en la biblioteca privada.

    Args:
        library: Instancia de ``AssetLibrary`` o ``None``.
        request: Petición a resolver.

    Returns:
        ``(registro, puntuación)``.
    """
    if library is None:
        return None, 0.0
    query = request.search_terms
    try:
        record = library.search_asset(query)
    except Exception as exc:  # noqa: BLE001 - la biblioteca no debe romper el vídeo
        LOGGER.debug("Búsqueda en biblioteca falló: %s", exc)
        record = None
    if not record:
        return None, 0.0
    score = _score(query, str(record.get("name", "")), list(record.get("tags") or []))
    if score < MIN_MATCH_SCORE:
        return None, score
    return record, score


def resolve_requests(
    batch: AssetRequestBatch,
    script: VideoScript,
    *,
    library: Any | None = None,
    provider: Any | None = None,
    root: Path | None = None,
    max_cover_calls: int = MAX_COVER_CALLS_PER_RUN,
) -> ResolutionPlan:
    """Resuelve todas las peticiones con el orden biblioteca → Coverr → nada.

    Args:
        batch: Peticiones validadas.
        script: Guion del vídeo (para validar escenas).
        library: ``AssetLibrary`` montada o ``None``.
        provider: ``CoverProvider`` o ``None``.
        root: Raíz del proyecto para rutas relativas.
        max_cover_calls: Tope de peticiones a Coverr en esta tanda.

    Returns:
        El plan de resolución.
    """
    root = Path(root or ".")
    valid_scenes = {scene.id for scene in script.scenes}
    plan = ResolutionPlan()

    for request in batch.requests:
        if request.scene_id not in valid_scenes:
            plan.skipped += 1
            plan.items.append(
                ResolvedAsset(
                    request_id=request.id,
                    scene_id=request.scene_id,
                    source="none",
                    reason="escena inexistente",
                )
            )
            continue

        record, score = _library_search(library, request)
        if record:
            plan.items.append(
                ResolvedAsset(
                    request_id=request.id,
                    scene_id=request.scene_id,
                    source="library",
                    path=str(record.get("path", "")),
                    provider_id=str(record.get("id", "")),
                    title=str(record.get("name", "")),
                    license_name=str(record.get("license", "")),
                    score=round(score, 3),
                    reason="reutilizado de la biblioteca",
                )
            )
            continue

        if (
            provider is not None
            and request.type is AssetType.VIDEO
            and plan.cover_calls < max_cover_calls
        ):
            # La búsqueda de Coverr es estricta: se prueba primero con todas las
            # palabras y, si no hay nada, con la principal. Como mucho dos
            # consultas por petición.
            queries: list[str] = [request.search_terms]
            if request.keywords and request.keywords[0] != request.search_terms:
                queries.append(request.keywords[0])

            candidates: list[Any] = []
            for query in queries:
                if not query or plan.cover_calls >= max_cover_calls:
                    break
                try:
                    found = provider.search_assets(
                        query,
                        page_size=6,
                        vertical_only=False,
                    )
                    plan.cover_calls += 1
                except Exception as exc:  # noqa: BLE001 - límite, red o cuota
                    LOGGER.warning("Coverr no disponible (%s); se usa alternativa", exc)
                    break
                if found:
                    candidates = found
                    break

            best = None
            best_score = 0.0
            for candidate in candidates:
                candidate_score = _score(
                    request.search_terms, candidate.title, candidate.tags
                )
                if candidate_score > best_score:
                    best, best_score = candidate, candidate_score

            if best is not None and best_score >= MIN_MATCH_SCORE:
                try:
                    path = provider.download_asset(best)
                    if provider.validate_asset(path)["ok"]:
                        plan.items.append(
                            ResolvedAsset(
                                request_id=request.id,
                                scene_id=request.scene_id,
                                source="coverr",
                                path=str(path),
                                provider_id=best.id,
                                title=best.title,
                                license_name="coverr",
                                attribution="Vídeos: Coverr (coverr.co)",
                                score=round(best_score, 3),
                                reason="encontrado en Coverr",
                            )
                        )
                        _register_in_library(library, best, path, request)
                        continue
                except Exception as exc:  # noqa: BLE001 - descarga
                    LOGGER.warning("No se pudo descargar %s: %s", best.id, exc)

        plan.skipped += 1
        plan.items.append(
            ResolvedAsset(
                request_id=request.id,
                scene_id=request.scene_id,
                source="none",
                reason="sin recurso adecuado; la escena usa su animación procedural",
            )
        )

    LOGGER.info(
        "Resolución de assets: %d peticiones, %d a Coverr, %d sin recurso",
        len(batch.requests),
        plan.cover_calls,
        plan.skipped,
    )
    return plan


def _register_in_library(
    library: Any | None,
    asset: Any,
    path: Path,
    request: AssetRequest,
) -> None:
    """Guarda el clip en la biblioteca privada si está montada.

    Args:
        library: ``AssetLibrary`` o ``None``.
        asset: Recurso de Coverr.
        path: Archivo descargado.
        request: Petición que lo originó.
    """
    if library is None:
        return
    try:
        library.save_asset(
            Path(path),
            category="broll",
            name=asset.title or asset.id,
            description=asset.description,
            origin="coverr",
            license_name="coverr",
            external_id=asset.id,
            source_url=asset.mp4_download,
            tags=list(asset.tags) or list(request.keywords),
        )
    except TypeError:
        # Compatibilidad con la firma antigua del gestor.
        try:
            library.save_asset(Path(path), category="broll", name=asset.title or asset.id)
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("No se pudo registrar %s en la biblioteca: %s", asset.id, exc)
    except Exception as exc:  # noqa: BLE001
        LOGGER.warning("No se pudo registrar %s en la biblioteca: %s", asset.id, exc)


def save_plan(plan: ResolutionPlan, path: Path) -> Path:
    """Escribe el plan en disco.

    Args:
        plan: Plan de resolución.
        path: Destino del JSON.

    Returns:
        La ruta escrita.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(plan.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return path
