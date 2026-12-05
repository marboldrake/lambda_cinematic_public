"""Esquemas de validación del guion de un Short.

Este módulo es la única fuente de verdad sobre la forma que debe tener la salida
del LLM. Todo lo que devuelve Gemini se valida aquí antes de tocar el render o
la subida a YouTube: si el JSON no cumple estas reglas, el agente reintenta.

Las reglas de negocio viven en ``VideoScript``:

* Estructura narrativa fija: ``hook`` -> ``context`` -> ... -> ``climax`` ->
  ``close``. La segunda escena es siempre ``context`` y la última ``close``.
* Hay al menos 3 emociones distintas y 3 movimientos de cámara distintos.
* No hay dos movimientos de cámara iguales consecutivos.
* Cada escena nombra assets reales del catálogo (fondo y pose del personaje) y
  puede llevar hasta 3 efectos de sonido con su instante de entrada.
* El vídeo lleva una especificación musical que el generador local convierte en
  un ``.wav``.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

#: Límites del formato. Se exportan para que el prompt y los tests no los repitan.
MAX_TITLE_LEN: Final[int] = 70
MIN_SCENES: Final[int] = 5
MAX_SCENES: Final[int] = 12
MAX_SCENE_SEC: Final[float] = 20.0
MIN_DISTINCT_EMOTIONS: Final[int] = 3
MIN_DISTINCT_CAMERA_MOVES: Final[int] = 3
#: Plantillas distintas que debe usar un guion para que el vídeo tenga variedad.
MIN_DISTINCT_TEMPLATES: Final[int] = 5
#: Fondos distintos por vídeo (el vídeo no puede quedarse en un solo escenario).
MIN_DISTINCT_BACKGROUNDS: Final[int] = 2
#: Poses distintas del personaje por vídeo.
MIN_DISTINCT_POSES: Final[int] = 3
#: Efectos de sonido totales por vídeo: al menos 2, como mucho 6.
MIN_SFX_CUES: Final[int] = 2
MAX_SFX_CUES: Final[int] = 6
#: Overlays estáticos (IA, marcas, finanzas) por escena.
MAX_OVERLAYS: Final[int] = 2


class CameraMove(StrEnum):
    """Movimiento de cámara que aplica la escena de Three.js."""

    DOLLY_IN = "dolly_in"
    PAN_LEFT = "pan_left"
    PAN_RIGHT = "pan_right"
    SHAKE = "shake"
    STATIC = "static"
    ZOOM_OUT = "zoom_out"


class CharacterEmotion(StrEnum):
    """Emoción del personaje, usada para el tono de la narración."""

    NEUTRAL = "neutral"
    SURPRISED = "surprised"
    ANGRY = "angry"
    HAPPY = "happy"
    THINKING = "thinking"


class BackgroundVariant(StrEnum):
    """Fondo procedural de respaldo cuando no hay asset de imagen."""

    GRID = "grid"
    GRADIENT = "gradient"
    PARTICLES = "particles"
    CITYSCAPE = "cityscape"


class Template(StrEnum):
    """Papel narrativo de la escena dentro del Short."""

    HOOK = "hook"
    CONTEXT = "context"
    DEVELOPMENT = "development"
    CLIMAX = "climax"
    CLOSE = "close"


class SfxCue(BaseModel):
    """Un efecto de sonido del catálogo colocado en un instante de la escena."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    asset: str = Field(
        min_length=3,
        description="Identificador del efecto en el catálogo (p. ej. 'nature/mixkit_thunder_2405').",
    )
    at_sec: float = Field(
        ge=0.0,
        le=MAX_SCENE_SEC,
        description="Segundo, dentro de la escena, en el que entra el efecto.",
    )
    duration_sec: float | None = Field(
        default=None,
        gt=0.0,
        le=MAX_SCENE_SEC,
        description="Recorte del efecto en segundos; None usa el archivo completo.",
    )
    gain: float = Field(
        default=0.9,
        ge=0.05,
        le=1.5,
        description="Volumen relativo del efecto (1.0 = sin cambios).",
    )


class MusicGenre(StrEnum):
    """Familia musical que elige Gemini según la historia."""

    CINEMATIC = "cinematic"
    ELECTRONIC = "electronic"
    AMBIENT = "ambient"
    MYSTERY = "mystery"
    CORPORATE = "corporate"
    TRAP = "trap"


class MusicScale(StrEnum):
    """Escala (o modo) sobre la que se construye la armonía."""

    MINOR = "minor"
    MAJOR = "major"
    DORIAN = "dorian"
    PHRYGIAN = "phrygian"
    LYDIAN = "lydian"
    MIXOLYDIAN = "mixolydian"


