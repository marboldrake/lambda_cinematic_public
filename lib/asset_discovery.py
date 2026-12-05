"""Descubre qué recursos visuales necesita cada escena del guion.

Dos modos, sin depender de la red:

1. **Determinista** (por defecto y en modo offline): mapea conceptos del texto a
   primitivas 2.5D (``pulse``, ``fall``, ``flow``, ``reveal``) y a overlays del
   catálogo local (IA, marcas, finanzas).
2. **Con Gemini** (``ASSET_DISCOVERY_AI=true``): pide conceptos visuales por
   escena y los valida; si la respuesta es incompleta se cae al modo
   determinista. Nunca ejecuta código generado por el modelo: solo elige entre
   componentes conocidos.

El resultado se cachea por contenido del guion para no repetir llamadas de IA.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Final

try:  # Ejecución como módulo: python -m src.main
    from src.models import VideoScript
except ModuleNotFoundError:  # Ejecución directa: python src/main.py
    from models import VideoScript  # type: ignore[no-redef]  # noqa: F401

from lib.procedural_assets import GeneratedAsset, generate_asset

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

#: Palabras clave (normalizadas) que activan cada primitiva.
PRIMITIVE_KEYWORDS: Final[dict[str, tuple[str, ...]]] = {
    "pulse": (
        "pulmon", "pulmones", "respira", "respiracion", "aire", "oxigeno",
        "corazon", "late", "latido", "infla", "expande", "contrae", "celula",
    ),
    "fall": (
        "gravedad", "cae", "caer", "caida", "manzana", "newton", "atrae",
        "orbita", "meteoro", "asteroide", "cometa", "desploma",
    ),
    "flow": (
        "procesador", "chip", "datos", "circuito", "electric", "energia",
        "corriente", "flujo", "sangre", "vasos", "internet", "senal", "red",
    ),
    "reveal": (
        "porcentaje", "datos", "estadistica", "crecio", "aumento", "grafico",
        "mapa", "ruta", "imperio", "calzada", "historia", "anos", "millones",
    ),
}

#: Overlays del catálogo que encajan con conceptos frecuentes.
OVERLAY_KEYWORDS: Final[dict[str, tuple[str, ...]]] = {
    "dinero": ("dinero", "moneda", "euro", "dolar", "oro", "bitcoin", "banco", "inversion", "economia"),
    "tecnologia": ("tecnologia", "chip", "robot", "internet", "software", "algoritmo"),
    "ia": ("inteligencia artificial", "ia", "modelo", "algoritmo", "gpu"),
}

#: Catálogo de componentes visuales permitidos (nunca JavaScript libre).
ALLOWED_ANIMATIONS: Final[tuple[str, ...]] = (
    "inflate_object",
    "falling_object",
    "particle_flow",
    "diagram_reveal",
)

DEFAULT_ANCHOR: Final[str] = "left"
#: Segundos desde el inicio de la escena en los que arranca la animación.
ANIMATION_START_SEC: Final[float] = 0.35
#: Duración máxima de una animación explicativa dentro de la escena.
ANIMATION_MAX_SEC: Final[float] = 4.0


@dataclass
class SceneAssets:
    """Recursos visuales elegidos para una escena."""

    scene_id: int
    concept: str = ""
    primitive: str | None = None
    animation: GeneratedAsset | None = None
    overlays: list[str] = field(default_factory=list)
    rationale: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Devuelve la ficha como diccionario serializable."""
        payload = asdict(self)
        payload["animation"] = self.animation.to_dict() if self.animation else None
        return payload


@dataclass
class DiscoveryPlan:
    """Plan visual de todo el vídeo."""

    scenes: list[SceneAssets]
    source: str = "heuristica"

    def scene(self, scene_id: int) -> SceneAssets | None:
        """Devuelve los recursos de una escena.

        Args:
            scene_id: Identificador de escena.

        Returns:
            Los recursos o ``None``.
        """
        for item in self.scenes:
            if item.scene_id == scene_id:
                return item
        return None

    def to_dict(self) -> dict[str, Any]:
        """Devuelve el plan completo como diccionario."""
        return {"source": self.source, "scenes": [item.to_dict() for item in self.scenes]}


def _normalize(text: str) -> str:
    """Pasa el texto a minúsculas sin acentos.

    Args:
        text: Texto original.

    Returns:
        Texto normalizado.
    """
    decomposed = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9 ]+", " ", plain)


