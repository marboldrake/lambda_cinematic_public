"""Construye solicitudes de assets a partir del guion y su plan visual.

Sin llamar a Gemini: usa el concepto detectado para cada escena y lo traduce a
términos de búsqueda en inglés (Coverr es un banco de vídeo en inglés). Cuando
Gemini genera su propia lista, esta función sirve de respaldo.
"""

from __future__ import annotations

import json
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


def build_requests_with_ai(
    script: VideoScript,
    discovery: object,
    *,
    model: str | None = None,
) -> AssetRequestBatch | None:
    """Pide a Gemini la lista de recursos que necesita cada escena.

    La respuesta se valida con Pydantic: si el modelo devuelve algo inválido o
    demasiado largo, se descarta y el pipeline usa la heurística.

    Args:
        script: Guion del vídeo.
        discovery: Plan visual (solo como contexto de qué escena ya tiene algo).
        model: Modelo a usar; por defecto ``GEMINI_MODEL`` o ``gemini-3.5-flash``.

    Returns:
        El lote validado o ``None`` si no hay clave o la respuesta no sirve.
    """
    import os  # noqa: PLC0415

    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key:
        return None
    try:
        from google import genai  # noqa: PLC0415
        from google.genai import types  # noqa: PLC0415
    except ModuleNotFoundError:
        LOGGER.warning("google-genai no está instalado; solicitudes heurísticas")
        return None

    escenas = "\n".join(
        f"- Escena {scene.id} ({scene.template.value}, {scene.duration_sec:.1f}s): {scene.narration}"
        for scene in script.scenes
    )
    prompt = (
        "Eres director de arte de un canal educativo. Para cada escena decide qué "
        "recurso visual EXTERNO (vídeo de banco) ayudaría a explicar mejor la idea.\n"
        "Reglas: solo recursos que aporten valor; máximo 1 por escena y como mucho 4 "
        "en total; las palabras clave deben ir en INGLÉS (el banco es angloparlante); "
        "la posición siempre 'right'; el tipo siempre 'video'.\n"
        f"Vídeo: {script.title}\n{escenas}\n"
        "Devuelve entre 1 y 4 peticiones. Si una escena no necesita recurso, no la incluyas."
    )

    try:
        client = genai.Client(api_key=key)
        response = client.models.generate_content(
            model=model or (os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash"),
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=AssetRequestBatch,
            ),
        )
        raw = json.loads((response.text or "").strip() or "{}")
        batch = AssetRequestBatch.model_validate(raw)
    except Exception as exc:  # noqa: BLE001 - nunca debe romper el vídeo
        LOGGER.warning("Gemini no devolvió solicitudes válidas (%s); se usa la heurística", exc)
        return None

    if not batch.requests:
        return None
    LOGGER.info("Gemini propuso %d solicitudes de assets", len(batch.requests))
    return batch