class MusicKey(StrEnum):
    """Tónica de la composición."""

    C = "C"
    C_SHARP = "C#"
    D = "D"
    D_SHARP = "D#"
    E = "E"
    F = "F"
    F_SHARP = "F#"
    G = "G"
    G_SHARP = "G#"
    A = "A"
    A_SHARP = "A#"
    B = "B"


class ChordVoicing(StrEnum):
    """Cómo se construyen los acordes."""

    TRIADS = "triads"
    SEVENTHS = "sevenths"
    POWER = "power"


class PercussionStyle(StrEnum):
    """Patrón rítmico de la batería."""

    CINEMATIC = "cinematic"
    ELECTRONIC = "electronic"
    SPARSE = "sparse"
    FOUR_ON_FLOOR = "four_on_floor"
    NONE = "none"


class BassStyle(StrEnum):
    """Timbre del bajo."""

    SUB = "sub"
    PLUCK = "pluck"
    SAW = "saw"
    NONE = "none"


class LeadInstrument(StrEnum):
    """Instrumento que lleva la melodía."""

    BELL = "bell"
    FLUTE = "flute"
    SYNTH = "synth"
    PIANO = "piano"
    NONE = "none"


class PadStyle(StrEnum):
    """Textura de fondo sostenida."""

    WARM = "warm"
    DARK = "dark"
    BRIGHT = "bright"
    NONE = "none"


class MusicEnding(StrEnum):
    """Cómo termina la música."""

    RESOLVE = "resolve"
    CUT = "cut"
    RISER = "riser"


class PhaseEnergy(BaseModel):
    """Energía musical objetivo de cada fase de la historia."""

    model_config = ConfigDict(extra="forbid")

    hook: float = Field(default=0.5, ge=0.0, le=1.0)
    context: float = Field(default=0.4, ge=0.0, le=1.0)
    development: float = Field(default=0.55, ge=0.0, le=1.0)
    climax: float = Field(default=0.95, ge=0.0, le=1.0)
    close: float = Field(default=0.35, ge=0.0, le=1.0)

    def for_template(self, template: str) -> float:
        """Devuelve la energía objetivo de una plantilla de escena.

        Args:
            template: ``hook``, ``context``, ``development``, ``climax`` o ``close``.

        Returns:
            La energía en ``[0, 1]``.
        """
        return {
            "hook": self.hook,
            "context": self.context,
            "development": self.development,
            "climax": self.climax,
            "close": self.close,
        }.get(template, self.development)