def detect_primitive(text: str) -> tuple[str | None, str]:
    """Elige la primitiva 2.5D más adecuada para un texto.

    Args:
        text: Narración de la escena.

    Returns:
        ``(primitiva, motivo)``; ``(None, motivo)`` si no hay coincidencia.
    """
    normalized = _normalize(text)
    scores: dict[str, int] = {}
    for kind, words in PRIMITIVE_KEYWORDS.items():
        hits = [word for word in words if word in normalized]
        if hits:
            scores[kind] = len(hits)
    if not scores:
        return None, "sin conceptos visuales claros"
    best = max(scores, key=lambda kind: (scores[kind], -list(PRIMITIVE_KEYWORDS).index(kind)))
    matched = [word for word in PRIMITIVE_KEYWORDS[best] if word in normalized]
    return best, f"coincidencias: {', '.join(matched[:4])}"


def detect_overlays(text: str, catalog: dict[str, Any]) -> list[str]:
    """Busca overlays del catálogo que encajen con la narración.

    Args:
        text: Narración de la escena.
        catalog: Catálogo de assets cargado.

    Returns:
        Lista de identificadores de overlay (máximo 2).
    """
    normalized = _normalize(text)
    overlays: dict[str, Any] = catalog.get("overlays", {}) or {}
    chosen: list[str] = []

    for group, words in OVERLAY_KEYWORDS.items():
        if not any(word in normalized for word in words):
            continue
        for overlay_id in sorted(overlays):
            if overlay_id.startswith(f"{group}/") or group in overlay_id:
                chosen.append(overlay_id)
                break
        if len(chosen) >= 2:
            break
    return chosen[:2]


def _plan_from_keywords(
    script: VideoScript, catalog: dict[str, Any], animations_dir: Path
) -> DiscoveryPlan:
    """Construye el plan sin IA.

    Args:
        script: Guion del vídeo.
        catalog: Catálogo de assets.
        animations_dir: Carpeta donde generar las hojas de sprites.

    Returns:
        El plan visual.
    """
    scenes: list[SceneAssets] = []
    generated: dict[str, GeneratedAsset] = {}

    for scene in script.scenes:
        primitive, reason = detect_primitive(scene.narration)
        overlays = detect_overlays(scene.narration, catalog)
        animation: GeneratedAsset | None = None
        if primitive:
            if primitive not in generated:
                generated[primitive] = generate_asset(primitive, animations_dir)
            animation = generated[primitive]
        scenes.append(
            SceneAssets(
                scene_id=scene.id,
                concept=scene.narration[:80],
                primitive=primitive,
                animation=animation,
                overlays=overlays,
                rationale=reason,
            )
        )
    return DiscoveryPlan(scenes=scenes, source="heuristica")


def _plan_with_ai(
    script: VideoScript, catalog: dict[str, Any], animations_dir: Path
) -> DiscoveryPlan | None:
    """Pide a Gemini conceptos visuales por escena.

    La respuesta se valida: solo se aceptan animaciones del catálogo permitido y
    overlays existentes. Si algo falla se devuelve ``None`` y el pipeline usa la
    heurística.

    Args:
        script: Guion del vídeo.
        catalog: Catálogo de assets.
        animations_dir: Carpeta de animaciones generadas.

    Returns:
        El plan o ``None`` si no se pudo obtener.
    """
    try:
        from google import genai  # noqa: PLC0415
        from google.genai import types  # noqa: PLC0415
    except ModuleNotFoundError:
        LOGGER.warning("google-genai no está instalado; descubrimiento heurístico")
        return None

    import os  # noqa: PLC0415

    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        LOGGER.info("Sin GEMINI_API_KEY; descubrimiento heurístico")
        return None

    overlays = sorted(catalog.get("overlays") or {})[:60]
    prompt = (
        "Eres director de arte de un canal de divulgación. Para cada escena decide "
        "si conviene una animación explicativa y cuál, y si conviene un overlay.\n"
        f"Animaciones permitidas: {', '.join(ALLOWED_ANIMATIONS)}\n"
        f"Overlays disponibles: {', '.join(overlays)}\n"
        "Devuelve un JSON con esta forma: "
        '{"scenes": [{"id": 1, "animation": "inflate_object|falling_object|particle_flow|diagram_reveal|none", '
        '"overlay": "id o none", "reason": "texto corto"}]}'
    )
    escenas = "\n".join(f"- Escena {s.id}: {s.narration}" for s in script.scenes)

    try:
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=(os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash"),
            contents=f"{prompt}\n\nESCENAS:\n{escenas}",
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )
        payload = json.loads((response.text or "").strip() or "{}")
    except Exception as exc:  # noqa: BLE001 - nunca debe romper el vídeo
        LOGGER.warning("Descubrimiento con IA falló (%s); se usa la heurística", exc)
        return None

    by_animation = {item.animation: item for item in _all_animations(animations_dir)}
    scenes: list[SceneAssets] = []
    raw_scenes = payload.get("scenes") if isinstance(payload, dict) else None
    if not isinstance(raw_scenes, list):
        return None

    for item in raw_scenes:
        if not isinstance(item, dict):
            continue
        scene_id = int(item.get("id") or 0)
        animation_name = str(item.get("animation") or "none")
        overlay_id = str(item.get("overlay") or "none")
        animation = by_animation.get(animation_name)
        overlays = [overlay_id] if overlay_id in (catalog.get("overlays") or {}) else []
        scenes.append(
            SceneAssets(
                scene_id=scene_id,
                primitive=animation.kind if animation else None,
                animation=animation,
                overlays=overlays,
                rationale=str(item.get("reason") or "elegido por Gemini")[:120],
            )
        )

    if not scenes:
        return None
    LOGGER.info("Descubrimiento de assets con Gemini: %d escenas", len(scenes))
    return DiscoveryPlan(scenes=scenes, source="gemini")


