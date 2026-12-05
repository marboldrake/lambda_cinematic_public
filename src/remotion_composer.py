"""Composición del vídeo final con Remotion (React) en lugar de FFmpeg.

FFmpeg sigue siendo imprescindible para dos cosas que no cambian: convertir los
frames PNG en un ``.mp4`` por escena y verificar la calidad del resultado. Lo que
cambia es el **ensamblaje**: los clips de escena, la voz, la música, los efectos
y los subtítulos animados se componen en una composición de Remotion, que codifica
el ``short.mp4`` final.

Entradas: los ``.mp4`` de escena (ya con su voz), la música generada, los efectos
del catálogo con su instante, y los grupos de subtítulo con tiempos de palabra.

Los archivos se publican en ``remotion/public/run/<name>/`` mediante enlaces
duros (sin copiar bytes cuando el sistema de archivos lo permite) y la CLI de
Remotion los resuelve con ``staticFile``.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final

try:  # Ejecución como módulo: python -m src.main
    from src.captions import CaptionLine, ClosingTitle, caption_payload, closing_title_payload
    from src.composer import SfxEvent
    from src.models import VideoScript
    from src.timeline import Timeline
except ModuleNotFoundError:  # Ejecución directa: python src/main.py
    from captions import (  # type: ignore[no-redef]
        CaptionLine,
        ClosingTitle,
        caption_payload,
        closing_title_payload,
    )
    from composer import SfxEvent  # type: ignore[no-redef]
    from models import VideoScript  # type: ignore[no-redef]
    from timeline import Timeline  # type: ignore[no-redef]

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parent.parent
REMOTION_DIR: Final[Path] = PROJECT_ROOT / "remotion"
ENTRY_POINT: Final[str] = "src/index.ts"
COMPOSITION_ID: Final[str] = "Short"
RENDER_TIMEOUT_SEC: Final[float] = 1_800.0
#: Volumen de la música dentro de la mezcla.
MUSIC_GAIN: Final[float] = 0.22
#: Tipografías del proyecto, servidas a la composición como estáticos.
FONT_FILES: Final[dict[str, str]] = {
    "black": "assets/fonts/Montserrat-Black.ttf",
    "extrabold": "assets/fonts/Montserrat-ExtraBold.ttf",
    "bold": "assets/fonts/Montserrat-Bold.ttf",
}


class RemotionError(RuntimeError):
    """Remotion no está instalado o el render falló."""


def _npx_command() -> list[str]:
    """Devuelve el comando para invocar la CLI de Remotion.

    Returns:
        Lista de argumentos con ``npx`` (o el ejecutable configurado).

    Raises:
        RemotionError: Si no hay Node.js disponible.
    """
    override = os.environ.get("REMOTION_RENDER_COMMAND", "").strip()
    if override:
        return override.split()

    npx = shutil.which("npx") or shutil.which("npx.cmd")
    if npx is None:
        raise RemotionError(
            "No hay 'npx' en PATH: instala Node.js o usa COMPOSITOR=ffmpeg"
        )
    return [npx, "--no-install", "remotion"]


def is_available() -> bool:
    """Indica si el proyecto de Remotion está instalado y es usable."""
    return (REMOTION_DIR / "node_modules" / "remotion").is_dir()


def _publish(source: Path, target: Path) -> str:
    """Publica un archivo en ``remotion/public`` y devuelve su ruta relativa.

    Args:
        source: Archivo original.
        target: Destino dentro de ``remotion/public``.

    Returns:
        Ruta relativa POSIX usada por ``staticFile``.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.unlink()
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)
    return target.relative_to(REMOTION_DIR / "public").as_posix()


def _cover_for(
    scene_id: int,
    cover_clips: Mapping[int, Path] | None,
    public_dir: Path,
) -> str | None:
    """Publica el clip externo de una escena y devuelve su ruta para Remotion.

    Args:
        scene_id: Escena del guion.
        cover_clips: ``{scene_id: archivo}`` de los clips resueltos.
        public_dir: Carpeta pública de la tanda.

    Returns:
        Ruta relativa para ``staticFile`` o ``None`` si no hay clip.
    """
    if not cover_clips:
        return None
    clip = cover_clips.get(scene_id)
    if clip is None or not Path(clip).is_file():
        return None
    target = public_dir / f"cover_{scene_id:02d}{Path(clip).suffix}"
    return _publish(Path(clip), target)


