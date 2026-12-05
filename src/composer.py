"""Ensamblaje del vídeo final.

Dos compositores intercambiables, con la misma entrada:

* **Remotion** (por defecto si está disponible): ensambla los clips de escena,
  mezcla voz, música y efectos, y quema los subtítulos animados con React.
* **FFmpeg** (respaldo): concatena los clips, mezcla el audio con *ducking* y
  quema los subtítulos ``.ass`` animados.

Ambos caminos parten de lo mismo: un ``.mp4`` por escena con su voz, la música
generada en local, los efectos del catálogo situados por el guion y los tiempos
reales de cada palabra. La elección se controla con ``COMPOSITOR=auto|remotion|
ffmpeg``; ``auto`` intenta Remotion y cae a FFmpeg si falla, dejando el motivo en
``work/compose_diag.json``.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

try:  # Ejecución como módulo: python -m src.main
    from src.asset_catalog import load_catalog, resolve_sfx, sfx_file
    from src.captions import (
        build_ass,
        build_from_words,
        closing_title,
        drop_title_duplicates,
        load_words,
    )
    from src.models import VideoScript
    from src.timeline import Timeline, build_timeline
    from src.utils import ensure_dir
except ModuleNotFoundError:  # Ejecución directa: python src/main.py
    from asset_catalog import load_catalog, resolve_sfx, sfx_file  # type: ignore[no-redef]
    from captions import (  # type: ignore[no-redef]
        build_ass,
        build_from_words,
        closing_title,
        drop_title_duplicates,
        load_words,
    )
    from models import VideoScript  # type: ignore[no-redef]
    from timeline import Timeline, build_timeline  # type: ignore[no-redef]
    from utils import ensure_dir  # type: ignore[no-redef]

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

DEFAULT_FPS: Final[int] = 24
DEFAULT_WIDTH: Final[int] = 1080
DEFAULT_HEIGHT: Final[int] = 1920
DEFAULT_COMPOSITOR: Final[str] = "auto"

AUDIO_SAMPLE_RATE: Final[int] = 48_000
MUSIC_VOLUME: Final[float] = 0.15
SFX_VOLUME: Final[float] = 0.9
VOICE_PADDING_SEC: Final[float] = 0.2

FFMPEG_TIMEOUT_SEC: Final[float] = 900.0

_AUDIO_FORMAT: Final[str] = (
    f"aformat=sample_fmts=fltp:sample_rates={AUDIO_SAMPLE_RATE}:channel_layouts=stereo"
)


class ComposerError(RuntimeError):
    """FFmpeg no está disponible o falló al ensamblar el vídeo."""


@dataclass(frozen=True)
class SfxEvent:
    """Un efecto de sonido situado en el vídeo final."""

    path: Path
    start_sec: float
    gain: float = SFX_VOLUME
    duration_sec: float | None = None


def _ffmpeg_binary() -> str:
    """Devuelve la ruta de ``ffmpeg``.

    Returns:
        La ruta del ejecutable.

    Raises:
        ComposerError: Si FFmpeg no está en ``PATH``.
    """
    binary = shutil.which("ffmpeg")
    if binary is None:
        raise ComposerError(
            "ffmpeg no está disponible en PATH. En GitHub Actions (ubuntu-latest) "
            "viene instalado; en local instálalo desde https://ffmpeg.org/download.html"
        )
    return binary


def _run(command: Sequence[str], *, cwd: Path | None = None) -> None:
    """Ejecuta un comando y falla con contexto si FFmpeg devuelve error.

    Args:
        command: Argumentos del proceso, sin shell.
        cwd: Directorio de trabajo del proceso.

    Raises:
        ComposerError: Si el proceso termina con código distinto de cero.
    """
    LOGGER.debug("ffmpeg %s", " ".join(command[1:]))
    completed = subprocess.run(
        list(command),
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        text=True,
        check=False,
        timeout=FFMPEG_TIMEOUT_SEC,
    )
    if completed.returncode != 0:
        stderr = (completed.stderr or "").strip().splitlines()
        tail = "\n".join(stderr[-15:]) or "sin salida en stderr"
        raise ComposerError(f"ffmpeg falló (código {completed.returncode}):\n{tail}")


def render_scene_video(
    frames_dir: Path,
    audio_path: Path,
    output_path: Path,
    *,
    fps: int = DEFAULT_FPS,
) -> Path:
    """Paso A: convierte frames + audio de una escena en un ``.mp4``.

    Args:
        frames_dir: Carpeta con ``frame_0000.png``, ``frame_0001.png``, ...
        audio_path: MP3 de la narración de la escena.
        output_path: Ruta del ``.mp4`` a generar.
        fps: Frames por segundo.

    Returns:
        La ruta del vídeo de la escena.

    Raises:
        ComposerError: Si faltan los frames o FFmpeg falla.
    """
    pattern = frames_dir / "frame_%04d.png"
    if not any(frames_dir.glob("frame_*.png")):
        raise ComposerError(f"No hay frames en {frames_dir}")

    command = [
        _ffmpeg_binary(),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-framerate",
        str(fps),
        "-i",
        str(pattern),
        "-i",
        str(audio_path),
        "-af",
        f"apad=pad_dur={VOICE_PADDING_SEC}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(fps),
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-shortest",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    _run(command)
    LOGGER.info("Escena en vídeo: %s (%d bytes)", output_path.name, output_path.stat().st_size)
    return output_path


def concat_videos(videos: Sequence[Path], output_path: Path, *, work_dir: Path) -> Path:
    """Paso B: concatena los vídeos de las escenas sin recodificar.

    Args:
        videos: Vídeos de las escenas, en orden.
        output_path: Ruta del vídeo concatenado.
        work_dir: Carpeta donde se escribe la lista de concatenación.

    Returns:
        La ruta del vídeo concatenado.

    Raises:
        ComposerError: Si la lista queda vacía o FFmpeg falla.
    """
    if not videos:
        raise ComposerError("No hay vídeos de escena que concatenar")

    list_file = ensure_dir(work_dir) / "concat.txt"
    lines = [f"file '{video.resolve().as_posix()}'" for video in videos]
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    command = [
        _ffmpeg_binary(),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(list_file),
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    _run(command)
    LOGGER.info("Vídeo concatenado: %s", output_path.name)
    return output_path


def mix_audio(
    video_path: Path,
    output_path: Path,
    *,
    voice_duration_sec: float,
    music_path: Path | None = None,
    sfx_events: Sequence[SfxEvent] = (),
) -> Path:
    """Paso C: mezcla voz, música con ducking y efectos sobre el vídeo.

    Args:
        video_path: Vídeo concatenado, con la voz en su pista de audio.
        output_path: Ruta del vídeo con el audio final.
        voice_duration_sec: Duración total del vídeo, en segundos.
        music_path: Música de fondo generada. Se ignora si no existe.
        sfx_events: Efectos con su instante de entrada, ganancia y recorte.

    Returns:
        La ruta del vídeo con el audio mezclado.

    Raises:
        ComposerError: Si FFmpeg falla.
    """
    inputs: list[str] = ["-i", str(video_path)]
    filters: list[str] = []
    next_index = 1

    music_file = music_path if music_path is not None and music_path.is_file() else None
    duration = f"{max(voice_duration_sec, 0.1):.3f}"

    if music_file is not None:
        inputs += ["-stream_loop", "-1", "-i", str(music_file)]
        music_index = next_index
        next_index += 1
        filters.append(f"[0:a]{_AUDIO_FORMAT},asplit=2[voice][sidechain]")
        filters.append(
            f"[{music_index}:a]{_AUDIO_FORMAT},volume={MUSIC_VOLUME},"
            f"atrim=0:{duration},asetpts=PTS-STARTPTS[music]"
        )
        filters.append(
            "[music][sidechain]sidechaincompress="
            "threshold=0.05:ratio=6:attack=20:release=400[ducked]"
        )
        filters.append(
            "[voice][ducked]amix=inputs=2:duration=first:normalize=0[bed]"
        )
        current = "bed"
    else:
        if music_path is not None:
            LOGGER.warning("No existe la música %s; se mezcla solo la voz", music_path)
        filters.append(f"[0:a]{_AUDIO_FORMAT}[bed]")
        current = "bed"

    usable: list[tuple[int, SfxEvent]] = []
    for event in sfx_events:
        if not event.path.is_file():
            LOGGER.warning("No existe el efecto %s; se omite", event.path)
            continue
        usable.append((next_index, event))
        inputs += ["-i", str(event.path)]
        next_index += 1

    for position, (index, event) in enumerate(usable):
        delay_ms = max(int(event.start_sec * 1000), 0)
        label = f"sfx{position}"
        chain = f"[{index}:a]{_AUDIO_FORMAT},volume={max(event.gain, 0.0):.3f}"
        if event.duration_sec is not None:
            chain += f",atrim=0:{event.duration_sec:.3f},asetpts=PTS-STARTPTS"
        chain += f",adelay={delay_ms}|{delay_ms}[{label}]"
        filters.append(chain)
        mix_label = f"mix{position}"
        filters.append(
            f"[{current}][{label}]amix=inputs=2:duration=first:normalize=0[{mix_label}]"
        )
        current = mix_label

    filters.append(f"[{current}]anull[aout]")

    command = [
        _ffmpeg_binary(),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        *inputs,
        "-filter_complex",
        ";".join(filters),
        "-map",
        "0:v",
        "-map",
        "[aout]",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    _run(command)
    LOGGER.info("Audio mezclado en %s", output_path.name)
    return output_path


def burn_subtitles(
    video_path: Path,
    ass_path: Path,
    output_path: Path,
    *,
    fps: int = DEFAULT_FPS,
) -> Path:
    """Paso D (parte 2): quema los subtítulos y codifica el vídeo final.

    Args:
        video_path: Vídeo con el audio final.
        ass_path: Archivo de subtítulos.
        output_path: Ruta del ``short.mp4`` definitivo.
        fps: Frames por segundo de salida.

    Returns:
        La ruta del vídeo final.

    Raises:
        ComposerError: Si FFmpeg falla.
    """
    escaped = ass_path.resolve().as_posix().replace(":", "\\:")
    command = [
        _ffmpeg_binary(),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(video_path),
        "-vf",
        f"ass='{escaped}'",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(fps),
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    _run(command)
    LOGGER.info(
        "Vídeo final: %s (%.2f MB)", output_path, output_path.stat().st_size / 1024**2
    )
    return output_path


def plan_events(
    script: VideoScript,
    timeline: Timeline,
    catalog: dict[str, object],
    *,
    animations: Mapping[int, float] | None = None,
    overlays: Mapping[int, Sequence[str]] | None = None,
) -> list[SfxEvent]:
    """Convierte el plan del motor de SFX en eventos del compositor.

    Args:
        script: Guion del vídeo.
        timeline: Línea temporal central.
        catalog: Catálogo de assets.
        animations: ``{scene_id: segundo}`` de las animaciones.
        overlays: ``{scene_id: [ids]}`` de overlays.

    Returns:
        Eventos con ruta, instante y ganancia.
    """
    try:
        from lib.sfx_engine import plan_sfx  # noqa: PLC0415
    except ModuleNotFoundError:  # pragma: no cover - ruta directa
        LOGGER.warning("Motor de SFX no disponible; se usan solo los cues del guion")
        return collect_sfx_events(script, timeline, catalog=catalog)

    items = plan_sfx(
        script,
        timeline,
        catalog,
        animations=dict(animations or {}) or None,
        overlays=dict(overlays or {}) or None,
    )
    events: list[SfxEvent] = []
    for item in items:
        relative = sfx_file(catalog, item.asset)
        if not relative:
            LOGGER.warning("Efecto %r sin archivo en el catálogo; se omite", item.asset)
            continue
        events.append(
            SfxEvent(
                path=Path(relative),
                start_sec=item.at_sec,
                gain=item.gain,
                duration_sec=item.duration_sec,
            )
        )
    events.sort(key=lambda event: event.start_sec)
    LOGGER.info("Efectos de sonido del motor: %d", len(events))
    return events


def collect_sfx_events(
    script: VideoScript, timeline: Timeline, *, catalog: dict[str, object] | None = None
) -> list[SfxEvent]:
    """Resuelve los efectos del guion a eventos con tiempo absoluto.

    Si ningún efecto cae dentro de la escena de clímax, se añade un golpe al
    principio de esa escena con un sonido de impacto del catálogo: el clímax
    siempre debe sentirse, aunque el LLM se haya dejado el efecto.

    Args:
        script: Guion del vídeo.
        timeline: Línea temporal central.
        catalog: Catálogo de assets (se carga si falta).

    Returns:
        Lista de eventos ordenados por instante de entrada.
    """
    data = catalog if catalog is not None else load_catalog()
    events: list[SfxEvent] = []
    for scene in script.scenes:
        span = timeline.span_for(scene.id)
        for cue in scene.sfx_cues:
            resolved = resolve_sfx(data, cue.asset)
            relative = sfx_file(data, resolved) if resolved else None
            if not relative:
                LOGGER.warning("Efecto %r sin archivo en el catálogo; se omite", cue.asset)
                continue
            events.append(
                SfxEvent(
                    path=Path(relative),
                    start_sec=span.start_sec + cue.at_sec,
                    gain=cue.gain,
                    duration_sec=cue.duration_sec,
                )
            )

    climax = next(
        (span for span, scene in zip(timeline.spans, script.scenes, strict=False)
         if scene.template.value == "climax"),
        None,
    )
    if climax is not None and not any(
        climax.start_sec <= event.start_sec < climax.end_sec for event in events
    ):
        impact = _impact_asset(data)
        if impact is not None:
            events.append(
                SfxEvent(
                    path=Path(impact),
                    start_sec=climax.start_sec + 0.15,
                    gain=0.75,
                    duration_sec=2.0,
                )
            )
            LOGGER.info("Clímax sin efecto: se añade un impacto del catálogo")

    events.sort(key=lambda event: event.start_sec)
    LOGGER.info("Efectos de sonido programados: %d", len(events))
    return events


def _impact_asset(catalog: dict[str, object]) -> str | None:
    """Busca un efecto de impacto cinematográfico en el catálogo.

    Args:
        catalog: Catálogo cargado.

    Returns:
        Ruta relativa del archivo, o ``None`` si no hay ninguno.
    """
    candidates = [
        cue_id
        for cue_id in catalog.get("sfx", {})  # type: ignore[union-attr]
        if "impact" in cue_id or "trailer" in cue_id or "epic" in cue_id
    ]
    for cue_id in sorted(candidates):
        relative = sfx_file(catalog, cue_id)
        if relative:
            return relative
    return None


def _words_by_scene(
    script: VideoScript, audio_by_scene: Mapping[int, Path]
) -> dict[int, list[object]]:
    """Carga los tiempos de palabra de cada escena a partir de su MP3."""
    result: dict[int, list[object]] = {}
    for scene in script.scenes:
        audio_path = audio_by_scene.get(scene.id)
        if audio_path is None:
            continue
        words_path = audio_path.with_suffix(".words.json")
        words = load_words(words_path)
        if words:
            result[scene.id] = list(words)
    return result


def _compositor_mode() -> str:
    """Devuelve el compositor configurado (``COMPOSITOR``)."""
    value = (os.environ.get("COMPOSITOR", DEFAULT_COMPOSITOR) or DEFAULT_COMPOSITOR).strip().lower()
    return value if value in {"auto", "remotion", "ffmpeg"} else DEFAULT_COMPOSITOR


def _write_diag(work_dir: Path, payload: dict[str, object]) -> None:
    """Escribe el diagnóstico del ensamblaje."""
    (work_dir / "compose_diag.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def compose(
    script: VideoScript,
    frames_by_scene: Mapping[int, Path],
    audio_by_scene: Mapping[int, Path],
    output_path: Path,
    *,
    work_dir: Path,
    fps: int = DEFAULT_FPS,
    music_path: Path | None = None,
    timeline: Timeline | None = None,
    animations: Mapping[int, float] | None = None,
    overlays: Mapping[int, Sequence[str]] | None = None,
    cover_clips: Mapping[int, Path] | None = None,
) -> Path:
    """Ensambla el vídeo final con el compositor configurado.

    Args:
        script: Guion con las duraciones reales de las escenas.
        frames_by_scene: ``{scene.id: carpeta_de_frames}`` del renderer.
        audio_by_scene: ``{scene.id: mp3}`` del TTS.
        output_path: Ruta del vídeo final.
        work_dir: Carpeta de trabajo para intermedios.
        fps: Frames por segundo.
        music_path: Música generada en local para este vídeo.
        timeline: Línea temporal central. Si falta, se reconstruye aquí.
        animations: ``{scene.id: segundo_de_inicio}`` de las animaciones 2.5D.
        overlays: ``{scene.id: [ids]}`` de overlays que aparecen.

    Returns:
        La ruta del vídeo final.

    Raises:
        ComposerError: Si falla el compositor de FFmpeg y no hay respaldo.
    """
    line = timeline if timeline is not None else build_timeline(script.scenes, fps)
    work = ensure_dir(work_dir)
    ensure_dir(Path(output_path).parent)
    started = time.monotonic()

    # Paso A: un vídeo por escena (lo comparten los dos compositores).
    scene_videos: list[Path] = []
    for scene in script.scenes:
        frames_dir = frames_by_scene.get(scene.id)
        audio_path = audio_by_scene.get(scene.id)
        if frames_dir is None or audio_path is None:
            raise ComposerError(f"Faltan frames o audio para la escena {scene.id}")
        scene_video = work / f"scene_{scene.id:03d}.mp4"
        render_scene_video(frames_dir, audio_path, scene_video, fps=fps)
        scene_videos.append(scene_video)
    step_a = time.monotonic() - started

    catalog = load_catalog()
    sfx_events = plan_events(
        script,
        line,
        catalog,
        animations=animations,
        overlays=overlays,
    )
    words = _words_by_scene(script, audio_by_scene)
    title = closing_title(script, line)
    caption_lines = drop_title_duplicates(build_from_words(script, line, words), title)

    mode = _compositor_mode()
    diag: dict[str, object] = {
        "compositor_requested": mode,
        "fps": fps,
        "video_sec": line.total_sec,
        "scenes": len(script.scenes),
        "sfx": len(sfx_events),
        "captions": len(caption_lines),
        "closing_title": title.text if title else None,
        "music": str(music_path) if music_path else None,
        "step_a_sec": round(step_a, 2),
    }

    if mode in {"auto", "remotion"}:
        try:
            from src.remotion_composer import (  # noqa: PLC0415
                RemotionError,
                render_with_remotion,
            )
        except ModuleNotFoundError:
            from remotion_composer import (  # type: ignore[no-redef]  # noqa: PLC0415
                RemotionError,
                render_with_remotion,
            )

        remotion_started = time.monotonic()
        try:
            final = render_with_remotion(
                scene_videos=scene_videos,
                script=script,
                timeline=line,
                captions=caption_lines,
                closing_title=title,
                sfx_events=sfx_events,
                cover_clips=cover_clips,
                music_path=music_path,
                output_path=Path(output_path),
                work_dir=work,
                fps=fps,
            )
        except (RemotionError, ComposerError, OSError) as exc:
            diag["remotion_error"] = f"{type(exc).__name__}: {exc}"
            LOGGER.warning("Remotion no pudo componer el vídeo: %s", exc)
            if mode == "remotion":
                diag["compositor_used"] = "none"
                diag["elapsed_sec"] = round(time.monotonic() - started, 2)
                _write_diag(work, diag)
                raise ComposerError(
                    f"COMPOSITOR=remotion y Remotion falló: {exc}"
                ) from exc
        else:
            diag["compositor_used"] = "remotion"
            diag["remotion_sec"] = round(time.monotonic() - remotion_started, 2)
            diag["elapsed_sec"] = round(time.monotonic() - started, 2)
            _write_diag(work, diag)
            LOGGER.info(
                "Ensamblaje con Remotion: %.2f s de vídeo en %.1f s",
                line.total_sec,
                diag["elapsed_sec"],
            )
            return final

    # Respaldo (o modo explícito): FFmpeg.
    concatenated = concat_videos(scene_videos, work / "concat.mp4", work_dir=work)
    mixed = mix_audio(
        concatenated,
        work / "with_audio.mp4",
        voice_duration_sec=line.total_sec,
        music_path=music_path,
        sfx_events=sfx_events,
    )
    ass_path = build_ass(
        caption_lines,
        work / "subtitles.ass",
        width=DEFAULT_WIDTH,
        height=DEFAULT_HEIGHT,
        title=title,
    )
    final = burn_subtitles(mixed, ass_path, Path(output_path), fps=fps)
    diag["compositor_used"] = "ffmpeg"
    diag["elapsed_sec"] = round(time.monotonic() - started, 2)
    _write_diag(work, diag)
    LOGGER.info("Ensamblaje con FFmpeg: %.2f s de vídeo", line.total_sec)
    return final
