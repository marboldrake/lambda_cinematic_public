"""Orquestador de producción: N vídeos independientes por ejecución.

Flujo por vídeo:
    guion (con plan de assets) -> TTS -> timeline -> música -> render -> montaje
    -> metadatos -> calidad

Cada vídeo escribe en su propio directorio (``output/video_XX``) y un fallo en
uno no impide que el otro termine. Los vídeos de la misma tanda no comparten
fondos ni semilla musical. Al final se escribe un resumen de la tanda.

Uso:
    python src/main.py            # 2 vídeos (VIDEOS=2 por defecto)
    VIDEOS=1 python src/main.py
    SCRIPT_JSON_DIR=tests/fixtures python src/main.py   # sin Gemini
    CHANNEL=astronauta python src/main.py               # canal con personaje fijo
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Final
from urllib.parse import quote

#: ``lib/`` no está en ``sys.path`` cuando se ejecuta ``python src/main.py``.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

try:  # Ejecución como módulo: python -m src.main
    from lib.asset_discovery import ANIMATION_START_SEC, discover_assets
    from src.asset_catalog import load_catalog
    from src.asset_validation import AssetPlanError, describe_plan
    from src.channels import Channel, ChannelError, load_channel
    from src.composer import compose
    from src.gemini_agent import GeminiConfigError, ScriptGenerationError
    from src.metadata_builder import build_metadata_txt
    from src.models import VideoScript
    from src.music_generator import generate_music
    from src.quality_control import log_report, save_report, validate_video
    from src.renderer import DEFAULT_VISUAL_PROFILE, VISUAL_PROFILES, render_frames
    from src.script_provider import next_script, offline_scripts, shared_assets, too_similar
    from src.timeline import build_timeline
    from src.tts_generator import generate_audio
    from src.utils import (
        ensure_dir,
        get_bool_env,
        get_env,
        get_int_env,
        load_dotenv_file,
        setup_logging,
        validate_runtime_env,
    )
    from src.youtube_uploader import upload_video
except ModuleNotFoundError:  # Ejecución directa: python src/main.py
    from asset_catalog import load_catalog  # type: ignore[no-redef]
    from asset_validation import AssetPlanError, describe_plan  # type: ignore[no-redef]
    from channels import Channel, ChannelError, load_channel  # type: ignore[no-redef]
    from composer import compose  # type: ignore[no-redef]
    from gemini_agent import GeminiConfigError, ScriptGenerationError  # type: ignore[no-redef]
    from lib.asset_discovery import ANIMATION_START_SEC, discover_assets  # type: ignore[no-redef]
    from metadata_builder import build_metadata_txt  # type: ignore[no-redef]
    from models import VideoScript  # type: ignore[no-redef]
    from music_generator import generate_music  # type: ignore[no-redef]
    from quality_control import log_report, save_report, validate_video  # type: ignore[no-redef]
    from renderer import (  # type: ignore[no-redef]
        DEFAULT_VISUAL_PROFILE,
        VISUAL_PROFILES,
        render_frames,
    )
    from script_provider import (  # type: ignore[no-redef]
        next_script,
        offline_scripts,
        shared_assets,
        too_similar,
    )
    from timeline import build_timeline  # type: ignore[no-redef]
    from tts_generator import generate_audio  # type: ignore[no-redef]
    from utils import (  # type: ignore[no-redef]
        ensure_dir,
        get_bool_env,
        get_env,
        get_int_env,
        load_dotenv_file,
        setup_logging,
        validate_runtime_env,
    )
    from youtube_uploader import upload_video  # type: ignore[no-redef]

LOGGER: Final[logging.Logger] = logging.getLogger("main")

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parent.parent
OUTPUT_DIR: Final[Path] = PROJECT_ROOT / "output"
HISTORY_PATH: Final[Path] = PROJECT_ROOT / "state" / "history.json"
SCHEDULE_PATH: Final[Path] = PROJECT_ROOT / "state" / "schedule.json"
SUMMARY_PATH: Final[Path] = OUTPUT_DIR / "run_summary.json"

DEFAULT_FPS: Final[int] = 24
DEFAULT_TARGET_SEC: Final[int] = 40
DEFAULT_VIDEOS: Final[int] = 2
HISTORY_VERSION: Final[int] = 1
#: Reintentos si los guiones de la tanda cuentan la misma historia o comparten assets.
STYLE_RETRIES: Final[int] = 2


@dataclass
class VideoResult:
    """Resultado de un vídeo de la tanda."""

    index: int
    ok: bool = False
    title: str = ""
    character: str = ""
    video_path: str = ""
    duration_sec: float = 0.0
    quality_passed: bool = False
    quality_failures: list[str] = field(default_factory=list)
    compositor: str = ""
    publish_at_utc: str = ""
    music: str = ""
    assets: dict[str, object] = field(default_factory=dict)
    error: str = ""
    timings: dict[str, float] = field(default_factory=dict)


def video_dir(index: int) -> Path:
    """Devuelve el directorio aislado de un vídeo.

    Args:
        index: Posición 0-based del vídeo.

    Returns:
        Ruta ``output/video_XX``.
    """
    return OUTPUT_DIR / f"video_{index + 1:02d}"


def load_history() -> list[dict[str, object]]:
    """Lee el histórico de publicaciones."""
    if not HISTORY_PATH.is_file():
        return []
    try:
        payload = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        LOGGER.warning("Histórico ilegible (%s); se empieza uno nuevo", exc)
        return []
    videos = payload.get("videos") if isinstance(payload, dict) else None
    return [item for item in videos if isinstance(item, dict)] if isinstance(videos, list) else []


def save_history(entries: Sequence[dict[str, object]]) -> None:
    """Escribe el histórico en ``state/history.json``."""
    ensure_dir(HISTORY_PATH.parent)
    payload = {"version": HISTORY_VERSION, "videos": list(entries)}
    HISTORY_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    LOGGER.info("Histórico actualizado: %d entradas", len(entries))


def load_schedule() -> dict[str, object]:
    """Lee el calendario de publicaciones programadas."""
    if not SCHEDULE_PATH.is_file():
        return {"version": 1, "items": []}
    try:
        payload = json.loads(SCHEDULE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"version": 1, "items": []}
    return payload if isinstance(payload, dict) else {"version": 1, "items": []}


def save_schedule(payload: dict[str, object]) -> None:
    """Escribe el calendario de publicaciones programadas."""
    ensure_dir(SCHEDULE_PATH.parent)
    SCHEDULE_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _history_entry(
    result: VideoResult, *, topic: str | None, scenes: int, channel: str
) -> dict[str, object]:
    """Construye la entrada de histórico de un vídeo."""
    return {
        "date": datetime.now(UTC).isoformat(timespec="seconds"),
        "title": result.title,
        "topic": topic or "automático",
        "channel": channel,
        "character": result.character,
        "duration_sec": round(result.duration_sec, 2),
        "scenes": scenes,
        "video_id": None,
        "file": result.video_path,
        "quality_passed": result.quality_passed,
        "compositor": result.compositor,
        "publish_at_utc": result.publish_at_utc,
        "music": result.music,
        "assets": result.assets,
    }


def _avoid_hint(previous: Sequence[VideoScript]) -> str:
    """Resume los assets usados por los vídeos anteriores de la tanda."""
    used: list[str] = []
    for script in previous:
        used.extend(
            sorted({scene.background_asset for scene in script.scenes})
        )
        used.append(
            f"music={script.music.genre.value}/"
            f"{script.music.key_root.value} {script.music.scale.value}/"
            f"seed={script.music.variation_seed}"
        )
    return ", ".join(dict.fromkeys(used))


def _choose_script(
    index: int,
    *,
    topic: str | None,
    history: Sequence[str],
    offline: Sequence[VideoScript],
    previous: Sequence[VideoScript],
    channel: Channel,
) -> VideoScript:
    """Obtiene un guion que no repita el de otro vídeo de la tanda."""
    avoid = _avoid_hint(previous)
    style_hint = (
        "Este es el segundo vídeo de la tanda: usa fondos y música distintos al "
        "primero y un enfoque narrativo diferente."
        if previous
        else ""
    )
    script = next_script(
        index=index,
        topic=topic,
        history=history,
        offline=offline,
        channel=channel,
        avoid_assets=[item for item in avoid.split(", ") if item],
        style_hint=style_hint,
    )

    for attempt in range(STYLE_RETRIES + 1):
        duplicates = [prev for prev in previous if too_similar(script, prev)]
        clashes = [prev for prev in previous if shared_assets(script, prev)]
        if not duplicates and not clashes:
            return script
        LOGGER.warning(
            "El guion %d repite historia o assets (%s); reintento %d",
            index + 1,
            duplicates[0].title if duplicates else "assets compartidos",
            attempt + 1,
        )
        if offline:
            LOGGER.warning("Modo offline: se acepta el guion repetido")
            return script
        script = next_script(
            index=index,
            topic=f"{topic or 'tema libre'} (historia y estética completamente distintas)",
            history=[*history, *(prev.title for prev in previous)],
            offline=offline,
            channel=channel,
            avoid_assets=[item for item in _avoid_hint(previous).split(", ") if item],
            style_hint=style_hint,
        )
    return script


def _resolve_cover_clips(
    script: VideoScript,
    discovery: object,
    directory: Path,
    result: VideoResult,
) -> dict[int, Path]:
    """Resuelve recursos externos para las escenas (biblioteca → Coverr).

    Args:
        script: Guion del vídeo.
        discovery: Plan visual del vídeo.
        directory: Carpeta del vídeo.
        result: Resultado en curso, donde se anota el resumen.

    Returns:
        ``{scene_id: url}`` de los clips utilizables.
    """
    from lib.asset_request_builder import build_requests, build_requests_with_ai  # noqa: PLC0415
    from lib.asset_resolver import resolve_requests, save_plan  # noqa: PLC0415

    batch = build_requests_with_ai(script, discovery) or build_requests(script, discovery)
    if not batch.requests:
        return {}

    library = None
    library_root = PROJECT_ROOT / "assets"
    if (library_root / "_library").is_dir():
        try:
            from lib.asset_library_manager import AssetLibrary  # noqa: PLC0415

            library = AssetLibrary(library_root)
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("Biblioteca no disponible (%s); se consultará Coverr", exc)

    provider = None
    try:
        from lib.cover_asset_provider import CoverProvider, api_key  # noqa: PLC0415

        if api_key():
            provider = CoverProvider(project_root=PROJECT_ROOT)
        else:
            LOGGER.info("Sin COVER_API_KEY: solo se usa la biblioteca local")
    except Exception as exc:  # noqa: BLE001
        LOGGER.warning("Proveedor de Coverr no disponible (%s)", exc)

    plan = resolve_requests(batch, script, library=library, provider=provider, root=PROJECT_ROOT)
    save_plan(plan, directory / "asset_resolution.json")
    result.assets["cover"] = {
        "calls": plan.cover_calls,
        "skipped": plan.skipped,
        "items": [item.to_dict() for item in plan.items],
    }

    clips: dict[int, Path] = {}
    for scene_id in sorted({item.scene_id for item in plan.items if item.usable}):
        chosen = plan.for_scene(scene_id)[0]
        path = Path(chosen.path)
        if path.is_file():
            clips[scene_id] = path.resolve()
    return clips


def produce_video(
    index: int,
    *,
    topic: str | None,
    history: Sequence[str],
    offline: Sequence[VideoScript],
    previous: Sequence[VideoScript],
    channel: Channel,
    fps: int,
    target_sec: int,
    upload: bool,
    visual_profile: str = DEFAULT_VISUAL_PROFILE,
) -> tuple[VideoResult, VideoScript | None]:
    """Produce un vídeo completo y devuelve su resultado.

    Args:
        index: Posición 0-based.
        topic: Tema forzado.
        history: Títulos ya publicados.
        offline: Guiones precargados (modo sin API).
        previous: Guiones ya generados en esta tanda.
        channel: Perfil de canal activo.
        fps: Frames por segundo.
        target_sec: Duración objetivo, solo para avisos.
        upload: Si se debe intentar subir a YouTube.
        visual_profile: Perfil visual (``low``, ``medium`` o ``high``).

    Returns:
        El resultado y el guion usado (``None`` si falló antes de tenerlo).
    """
    result = VideoResult(index=index)
    directory = ensure_dir(video_dir(index))
    audio_dir = ensure_dir(directory / "audio")
    frames_dir = ensure_dir(directory / "frames")
    work_dir = ensure_dir(directory / "work")
    video_path = directory / "short.mp4"
    metadata_path = directory / "metadata.txt"
    catalog = load_catalog()

    try:
        started = time.monotonic()
        script = _choose_script(
            index,
            topic=topic,
            history=history,
            offline=offline,
            previous=previous,
            channel=channel,
        )
        result.title = script.title
        result.character = script.character
        result.publish_at_utc = script.publish_at_utc
        result.assets = describe_plan(script, catalog)
        result.assets["channel"] = channel.id
        result.assets["visual_profile"] = visual_profile
        result.timings["script"] = round(time.monotonic() - started, 2)

        started = time.monotonic()
        try:
            discovery = discover_assets(
                script,
                catalog,
                directory / "animations",
                cache_dir=PROJECT_ROOT / "state" / "discovery",
            )
        except Exception as exc:  # noqa: BLE001 - sin assets 2.5D el vídeo sigue
            LOGGER.warning("Descubrimiento de assets no disponible (%s); se sigue sin animaciones", exc)
            from lib.asset_discovery import DiscoveryPlan  # noqa: PLC0415

            discovery = DiscoveryPlan(scenes=[])
        result.assets["discovery"] = discovery.to_dict()
        animations_payload: dict[int, dict[str, object]] = {}
        animation_times: dict[int, float] = {}
        overlay_map: dict[int, list[str]] = {}
        for item in discovery.scenes:
            if item.overlays:
                overlay_map[item.scene_id] = list(item.overlays)
            if item.animation is None:
                continue
            sheet = Path(item.animation.sheet_path).resolve()
            try:
                relative = sheet.relative_to(PROJECT_ROOT).as_posix()
            except ValueError:
                LOGGER.warning("Animación fuera del repo (%s); se omite", sheet)
                continue
            animations_payload[item.scene_id] = {
                "url": "/" + quote(relative, safe="/"),
                "frames": item.animation.frames,
                "fps": item.animation.fps,
                "start_sec": ANIMATION_START_SEC,
                "anchor": "left" if item.scene_id % 2 else "right",
                "animation": item.animation.animation,
            }
            animation_times[item.scene_id] = ANIMATION_START_SEC
        result.timings["discovery"] = round(time.monotonic() - started, 2)

        started = time.monotonic()
        cover_clips: dict[int, Path] = {}
        try:
            cover_clips = _resolve_cover_clips(script, discovery, directory, result)
        except Exception as exc:  # noqa: BLE001 - nunca debe tumbar el vídeo
            LOGGER.warning("Resolución de clips de Coverr falló (%s); se sigue sin ellos", exc)
        result.timings["assets"] = round(time.monotonic() - started, 2)
        (directory / "asset_plan.json").write_text(
            json.dumps(result.assets, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )

        started = time.monotonic()
        audio_paths = generate_audio(script.scenes, audio_dir)
        result.timings["tts"] = round(time.monotonic() - started, 2)

        timeline = build_timeline(script.scenes, fps)
        result.duration_sec = timeline.total_sec
        LOGGER.info(
            "Vídeo %d: %r, personaje %s, %d escenas, %.2f s esperados, %d frames",
            index + 1,
            script.title,
            script.character,
            len(script.scenes),
            timeline.total_sec,
            timeline.total_frames,
        )

        started = time.monotonic()
        music_path = generate_music(
            script,
            timeline,
            work_dir / "music.wav",
            work_dir=work_dir,
        )
        result.music = f"{script.music.genre.value} / {script.music.emotion}"
        result.timings["music"] = round(time.monotonic() - started, 2)
        if music_path is None:
            LOGGER.warning("Vídeo %d: se produce sin música de fondo", index + 1)

        started = time.monotonic()
        frames_by_scene = render_frames(
            script,
            frames_dir,
            fps=fps,
            visual_profile=visual_profile,
            animations=animations_payload,
        )
        result.timings["render"] = round(time.monotonic() - started, 2)

        started = time.monotonic()
        compose(
            script,
            frames_by_scene,
            {s.id: p for s, p in zip(script.scenes, audio_paths, strict=False)},
            video_path,
            work_dir=work_dir,
            fps=fps,
            music_path=music_path,
            timeline=timeline,
            animations=animation_times,
            overlays=overlay_map,
            cover_clips=cover_clips,
        )
        result.timings["compose"] = round(time.monotonic() - started, 2)
        compose_diag_path = work_dir / "compose_diag.json"
        compose_diag: dict[str, object] = {}
        if compose_diag_path.is_file():
            try:
                loaded = json.loads(compose_diag_path.read_text(encoding="utf-8"))
                compose_diag = loaded if isinstance(loaded, dict) else {}
            except json.JSONDecodeError:
                compose_diag = {}
        result.compositor = str(compose_diag.get("compositor_used", "desconocido"))

        started = time.monotonic()
        build_metadata_txt(script, metadata_path, channel=channel)
        result.timings["metadata"] = round(time.monotonic() - started, 2)

        if abs(timeline.total_sec - target_sec) > target_sec * 0.25:
            LOGGER.warning(
                "Vídeo %d: %.1f s, lejos del objetivo de %d s",
                index + 1,
                timeline.total_sec,
                target_sec,
            )

        started = time.monotonic()
        report = validate_video(
            video_path,
            expected_duration_sec=timeline.total_sec,
            metadata_path=metadata_path,
            captions_count=int(compose_diag.get("captions", 0) or 0),
            fps=float(fps),
        )
        log_report(report)
        save_report(report, directory / "quality_report.json")
        result.timings["quality"] = round(time.monotonic() - started, 2)
        result.quality_passed = report.passed
        result.quality_failures = report.failures
        result.video_path = str(video_path.relative_to(PROJECT_ROOT))
        result.ok = report.passed

        if upload:
            video_id = upload_video(video_path, script)
            LOGGER.info("Subida a YouTube: %s", video_id or "omitida o fallida")

        return result, script

    except (GeminiConfigError, ScriptGenerationError, AssetPlanError) as exc:
        LOGGER.error("Vídeo %d: no se pudo generar el guion: %s", index + 1, exc)
        result.error = str(exc)
        return result, None
    except Exception as exc:  # aislamiento: un vídeo no tumba la tanda
        LOGGER.exception("Vídeo %d falló: %s", index + 1, exc)
        result.error = f"{type(exc).__name__}: {exc}"
        return result, None


def _apply_channel_env(channel: Channel) -> None:
    """Aplica los valores del canal que viajan por entorno.

    Args:
        channel: Perfil de canal activo.
    """
    if channel.tts_voice and not get_env("TTS_VOICE"):
        os.environ["TTS_VOICE"] = channel.tts_voice
        LOGGER.info("Voz del canal %s: %s", channel.id, channel.tts_voice)


def main() -> int:
    """Ejecuta la tanda completa de vídeos.

    Returns:
        ``0`` si al menos un vídeo pasó el control de calidad; ``1`` si ninguno.
    """
    setup_logging(get_env("LOG_LEVEL", default="INFO") or "INFO")
    load_dotenv_file(PROJECT_ROOT / ".env")

    fps = get_int_env("FPS", DEFAULT_FPS)
    videos = max(1, get_int_env("VIDEOS", DEFAULT_VIDEOS))
    topic = get_env("TOPIC") or None
    offline_dir = get_env("SCRIPT_JSON_DIR")
    upload = get_bool_env("UPLOAD_TO_YOUTUBE", default=False)
    visual_profile = (get_env("VISUAL_PROFILE", default=DEFAULT_VISUAL_PROFILE) or "").lower()
    if visual_profile not in VISUAL_PROFILES:
        LOGGER.warning(
            "VISUAL_PROFILE=%r no válido; se usa %s (admitidos: %s)",
            visual_profile,
            DEFAULT_VISUAL_PROFILE,
            ", ".join(VISUAL_PROFILES),
        )
        visual_profile = DEFAULT_VISUAL_PROFILE
    started = time.monotonic()

    try:
        channel = load_channel()
    except ChannelError as exc:
        LOGGER.error("Canal no válido: %s", exc)
        return 1
    _apply_channel_env(channel)

    target_sec = get_int_env("TARGET_DURATION_SEC", channel.target_sec or DEFAULT_TARGET_SEC)

    ensure_dir(OUTPUT_DIR)
    offline = offline_scripts(Path(offline_dir), channel=channel) if offline_dir else []

    if not offline:
        try:
            validate_runtime_env()
        except Exception as exc:
            LOGGER.error("Configuración incompleta: %s", exc)
            return 1
    else:
        LOGGER.info("Modo offline activo (%s): no se usará Gemini", offline_dir)

    LOGGER.info(
        "Tanda: %d vídeo(s), canal=%s, fps=%d, objetivo=%ds, compositor=%s, perfil=%s",
        videos,
        channel.id,
        fps,
        target_sec,
        get_env("COMPOSITOR", default="auto"),
        visual_profile,
    )

    history_entries = load_history()
    history_titles = [str(e.get("title", "")) for e in history_entries if e.get("title")]
    schedule = load_schedule()
    scheduled_items = schedule.get("items")
    if not isinstance(scheduled_items, list):
        scheduled_items = []

    results: list[VideoResult] = []
    scripts: list[VideoScript] = []

    for index in range(videos):
        LOGGER.info("=== Vídeo %d/%d ===", index + 1, videos)
        result, script = produce_video(
            index,
            topic=topic,
            history=history_titles,
            offline=offline,
            previous=scripts,
            channel=channel,
            fps=fps,
            target_sec=target_sec,
            upload=upload,
            visual_profile=visual_profile,
        )
        results.append(result)
        if script is not None:
            scripts.append(script)
            history_entries.append(
                _history_entry(
                    result, topic=topic, scenes=len(script.scenes), channel=channel.id
                )
            )
            if result.publish_at_utc:
                scheduled_items.append(
                    {
                        "video": result.video_path,
                        "title": result.title,
                        "publish_at_utc": result.publish_at_utc,
                        "status": "pendiente",
                        "uploaded": False,
                    }
                )

    save_history(history_entries)
    schedule["items"] = scheduled_items
    save_schedule(schedule)

    summary = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "fps": fps,
        "channel": channel.id,
        "compositor": get_env("COMPOSITOR", default="auto"),
        "visual_profile": visual_profile,
        "videos_requested": videos,
        "videos_ok": sum(1 for r in results if r.ok),
        "elapsed_sec": round(time.monotonic() - started, 2),
        "results": [asdict(r) for r in results],
    }
    SUMMARY_PATH.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    ok_count = summary["videos_ok"]
    LOGGER.info(
        "Tanda terminada en %.1f s: %d/%d vídeos válidos",
        summary["elapsed_sec"],
        ok_count,
        videos,
    )
    for result in results:
        state = "OK" if result.ok else "FALLIDO"
        LOGGER.info(
            "  vídeo %d: %s %s%s",
            result.index + 1,
            state,
            result.title or "(sin título)",
            f" — {result.error}" if result.error else "",
        )

    return 0 if ok_count > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