def _all_animations(animations_dir: Path) -> list[GeneratedAsset]:
    """Genera las cuatro primitivas para poder elegir cualquiera.

    Args:
        animations_dir: Carpeta de animaciones.

    Returns:
        Lista de animaciones disponibles.
    """
    kinds = ["pulse", "fall", "flow", "reveal"]
    return [generate_asset(kind, animations_dir) for kind in kinds]


def discover_assets(
    script: VideoScript,
    catalog: dict[str, Any],
    animations_dir: Path,
    *,
    use_ai: bool | None = None,
    cache_dir: Path | None = None,
) -> DiscoveryPlan:
    """Calcula el plan de recursos visuales de un vídeo.

    Args:
        script: Guion del vídeo.
        catalog: Catálogo de assets.
        animations_dir: Carpeta para las hojas de sprites.
        use_ai: Forzar (``True``) o prohibir (``False``) el uso de Gemini. Por
            defecto se activa con ``ASSET_DISCOVERY_AI=true``.
        cache_dir: Carpeta de caché; si se indica, se reutiliza el plan para el
            mismo guion.

    Returns:
        El plan visual del vídeo.
    """
    import os  # noqa: PLC0415

    if use_ai is None:
        use_ai = (os.environ.get("ASSET_DISCOVERY_AI") or "").strip().lower() in {"1", "true", "yes", "on"}

    fingerprint = hashlib.sha256(
        json.dumps(
            {"title": script.title, "scenes": [s.narration for s in script.scenes]},
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()[:16]

    if cache_dir is not None:
        cache_path = Path(cache_dir) / f"discovery_{fingerprint}.json"
        if cache_path.is_file():
            try:
                payload = json.loads(cache_path.read_text(encoding="utf-8"))
                scenes = []
                for item in payload.get("scenes", []):
                    animation_payload = item.get("animation")
                    animation = GeneratedAsset(**animation_payload) if animation_payload else None
                    scenes.append(
                        SceneAssets(
                            scene_id=int(item["scene_id"]),
                            concept=str(item.get("concept", "")),
                            primitive=item.get("primitive"),
                            animation=animation,
                            overlays=list(item.get("overlays") or []),
                            rationale=str(item.get("rationale", "")),
                        )
                    )
                LOGGER.info("Plan visual reutilizado desde caché (%s)", cache_path.name)
                return DiscoveryPlan(scenes=scenes, source=str(payload.get("source", "cache")))
            except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
                LOGGER.warning("Caché de descubrimiento ilegible (%s); se recalcula", exc)

    plan = _plan_with_ai(script, catalog, animations_dir) if use_ai else None
    if plan is None:
        plan = _plan_from_keywords(script, catalog, animations_dir)

    if cache_dir is not None:
        cache_path = Path(cache_dir) / f"discovery_{fingerprint}.json"
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(
            json.dumps(plan.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    LOGGER.info(
        "Plan visual: %d escenas con animación de %d (fuente: %s)",
        sum(1 for scene in plan.scenes if scene.animation),
        len(plan.scenes),
        plan.source,
    )
    return plan
