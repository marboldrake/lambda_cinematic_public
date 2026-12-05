"""Timeline central del vídeo: única fuente de verdad sobre tiempos y frames.

Python calcula la línea temporal a partir de las escenas (con las duraciones
reales que devolvió el TTS) y el resto de componentes la consumen:

* el renderer para saber cuántos frames necesita cada escena,
* el compositor para los subtítulos y para colocar los SFX,
* ``quality_control`` para comparar la duración esperada con la real.

No hay relojes implicados: mismos datos de entrada, misma línea temporal.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

try:  # Ejecución como módulo: python -m src.main
    from src.models import Scene
except ModuleNotFoundError:  # Ejecución directa: python src/main.py
    from models import Scene  # type: ignore[no-redef]

DEFAULT_FPS: Final[int] = 24


@dataclass(frozen=True)
class SceneSpan:
    """Posición temporal de una escena dentro del vídeo."""

    scene_id: int
    index: int
    start_sec: float
    duration_sec: float
    frame_count: int
    first_frame: int
    template: str

    @property
    def end_sec(self) -> float:
        """Instante de fin de la escena, en segundos."""
        return self.start_sec + self.duration_sec

    @property
    def last_frame(self) -> int:
        """Último frame global de la escena (exclusivo)."""
        return self.first_frame + self.frame_count


@dataclass(frozen=True)
class Timeline:
    """Línea temporal completa de un vídeo."""

    fps: int
    spans: tuple[SceneSpan, ...]
    total_sec: float
    total_frames: int

    def span_for(self, scene_id: int) -> SceneSpan:
        """Devuelve la posición temporal de una escena.

        Args:
            scene_id: Identificador de escena del guion.

        Returns:
            El ``SceneSpan`` correspondiente.

        Raises:
            KeyError: Si la escena no está en la línea temporal.
        """
        for span in self.spans:
            if span.scene_id == scene_id:
                return span
        raise KeyError(f"La escena {scene_id} no está en la línea temporal")

    def time_of_frame(self, global_frame: int) -> float:
        """Convierte un frame global en un instante de vídeo.

        Args:
            global_frame: Índice de frame desde el inicio del vídeo.

        Returns:
            Segundos desde el inicio, con la resolución de ``fps``.
        """
        return max(global_frame, 0) / self.fps


def build_timeline(scenes: Sequence[Scene], fps: int = DEFAULT_FPS) -> Timeline:
    """Construye la línea temporal a partir de las escenas.

    Args:
        scenes: Escenas con ``duration_sec`` ya ajustada por el TTS.
        fps: Frames por segundo del vídeo.

    Returns:
        La línea temporal completa.

    Raises:
        ValueError: Si no hay escenas o el ``fps`` no es positivo.
    """
    if not scenes:
        raise ValueError("No se puede construir una línea temporal sin escenas")
    if fps <= 0:
        raise ValueError(f"fps debe ser positivo, no {fps}")

    spans: list[SceneSpan] = []
    cursor = 0.0
    frame_cursor = 0

    for index, scene in enumerate(scenes):
        duration = max(float(scene.duration_sec), 1.0 / fps)
        frames = max(1, math.ceil(duration * fps))
        spans.append(
            SceneSpan(
                scene_id=scene.id,
                index=index,
                start_sec=round(cursor, 6),
                duration_sec=round(duration, 6),
                frame_count=frames,
                first_frame=frame_cursor,
                template=scene.template.value,
            )
        )
        cursor += duration
        frame_cursor += frames

    return Timeline(
        fps=fps,
        spans=tuple(spans),
        total_sec=round(cursor, 6),
        total_frames=frame_cursor,
    )


def total_words(scenes: Sequence[Scene]) -> int:
    """Cuenta las palabras narradas, para estimar ritmo y duración.

    Args:
        scenes: Escenas del guion.

    Returns:
        Número total de palabras.
    """
    return sum(len(scene.narration.split()) for scene in scenes)


def words_per_second(scenes: Sequence[Scene], total_sec: float) -> float:
    """Calcula el ritmo de narración efectivo.

    Args:
        scenes: Escenas del guion.
        total_sec: Duración total del vídeo en segundos.

    Returns:
        Palabras por segundo, o 0.0 si la duración no es válida.
    """
    if total_sec <= 0:
        return 0.0
    return total_words(scenes) / total_sec
