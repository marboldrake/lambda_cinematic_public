"""Efectos de sonido sincronizados con los eventos visuales.

El motor no elige sonidos al azar: parte de tres fuentes y las ordena por
importancia.

1. Los ``sfx_cues`` que escribió Gemini en el guion (máxima prioridad).
2. Los eventos del plan visual: aparición de una animación, aparición de un
   overlay, cambios de escena y clímax.
3. Reserva: un golpe en el clímax y una campana en el cierre si no hay nada.

Reglas de mezcla: nunca más de ``MAX_TOTAL`` efectos por vídeo, ninguno por
debajo de ``MIN_SEPARATION_SEC`` de otro para no saturar, ganancia menor en
transiciones que en impactos y rotación de archivos para no repetir el mismo
sonido seguido.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from typing import Any, Final

try:  # Ejecución como módulo: python -m src.main
    from src.models import VideoScript
    from src.timeline import Timeline
except ModuleNotFoundError:  # Ejecución directa: python src/main.py
    from models import VideoScript  # type: ignore[no-redef]  # noqa: F401
    from timeline import Timeline  # type: ignore[no-redef]  # noqa: F401

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

#: Máximo de efectos por vídeo (más cansa y tapa la voz).
MAX_TOTAL: Final[int] = 10
#: Separación mínima entre dos efectos, en segundos.
MIN_SEPARATION_SEC: Final[float] = 0.35
#: Ganancia máxima de un efecto (1.0 = sin cambios; la voz manda).
MAX_GAIN: Final[float] = 0.9
#: Ganancia de las transiciones y apariciones suaves.
SOFT_GAIN: Final[float] = 0.45

#: Preferencias por tipo de evento: subcadenas del id del catálogo.
EVENT_PREFERENCES: Final[dict[str, tuple[str, ...]]] = {
    "impact": ("trailer_epic_impact", "cool_impact", "cinematic-impact", "impact"),
    "whoosh": ("air_woosh", "whoosh_fast_transition", "transition_swoosh", "swoosh"),
    "pop": ("bubble_pop", "pop_up", "hard_pop", "boing", "arcade_video_game_pop"),
    "reveal": ("bell_notification", "musical_reveal", "confirmation_tone", "positive_notification"),
    "tech": ("technology_notification", "high_tech_bleep", "sci_fi_power", "robot"),
}

#: Eventos permitidos (nunca se inventan sonidos fuera del catálogo).
EVENT_GAINS: Final[dict[str, float]] = {
    "impact": 0.85,
    "reveal": 0.6,
    "pop": 0.5,
    "whoosh": SOFT_GAIN,
    "tech": 0.55,
}


@dataclass
class SfxItem:
    """Un efecto colocado en el tiempo del vídeo."""

    asset: str
    at_sec: float
    duration_sec: float | None
    gain: float
    reason: str

    def to_dict(self) -> dict[str, object]:
        """Devuelve el efecto como diccionario."""
        return asdict(self)


def _catalog_sfx(catalog: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Devuelve el bloque de efectos del catálogo."""
    sfx = catalog.get("sfx")
    return sfx if isinstance(sfx, dict) else {}


def _pick(catalog: dict[str, Any], event: str, used: dict[str, int]) -> str | None:
    """Elige el efecto menos usado que encaje con el evento.

    Args:
        catalog: Catálogo de assets.
        event: Tipo de evento (``impact``, ``whoosh``, ``pop``, ``reveal``, ``tech``).
        used: Contador de uso por id, se actualiza.

    Returns:
        Identificador del efecto o ``None`` si no hay candidatos.
    """
    preferences = EVENT_PREFERENCES.get(event, ())
    sfx = _catalog_sfx(catalog)
    candidates: list[str] = []
    for needle in preferences:
        for cue_id in sfx:
            if needle in cue_id and cue_id not in candidates:
                candidates.append(cue_id)
    if not candidates:
        return None
    candidates.sort(key=lambda cue_id: (used.get(cue_id, 0), cue_id))
    chosen = candidates[0]
    used[chosen] = used.get(chosen, 0) + 1
    return chosen


