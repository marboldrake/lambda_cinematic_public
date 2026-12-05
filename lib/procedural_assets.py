"""Generador de recursos 2.5D procedurales (sin servicios externos).

Produce **hojas de sprites** en pixel art con un toque 2.5D (dos tonos por
volumen y contorno de tinta) que se animan en el render desplazando las UVs de
la hoja. Se generan con Pillow, se cachean en disco y se registran en la
biblioteca privada cuando el pipeline las usa.

Tipos disponibles (pensados para explicaciones educativas):

* ``pulse``: órgano/objeto que se expande y contrae (pulmones, corazón).
* ``fall``: objeto que cae con estela (gravedad, manzana de Newton).
* ``flow``: partículas/flechas que recorren una trayectoria (datos, aire, sangre).
* ``reveal``: diagrama de barras que aparece de izquierda a derecha (datos).

Cada hoja es horizontal: ``frames`` celdas del mismo tamaño. El render usa una
sola textura y cambia el offset, así que no hay coste por frame extra.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Final

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

#: Paleta vibrante con contornos de tinta, alineada con el estilo del proyecto.
PALETTE: Final[dict[str, tuple[int, int, int]]] = {
    "ink": (10, 10, 18),
    "skin": (255, 214, 170),
    "organ": (255, 112, 128),
    "organ_light": (255, 168, 176),
    "organ_dark": (176, 56, 74),
    "fruit": (232, 68, 72),
    "fruit_light": (255, 138, 120),
    "leaf": (86, 190, 96),
    "gold": (255, 214, 90),
    "blue": (86, 176, 255),
    "blue_dark": (40, 96, 176),
    "cyan": (110, 235, 235),
    "violet": (150, 110, 255),
    "white": (245, 248, 255),
    "grey": (120, 130, 150),
    "grey_dark": (60, 66, 84),
    "green": (96, 200, 140),
    "green_dark": (44, 120, 88),
}

SUPPORTED_KINDS: Final[tuple[str, ...]] = ("pulse", "fall", "flow", "reveal")
DEFAULT_FRAMES: Final[int] = 24
DEFAULT_SIZE: Final[int] = 256
DEFAULT_FPS: Final[int] = 12


@dataclass(frozen=True)
class GeneratedAsset:
    """Descriptor de una hoja de sprites generada."""

    id: str
    kind: str
    sheet_path: str
    frames: int
    frame_width: int
    frame_height: int
    fps: int
    animation: str
    description: str
    tags: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Devuelve el descriptor como diccionario."""
        payload = asdict(self)
        payload["tags"] = list(self.tags)
        return payload


def _pil() -> Any:
    """Importa Pillow de forma perezosa.

    Returns:
        El módulo ``PIL.Image``.

    Raises:
        RuntimeError: Si Pillow no está instalado.
    """
    try:
        from PIL import Image  # noqa: PLC0415
    except ModuleNotFoundError as exc:  # pragma: no cover - dependencia opcional
        raise RuntimeError("Pillow es necesario para generar assets procedurales") from exc
    return Image


def _norm_box(box: tuple[float, float, float, float]) -> tuple[int, int, int, int]:
    """Ordena y redondea un rectángulo para que PIL no reciba coordenadas invertidas.

    Args:
        box: ``(x0, y0, x1, y1)`` en píxeles.

    Returns:
        Caja con ``x1 >= x0`` e ``y1 >= y0``.
    """
    x0, y0, x1, y1 = (int(round(value)) for value in box)
    return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def _outline(draw: Any, shape: str, box: tuple[int, int, int, int], width: int = 6) -> None:
    """Dibuja el contorno de tinta de una forma."""
    ink = PALETTE["ink"]
    box = _norm_box(box)
    if shape == "ellipse":
        for offset in range(width):
            draw.ellipse(
                (box[0] - offset, box[1] - offset, box[2] + offset, box[3] + offset),
                outline=ink,
            )
    elif shape == "rect":
        for offset in range(width):
            draw.rectangle(
                (box[0] - offset, box[1] - offset, box[2] + offset, box[3] + offset),
                outline=ink,
            )
    elif shape == "polygon":
        draw.polygon(box, outline=ink)


