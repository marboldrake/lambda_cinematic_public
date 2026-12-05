"""Construye solicitudes de assets a partir del guion y su plan visual.

Sin llamar a Gemini: usa el concepto detectado para cada escena y lo traduce a
términos de búsqueda en inglés (Coverr es un banco de vídeo en inglés). Cuando
Gemini genera su propia lista, esta función sirve de respaldo.
"""

from __future__ import annotations

import logging
from typing import Final

from lib.asset_request import AssetPosition, AssetRequest, AssetRequestBatch, AssetType

try:  # Ejecución como módulo: python -m src.main
    from src.models import VideoScript
except ModuleNotFoundError:  # Ejecución directa: python src/main.py
    from models import VideoScript  # type: ignore[no-redef]  # noqa: F401

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

#: Términos de búsqueda por primitiva (en inglés, para Coverr).
PRIMITIVE_SEARCH: Final[dict[str, tuple[str, str, list[str]]]] = {
    "pulse": ("Corazón o pulmones en movimiento", "heart beating lungs breathing", ["heart", "lungs"]),
    "fall": ("Objeto cayendo", "apple falling gravity", ["apple", "falling"]),
    "flow": ("Flujo de partículas o líquido", "blood flow particles", ["flow", "particles"]),
    "reveal": ("Datos o gráfico", "chart data graph", ["chart", "data"]),
}

#: Rótulo visible de la petición por primitiva.
PRIMITIVE_NAME: Final[dict[str, str]] = {
    "pulse": "Órgano en movimiento",
    "fall": "Objeto que cae",
    "flow": "Flujo explicativo",
    "reveal": "Diagrama de datos",
}


def build_requests(script: VideoScript, discovery: object) -> AssetRequestBatch:
    """Traduce el plan visual en solicitudes validadas.

    Args:
        script: Guion del vídeo.
        discovery: ``DiscoveryPlan`` con las escenas resueltas.

    Returns:
        Lote de peticiones ordenado por prioridad.
    """
    scenes = getattr(discovery, "scenes", []) or []
    by_id = {scene.id: scene for scene in script.scenes}
    requests: list[AssetRequest] = []

    for item in scenes:
        scene = by_id.get(getattr(item, "scene_id", 0))
        primitive = getattr(item, "primitive", None)
        if scene is None or primitive not in PRIMITIVE_SEARCH:
            continue
        name_hint, english, tags = PRIMITIVE_SEARCH[primitive]
        requests.append(
            AssetRequest(
                id=f"s{scene.id}-{primitive}",
                name=PRIMITIVE_NAME[primitive],
                description=(
                    f"Recurso de apoyo para la escena {scene.id}: "
                    f"{name_hint} ({english})"
                )[:280],
                category=primitive,
                keywords=tags,
                type=AssetType.VIDEO,
                scene_id=scene.id,
                position=AssetPosition.RIGHT,
                size=0.5,
                duration_sec=min(4.0, max(2.0, scene.duration_sec / 3)),
                animation="none",
                priority=4 if scene.template.value in {"climax", "development"} else 3,
            )
        )

    LOGGER.info("Solicitudes de assets construidas: %d", len(requests))
    return AssetRequestBatch(requests=requests)