def _too_close(second: float, existing: list[float]) -> bool:
    """Indica si un instante está demasiado cerca de otro efecto.

    Args:
        second: Instante candidato.
        existing: Instantes ya colocados.

    Returns:
        ``True`` si hay que descartarlo.
    """
    return any(abs(second - value) < MIN_SEPARATION_SEC for value in existing)


def plan_sfx(
    script: VideoScript,
    timeline: Timeline,
    catalog: dict[str, Any],
    *,
    animations: dict[int, float] | None = None,
    overlays: dict[int, list[str]] | None = None,
    max_total: int = MAX_TOTAL,
) -> list[SfxItem]:
    """Construye la lista de efectos del vídeo.

    Args:
        script: Guion del vídeo.
        timeline: Línea temporal con las duraciones reales.
        catalog: Catálogo de assets.
        animations: ``{scene_id: segundo_de_inicio}`` de las animaciones.
        overlays: ``{scene_id: [ids]}`` de overlays que aparecen.
        max_total: Tope de efectos.

    Returns:
        Efectos ordenados por tiempo.
    """
    sfx = _catalog_sfx(catalog)
    if not sfx:
        LOGGER.warning("El catálogo no tiene efectos; no se planifica ninguno")
        return []

    used: dict[str, int] = {}
    items: list[SfxItem] = []
    placed: list[float] = []

    def add(event: str, at_sec: float, reason: str, *, gain: float | None = None) -> bool:
        if len(items) >= max_total:
            return False
        if _too_close(at_sec, placed):
            return False
        asset = _pick(catalog, event, used)
        if asset is None:
            LOGGER.debug("Sin efecto del tipo %s en el catálogo", event)
            return False
        items.append(
            SfxItem(
                asset=asset,
                at_sec=round(max(0.0, at_sec), 3),
                duration_sec=None,
                gain=round(min(gain if gain is not None else EVENT_GAINS.get(event, 0.5), MAX_GAIN), 3),
                reason=reason,
            )
        )
        placed.append(at_sec)
        return True

    # 1. Cues del guion (Gemini manda).
    for scene in script.scenes:
        span = timeline.span_for(scene.id)
        for cue in scene.sfx_cues:
            at_sec = span.start_sec + cue.at_sec
            if len(items) >= max_total or _too_close(at_sec, placed):
                continue
            items.append(
                SfxItem(
                    asset=cue.asset,
                    at_sec=round(at_sec, 3),
                    duration_sec=cue.duration_sec,
                    gain=round(min(cue.gain, MAX_GAIN), 3),
                    reason="cue del guion",
                )
            )
            placed.append(at_sec)

    animation_times = animations or {}
    overlay_map = overlays or {}

    # 2. Eventos visuales.
    for scene in script.scenes:
        span = timeline.span_for(scene.id)
        if scene.id in animation_times:
            add("pop", span.start_sec + animation_times[scene.id], f"aparición de animación (escena {scene.id})")
        if overlay_map.get(scene.id):
            add("tech", span.start_sec + 0.15, f"overlay en escena {scene.id}")

    # 3. Transiciones entre escenas (suaves, una de cada dos para no cansar).
    for index, scene in enumerate(script.scenes):
        if index == 0 or index % 2 != 0:
            continue
        span = timeline.span_for(scene.id)
        add("whoosh", span.start_sec + 0.05, f"transición a escena {scene.id}")

    # 4. Reserva: golpe en el clímax y campana en el cierre.
    climax = next(
        (span for span, scene in zip(timeline.spans, script.scenes, strict=False)
         if scene.template.value == "climax"),
        None,
    )
    if climax is not None and not any(
        climax.start_sec <= item.at_sec < climax.end_sec for item in items
    ):
        add("impact", climax.start_sec + 0.2, "golpe de clímax")

    close_span = timeline.spans[-1] if timeline.spans else None
    if close_span is not None and not any(
        close_span.start_sec <= item.at_sec < close_span.end_sec for item in items
    ):
        add("reveal", close_span.start_sec + 0.6, "cierre")

    items.sort(key=lambda item: item.at_sec)
    LOGGER.info(
        "Efectos planificados: %d (%s)",
        len(items),
        ", ".join(f"{item.reason}@{item.at_sec:.2f}s" for item in items[:4]),
    )
    return items
