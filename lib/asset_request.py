"""Modelos de las solicitudes de assets que produce Gemini.

Cada petición describe **qué** recurso hace falta y **dónde** se va a usar, pero
no elige archivos concretos: eso lo resuelve ``lib/asset_resolver.py`` primero en
la biblioteca privada y después en Coverr.

Las restricciones del modelo evitan que el LLM pida cosas inútiles o
imposibles: máximo 6 palabras clave, tamaños entre el 5 % y el 90 % del ancho,
prioridad 1-5 y posiciones de la composición (izquierda, centro, derecha).
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, field_validator


class AssetType(str, Enum):
    """Tipos de recurso que entiende el renderizador."""

    VIDEO = "video"
    ILLUSTRATION = "illustration"
    ICON = "icon"
    ANIMATION = "animation"
    PARTICLE = "particle"
    PHOTO = "photo"


class AssetPosition(str, Enum):
    """Zona de la composición donde se coloca el recurso."""

    LEFT = "left"
    CENTER = "center"
    RIGHT = "right"


class AssetRequest(BaseModel):
    """Una petición concreta de recurso visual."""

    id: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=3, max_length=80)
    description: str = Field(min_length=8, max_length=280)
    category: str = Field(default="general", max_length=40)
    keywords: list[str] = Field(default_factory=list, max_length=6)
    type: AssetType = AssetType.VIDEO
    scene_id: int = Field(ge=1, le=99)
    position: AssetPosition = AssetPosition.RIGHT
    size: float = Field(default=0.42, ge=0.05, le=0.9)
    duration_sec: float = Field(default=3.0, ge=0.5, le=30.0)
    animation: str | None = Field(default=None, max_length=40)
    priority: int = Field(default=3, ge=1, le=5)

    @field_validator("keywords")
    @classmethod
    def _clean_keywords(cls, values: list[str]) -> list[str]:
        """Normaliza y deduplica las palabras clave."""
        seen: list[str] = []
        for value in values:
            clean = " ".join(str(value).split()).lower()[:40]
            if clean and clean not in seen:
                seen.append(clean)
        return seen[:6]

    @field_validator("animation")
    @classmethod
    def _allowed_animation(cls, value: str | None) -> str | None:
        """Restringe la animación a las que existen en el renderizador."""
        if value is None:
            return None
        allowed = {
            "inflate_object",
            "falling_object",
            "particle_flow",
            "diagram_reveal",
            "ken_burns",
            "slide_in",
            "none",
        }
        clean = value.strip().lower()
        return clean if clean in allowed else "none"

    @property
    def search_terms(self) -> str:
        """Consulta de búsqueda para el proveedor externo.

        Se usan solo las palabras clave (en inglés) porque el nombre está en
        español y ensucia la búsqueda en un banco angloparlante.
        """
        if self.keywords:
            return " ".join(self.keywords)[:120]
        return self.name[:120]


class AssetRequestBatch(BaseModel):
    """Conjunto de peticiones de un vídeo."""

    requests: list[AssetRequest] = Field(default_factory=list, max_length=24)

    @field_validator("requests")
    @classmethod
    def _sort_by_priority(
        cls, values: list[AssetRequest]
    ) -> list[AssetRequest]:
        """Ordena por prioridad y limita duplicados por escena."""
        ordered = sorted(values, key=lambda item: (-item.priority, item.id))
        seen: set[tuple[int, str]] = set()
        unique: list[AssetRequest] = []
        for item in ordered:
            key = (item.scene_id, item.name.lower())
            if key in seen:
                continue
            seen.add(key)
            unique.append(item)
        return unique

    def by_scene(self) -> dict[int, list[AssetRequest]]:
        """Agrupa las peticiones por escena."""
        grouped: dict[int, list[AssetRequest]] = {}
        for item in self.requests:
            grouped.setdefault(item.scene_id, []).append(item)
        return grouped