def _draw_pulse(frame: Any, t: float, size: int) -> None:
    """Dibuja un órgano que respira: dos lóbulos que se hinchan."""
    ImageDraw = __import__("PIL.ImageDraw", fromlist=["ImageDraw"])
    draw = ImageDraw.Draw(frame)
    scale = 0.72 + 0.28 * math.sin(t * 2 * math.pi)
    body_w = int(size * 0.46 * scale)
    body_h = int(size * 0.60 * scale)
    left = (size // 2 - body_w, size // 2 - body_h // 2, size // 2 - 6, size // 2 + body_h // 2)
    right = (size // 2 + 4, size // 2 - body_h // 2, size // 2 + body_w, size // 2 + body_h // 2)
    draw.ellipse(left, fill=PALETTE["organ"])
    draw.ellipse(right, fill=PALETTE["organ"])
    draw.ellipse(
        _norm_box((left[0] + 10, left[1] + 12, left[2] - 12, left[3] - 18)),
        fill=PALETTE["organ_light"],
    )
    draw.ellipse(
        _norm_box((right[0] + 14, right[1] + 12, right[2] - 10, right[3] - 18)),
        fill=PALETTE["organ_light"],
    )
    draw.rectangle((size // 2 - 8, size // 2 - 24, size // 2 + 8, size // 2 + 30), fill=PALETTE["organ_dark"])
    _outline(draw, "ellipse", left)
    _outline(draw, "ellipse", right)


def _draw_fall(frame: Any, t: float, size: int) -> None:
    """Dibuja un objeto que cae con estela y flecha de gravedad."""
    ImageDraw = __import__("PIL.ImageDraw", fromlist=["ImageDraw"])
    draw = ImageDraw.Draw(frame)
    radius = int(size * 0.13)
    center_y = int(size * (0.12 + 0.72 * t * t))
    center_x = size // 2
    for step in range(4, 0, -1):
        trail_y = center_y - step * int(size * 0.07)
        alpha = 90 - step * 18
        if trail_y > radius:
            draw.ellipse(
                (center_x - radius // 2, trail_y - radius // 3, center_x + radius // 2, trail_y + radius // 3),
                fill=(*PALETTE["blue_dark"], max(alpha, 20)),
            )
    draw.ellipse(
        (center_x - radius, center_y - radius, center_x + radius, center_y + radius),
        fill=PALETTE["fruit"],
    )
    draw.ellipse(
        _norm_box((center_x - radius + 6, center_y - radius + 5, center_x - 6, center_y - 4)),
        fill=PALETTE["fruit_light"],
    )
    leaf = [
        (center_x, center_y - radius - 2),
        (center_x + 18, center_y - radius - 16),
        (center_x + 8, center_y - radius + 2),
    ]
    draw.polygon(leaf, fill=PALETTE["leaf"])
    _outline(draw, "ellipse", (center_x - radius, center_y - radius, center_x + radius, center_y + radius))
    arrow_x = center_x + int(size * 0.26)
    top, bottom = int(size * 0.18), int(size * 0.78)
    draw.line((arrow_x, top, arrow_x, bottom), fill=PALETTE["gold"], width=8)
    draw.polygon(
        [(arrow_x - 16, bottom - 12), (arrow_x + 16, bottom - 12), (arrow_x, bottom + 18)],
        fill=PALETTE["gold"],
    )


def _draw_flow(frame: Any, t: float, size: int) -> None:
    """Dibuja partículas que recorren una curva (datos, aire, sangre)."""
    ImageDraw = __import__("PIL.ImageDraw", fromlist=["ImageDraw"])
    draw = ImageDraw.Draw(frame)
    draw.arc(
        (size * 0.12, size * 0.3, size * 0.88, size * 0.95),
        start=200,
        end=340,
        fill=PALETTE["grey_dark"],
        width=8,
    )
    for index in range(7):
        phase = (t + index / 7) % 1.0
        angle = math.pi * (1.06 + phase * 1.18)
        radius = size * 0.38
        px = size / 2 + math.cos(angle) * radius
        py = size * 0.78 + math.sin(angle) * radius * 0.75
        droplet = 7 + int(4 * math.sin(phase * math.pi))
        color = PALETTE["cyan"] if index % 2 == 0 else PALETTE["blue"]
        draw.ellipse((px - droplet, py - droplet, px + droplet, py + droplet), fill=color)
        _outline(draw, "ellipse", (px - droplet, py - droplet, px + droplet, py + droplet), width=3)


def _draw_reveal(frame: Any, t: float, size: int) -> None:
    """Dibuja un diagrama de barras que se despliega."""
    ImageDraw = __import__("PIL.ImageDraw", fromlist=["ImageDraw"])
    draw = ImageDraw.Draw(frame)
    base_y = int(size * 0.82)
    bars = 4
    width = int(size * 0.16)
    gap = int(size * 0.04)
    total = bars * width + (bars - 1) * gap
    start_x = (size - total) // 2
    heights = (0.28, 0.46, 0.62, 0.40)
    colors = (PALETTE["blue"], PALETTE["cyan"], PALETTE["gold"], PALETTE["violet"])
    progress = min(1.0, t * 2.2)
    for index in range(bars):
        target = int(size * heights[index] * progress)
        x0 = start_x + index * (width + gap)
        if target <= 2:
            continue
        draw.rectangle((x0, base_y - target, x0 + width, base_y), fill=colors[index])
        draw.rectangle(
            _norm_box((x0 + 4, base_y - target + 4, x0 + width // 2, base_y - target // 2)),
            fill=PALETTE["white"],
        )
        _outline(draw, "rect", (x0, base_y - target, x0 + width, base_y), width=4)
    draw.line((start_x - 8, base_y + 2, start_x + total + 8, base_y + 2), fill=PALETTE["ink"], width=5)


_DRAWERS: Final[dict[str, Any]] = {
    "pulse": _draw_pulse,
    "fall": _draw_fall,
    "flow": _draw_flow,
    "reveal": _draw_reveal,
}

#: Animación visual y descripción por tipo.
_ANIMATION: Final[dict[str, tuple[str, str]]] = {
    "pulse": ("inflate_object", "Objeto que se expande y contrae (respiración)"),
    "fall": ("falling_object", "Objeto que cae con estela y flecha de gravedad"),
    "flow": ("particle_flow", "Partículas que recorren una trayectoria"),
    "reveal": ("diagram_reveal", "Diagrama de barras que se despliega"),
}


def generate_asset(
    kind: str,
    output_dir: Path,
    *,
    frames: int = DEFAULT_FRAMES,
    size: int = DEFAULT_SIZE,
    fps: int = DEFAULT_FPS,
    label: str | None = None,
    force: bool = False,
) -> GeneratedAsset:
    """Genera (o reutiliza) una hoja de sprites.

    Args:
        kind: ``pulse``, ``fall``, ``flow`` o ``reveal``.
        output_dir: Carpeta donde guardar la hoja y su JSON.
        frames: Número de celdas de la hoja.
        size: Lado de cada celda en píxeles.
        fps: Velocidad de reproducción.
        label: Sufijo opcional para distinguir variantes.
        force: Regenerar aunque exista la caché.

    Returns:
        El descriptor del recurso generado.

    Raises:
        ValueError: Si el tipo no está soportado.
    """
    if kind not in SUPPORTED_KINDS:
        raise ValueError(f"Tipo de asset no soportado: {kind} (válidos: {', '.join(SUPPORTED_KINDS)})")

    Image = _pil()
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    key = f"{kind}_{frames}_{size}_{fps}_{label or 'default'}"
    asset_id = hashlib.sha256(key.encode("utf-8")).hexdigest()[:10]
    sheet_path = output_dir / f"{kind}_{asset_id}.png"
    meta_path = output_dir / f"{kind}_{asset_id}.json"

    if sheet_path.is_file() and meta_path.is_file() and not force:
        try:
            cached = json.loads(meta_path.read_text(encoding="utf-8"))
            return GeneratedAsset(**cached)
        except (OSError, json.JSONDecodeError, TypeError):
            LOGGER.warning("Caché de asset corrupta (%s); se regenera", meta_path.name)

    sheet = Image.new("RGBA", (size * frames, size), (0, 0, 0, 0))
    for index in range(frames):
        frame = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        _DRAWERS[kind](frame, index / max(frames - 1, 1), size)
        sheet.paste(frame, (index * size, 0))

    sheet.save(sheet_path)
    animation, description = _ANIMATION[kind]
    record = GeneratedAsset(
        id=asset_id,
        kind=kind,
        sheet_path=str(sheet_path),
        frames=frames,
        frame_width=size,
        frame_height=size,
        fps=fps,
        animation=animation,
        description=f"{description}{f' ({label})' if label else ''}",
        tags=(kind, animation, *([label] if label else [])),
    )
    meta_path.write_text(
        json.dumps(record.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    LOGGER.info("Asset procedural generado: %s (%s, %d frames)", sheet_path.name, kind, frames)
    return record


def generate_set(
    kinds: list[str], output_dir: Path, *, force: bool = False
) -> list[GeneratedAsset]:
    """Genera una lista de tipos de asset.

    Args:
        kinds: Tipos a generar.
        output_dir: Carpeta destino.
        force: Regenerar aunque existan.

    Returns:
        Descriptores generados.
    """
    assets: list[GeneratedAsset] = []
    for kind in dict.fromkeys(kinds):
        assets.append(generate_asset(kind, output_dir, force=force))
    return assets