def _build_props(
    scene_videos: Sequence[Path],
    script: VideoScript,
    timeline: Timeline,
    captions: Sequence[CaptionLine],
    sfx_events: Sequence[SfxEvent],
    music_path: Path | None,
    *,
    run_name: str,
    fps: int,
    closing_title: ClosingTitle | None = None,
    cover_clips: Mapping[int, Path] | None = None,
) -> dict[str, object]:
    """Compone las props JSON de la composición de Remotion."""
    public = REMOTION_DIR / "public"
    scenes: list[dict[str, object]] = []

    for scene, video in zip(script.scenes, scene_videos, strict=False):
        span = timeline.span_for(scene.id)
        scenes.append(
            {
                "src": _publish(video, public / "run" / run_name / video.name),
                "startSec": round(span.start_sec, 3),
                "durationSec": round(span.duration_sec, 3),
                "template": scene.template.value,
                "background": scene.background_asset,
                "pose": scene.character_pose,
                "coverClip": _cover_for(scene.id, cover_clips, public / "run" / run_name),
            }
        )

    sfx: list[dict[str, object]] = []
    for index, event in enumerate(sfx_events):
        if not event.path.is_file():
            continue
        target = public / "run" / run_name / f"sfx_{index:02d}{event.path.suffix}"
        sfx.append(
            {
                "src": _publish(event.path, target),
                "atSec": round(event.start_sec, 3),
                "durationSec": event.duration_sec,
                "gain": round(event.gain, 3),
            }
        )

    music: dict[str, object] | None = None
    if music_path is not None and music_path.is_file():
        target = public / "run" / run_name / f"music{music_path.suffix}"
        music = {"src": _publish(music_path, target), "gain": MUSIC_GAIN}

    fonts: dict[str, str] = {}
    for key, relative in FONT_FILES.items():
        source = PROJECT_ROOT / relative
        if source.is_file():
            fonts[key] = _publish(source, public / "fonts" / source.name)

    return {
        "fps": fps,
        "width": 1080,
        "height": 1920,
        "durationInFrames": timeline.total_frames,
        "scenes": scenes,
        "captions": caption_payload(captions),
        "closingTitle": closing_title_payload(closing_title),
        "sfx": sfx,
        "music": music,
        "fonts": fonts,
        "title": script.title,
        "colors": {"base": "#FFFFFF", "active": "#FFE500"},
    }


def render_with_remotion(
    *,
    scene_videos: Sequence[Path],
    script: VideoScript,
    timeline: Timeline,
    captions: Sequence[CaptionLine],
    sfx_events: Sequence[SfxEvent],
    music_path: Path | None,
    output_path: Path,
    work_dir: Path,
    fps: int,
    closing_title: ClosingTitle | None = None,
) -> Path:
    """Renderiza el ``short.mp4`` con Remotion.

    Args:
        scene_videos: ``.mp4`` por escena, en orden (ya con su voz).
        script: Guion del vídeo.
        timeline: Línea temporal central.
        captions: Grupos de subtítulo con tiempos absolutos.
        sfx_events: Efectos del catálogo situados en el vídeo.
        music_path: Música generada en local.
        output_path: Ruta del vídeo final.
        work_dir: Carpeta de trabajo (aquí se escribe ``remotion_props.json``).
        fps: Frames por segundo.
        closing_title: Rótulo de cierre letra a letra.

    Returns:
        La ruta del vídeo final.

    Raises:
        RemotionError: Si Remotion no está instalado, no hay Node o el render
            falla.
    """
    if not is_available():
        raise RemotionError(
            "remotion/node_modules no existe. Ejecuta 'npm install' en remotion/ "
            "o usa COMPOSITOR=ffmpeg."
        )

    run_name = f"{output_path.stem}_{int(time.time())}"
    props = _build_props(
        scene_videos,
        script,
        timeline,
        captions,
        sfx_events,
        music_path,
        run_name=run_name,
        fps=fps,
        closing_title=closing_title,
    )
    props_path = work_dir / "remotion_props.json"
    props_path.write_text(
        json.dumps(props, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    command = [
        *_npx_command(),
        "render",
        ENTRY_POINT,
        COMPOSITION_ID,
        str(Path(output_path).resolve()),
        f"--props={props_path.resolve()}",
        "--concurrency=1",
        "--log=error",
        "--codec=h264",
        "--crf=20",
        "--pixel-format=yuv420p",
        # Codificación rápida: el runner va sobrado de tiempo y corto de CPU.
        "--x264-preset=veryfast",
    ]
    LOGGER.info(
        "Renderizando con Remotion (%d escenas, %d subtítulos, %d efectos)",
        len(props["scenes"]),  # type: ignore[arg-type]
        len(props["captions"]),  # type: ignore[arg-type]
        len(props["sfx"]),  # type: ignore[arg-type]
    )
    started = time.monotonic()
    # Remotion escribe intermedios en el directorio temporal del sistema; se le
    # da uno dentro del directorio de trabajo para que también funcione en
    # entornos donde /tmp no es escribible.
    temp_dir = work_dir / "remotion_tmp"
    temp_dir.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "TMPDIR": str(temp_dir),
        "TEMP": str(temp_dir),
        "TMP": str(temp_dir),
    }
    completed = subprocess.run(
        command,
        cwd=str(REMOTION_DIR),
        capture_output=True,
        text=True,
        check=False,
        timeout=RENDER_TIMEOUT_SEC,
        env=env,
    )
    if completed.returncode != 0:
        tail = "\n".join((completed.stderr or completed.stdout or "").strip().splitlines()[-25:])
        raise RemotionError(f"Remotion falló (código {completed.returncode}):\n{tail}")

    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise RemotionError(f"Remotion no escribió {output_path}")

    LOGGER.info(
        "Remotion terminó en %.1f s: %s (%.2f MB)",
        time.monotonic() - started,
        output_path.name,
        output_path.stat().st_size / 1024**2,
    )
    return output_path