class MusicSpec(BaseModel):
    """Dirección musical del vídeo, escrita por Gemini y ejecutada en local.

    El motor (``src/music_engine.py``) construye armonía, melodía, ritmo e
    instrumentación a partir de estos campos; ``phase_energy`` indica cómo debe
    evolucionar la energía en cada fase de la historia.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    genre: MusicGenre = Field(description="Familia musical principal.")
    emotion: str = Field(min_length=1, description="Emoción dominante, 1-3 palabras.")
    atmosphere: str = Field(min_length=1, description="Atmósfera deseada, 1-4 palabras.")
    bpm: int = Field(default=108, ge=60, le=190)
    key_root: MusicKey = Field(default=MusicKey.D, description="Tónica.")
    scale: MusicScale = Field(default=MusicScale.MINOR, description="Escala o modo.")
    progression: list[int] = Field(
        default_factory=lambda: [0, 5, 3, 4],
        min_length=2,
        max_length=8,
        description="Grados de la escala para la progresión (0 = tónica).",
    )
    chords: ChordVoicing = Field(default=ChordVoicing.TRIADS)
    percussion: PercussionStyle = Field(default=PercussionStyle.CINEMATIC)
    bass_style: BassStyle = Field(default=BassStyle.SUB)
    lead: LeadInstrument = Field(default=LeadInstrument.BELL)
    pad: PadStyle = Field(default=PadStyle.WARM)
    melody_density: float = Field(default=0.4, ge=0.0, le=1.0)
    harmonic_rhythm_bars: int = Field(default=2, ge=1, le=4)
    energy: float = Field(default=0.6, ge=0.0, le=1.0)
    tension: float = Field(default=0.6, ge=0.0, le=1.0)
    brightness: float = Field(default=0.4, ge=0.0, le=1.0)
    impact_positions: list[float] = Field(
        default_factory=list,
        max_length=6,
        description="Posiciones relativas (0-1) de los golpes musicales.",
    )
    phase_energy: PhaseEnergy = Field(default_factory=PhaseEnergy)
    ending: MusicEnding = Field(default=MusicEnding.RESOLVE)
    variation_seed: int = Field(default=7, ge=0, le=999_999)

    @field_validator("progression")
    @classmethod
    def _validate_progression(cls, value: list[int]) -> list[int]:
        """Comprueba que los grados son válidos y no repiten consecutivos.

        Args:
            value: Grados de la escala.

        Returns:
            La lista validada.

        Raises:
            ValueError: Si algún grado está fuera de 0..6 o se repite seguido.
        """
        if any(not 0 <= degree <= 6 for degree in value):
            raise ValueError("progression debe contener grados entre 0 y 6")
        for previous, current in zip(value, value[1:], strict=False):
            if previous == current:
                raise ValueError("progression no puede repetir el mismo grado seguido")
        return value

    @field_validator("impact_positions")
    @classmethod
    def _validate_impacts(cls, value: list[float]) -> list[float]:
        """Comprueba que los impactos son posiciones relativas ordenadas.

        Args:
            value: Posiciones relativas.

        Returns:
            La lista validada.

        Raises:
            ValueError: Si alguna posición está fuera de 0..1.
        """
        if any(not 0.0 <= position <= 1.0 for position in value):
            raise ValueError("impact_positions debe ir de 0.0 a 1.0")
        return sorted(value)


class Scene(BaseModel):
    """Una escena del Short: narración, assets, cámara y efectos."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: int = Field(
        ge=1,
        description="Número de escena, empezando en 1.",
    )
    template: Template = Field(
        description="Papel narrativo: hook, context, development, climax o close.",
    )
    duration_sec: float = Field(
        gt=0.0,
        le=MAX_SCENE_SEC,
        description="Duración objetivo de la escena en segundos.",
    )
    narration: str = Field(
        min_length=1,
        description="Texto que se narra en la escena (español neutro).",
    )
    character_emotion: CharacterEmotion = Field(
        description="Emoción del personaje durante la escena.",
    )
    character_pose: str = Field(
        default="",
        description="Pose del personaje del catálogo (p. ej. 'explicativo').",
    )
    camera_move: CameraMove = Field(
        description="Movimiento de cámara de la escena.",
    )
    background_variant: BackgroundVariant = Field(
        default=BackgroundVariant.GRADIENT,
        description="Fondo procedural de respaldo si no hay imagen.",
    )
    background_asset: str = Field(
        default="",
        description="Identificador del fondo del catálogo (p. ej. 'nature/nature_3').",
    )
    overlays: list[str] = Field(
        default_factory=list,
        max_length=MAX_OVERLAYS,
        description="Overlays estáticos del catálogo que se superponen en la escena.",
    )
    sfx_cues: list[SfxCue] = Field(
        default_factory=list,
        max_length=3,
        description="Efectos de sonido situados dentro de la escena.",
    )

    @field_validator("overlays")
    @classmethod
    def _strip_overlays(cls, value: list[str]) -> list[str]:
        """Elimina overlays vacíos y duplicados.

        Args:
            value: Lista de identificadores.

        Returns:
            La lista limpia, manteniendo el orden.
        """
        seen: list[str] = []
        for item in value:
            cleaned = item.strip()
            if cleaned and cleaned not in seen:
                seen.append(cleaned)
        return seen


class VideoScript(BaseModel):
    """Guion completo de un Short, ya validado y listo para el pipeline."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(
        min_length=1,
        max_length=MAX_TITLE_LEN,
        description=f"Título del Short, máximo {MAX_TITLE_LEN} caracteres.",
    )
    description: str = Field(
        min_length=1,
        description="Descripción apta para YouTube (puede llevar emojis y hashtags).",
    )
    hook: str = Field(
        min_length=1,
        description="Frase de gancho; debe coincidir con la narración de la escena 1.",
    )
    character: str = Field(
        default="",
        description="Identificador del personaje del catálogo (p. ej. 'astronauta').",
    )
    scenes: list[Scene] = Field(
        min_length=MIN_SCENES,
        max_length=MAX_SCENES,
        description=f"Entre {MIN_SCENES} y {MAX_SCENES} escenas en orden.",
    )
    music: MusicSpec = Field(
        description="Especificación de la música de fondo generada en local.",
    )
    publish_at_utc: str = Field(
        default="",
        description=(
            "Fecha y hora de publicación elegidas por Gemini, ISO 8601 en UTC "
            "(p. ej. '2026-12-05T16:00:00Z'). Vacío = sin programación."
        ),
    )
    ideal_publish_time_utc: str = Field(
        min_length=1,
        description="Hora ideal de publicación en UTC, p. ej. '18:30' o '18:30 UTC'.",
    )
    ideal_publish_time_canarias: str = Field(
        min_length=1,
        description="La misma hora convertida a Canarias (UTC+0 o UTC+1 según estación).",
    )

    @field_validator("publish_at_utc")
    @classmethod
    def _validate_publish_at(cls, value: str) -> str:
        """Comprueba que la fecha de publicación es ISO 8601 con zona.

        Args:
            value: Cadena ISO 8601 (vacía para no programar).

        Returns:
            La cadena normalizada.

        Raises:
            ValueError: Si no se puede interpretar como fecha con zona horaria.
        """
        if not value:
            return ""
        normalized = value.replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError as exc:
            raise ValueError(
                f"publish_at_utc no es una fecha ISO 8601 válida: {value!r}"
            ) from exc
        if parsed.tzinfo is None:
            raise ValueError(
                f"publish_at_utc debe incluir zona horaria (sufijo Z): {value!r}"
            )
        return value

    @model_validator(mode="after")
    def _validate_narrative_rules(self) -> VideoScript:
        """Aplica las reglas de negocio que no se pueden expresar campo a campo.

        Returns:
            La propia instancia, ya validada.

        Raises:
            ValueError: Si se incumple alguna regla; el mensaje enumera todas las
                que fallan para que el reintento tenga contexto.
        """
        errors: list[str] = []

        if self.scenes[0].template is not Template.HOOK:
            errors.append(
                f"La primera escena debe ser de plantilla 'hook' y es "
                f"'{self.scenes[0].template.value}'."
            )

        if len(self.scenes) > 1 and self.scenes[1].template is not Template.CONTEXT:
            errors.append(
                f"La segunda escena debe ser de plantilla 'context' y es "
                f"'{self.scenes[1].template.value}'."
            )

        if self.scenes[-1].template is not Template.CLOSE:
            errors.append(
                f"La última escena debe ser de plantilla 'close' y es "
                f"'{self.scenes[-1].template.value}'."
            )

        templates = {scene.template for scene in self.scenes}
        if len(templates) < MIN_DISTINCT_TEMPLATES:
            missing = sorted(
                t.value for t in Template if t not in templates
            )
            errors.append(
                f"El vídeo necesita las {MIN_DISTINCT_TEMPLATES} plantillas "
                f"(hook, context, development, climax, close); faltan: {missing}."
            )

        emotions = {scene.character_emotion for scene in self.scenes}
        if len(emotions) < MIN_DISTINCT_EMOTIONS:
            errors.append(
                f"Se necesitan al menos {MIN_DISTINCT_EMOTIONS} emociones distintas "
                f"y solo hay {len(emotions)}: {sorted(e.value for e in emotions)}."
            )

        camera_moves = {scene.camera_move for scene in self.scenes}
        if len(camera_moves) < MIN_DISTINCT_CAMERA_MOVES:
            errors.append(
                f"Se necesitan al menos {MIN_DISTINCT_CAMERA_MOVES} movimientos de cámara "
                f"distintos y solo hay {len(camera_moves)}: "
                f"{sorted(m.value for m in camera_moves)}."
            )

        for previous, current in zip(self.scenes, self.scenes[1:], strict=False):
            if previous.camera_move is current.camera_move:
                errors.append(
                    f"Las escenas {previous.id} y {current.id} repiten el movimiento "
                    f"'{current.camera_move.value}'; cambia uno de los dos."
                )

        backgrounds = {scene.background_asset for scene in self.scenes if scene.background_asset}
        if len(backgrounds) < MIN_DISTINCT_BACKGROUNDS:
            errors.append(
                f"Se necesitan al menos {MIN_DISTINCT_BACKGROUNDS} fondos distintos "
                f"(background_asset) y solo hay {len(backgrounds)}."
            )

        families = {
            scene.background_asset.split("/")[0]
            for scene in self.scenes
            if scene.background_asset
        }
        if len(families) > 1:
            errors.append(
                "Todos los fondos del vídeo deben ser de la MISMA familia para mantener "
                f"coherencia artística; hay {sorted(families)}. Elige una familia y dos "
                "o más variantes dentro de ella."
            )

        poses = {scene.character_pose for scene in self.scenes if scene.character_pose}
        if len(poses) < MIN_DISTINCT_POSES:
            errors.append(
                f"Se necesitan al menos {MIN_DISTINCT_POSES} poses distintas del "
                f"personaje (character_pose) y solo hay {len(poses)}: {sorted(poses)}."
            )

        total_cues = sum(len(scene.sfx_cues) for scene in self.scenes)
        if not MIN_SFX_CUES <= total_cues <= MAX_SFX_CUES:
            errors.append(
                f"El vídeo necesita entre {MIN_SFX_CUES} y {MAX_SFX_CUES} efectos de "
                f"sonido en total (sfx_cues) y hay {total_cues}."
            )

        scenes_without_background = [
            scene.id for scene in self.scenes if not scene.background_asset
        ]
        if scenes_without_background:
            errors.append(
                "Todas las escenas deben nombrar un background_asset del catálogo; "
                f"faltan en las escenas {scenes_without_background}."
            )

        if errors:
            raise ValueError(" | ".join(errors))

        return self
