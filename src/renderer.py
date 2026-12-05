"""Renderizado de frames con Playwright y Chromium (SwiftShader).

La página ``templates/index.html`` no anima nada por su cuenta: Python inyecta
la escena y pide un frame por cada instante ``t``. Así el render es determinista
y no depende de la velocidad real del navegador.

Cada escena lleva sus assets reales (fondo, pose del personaje y overlays) como
URLs servidas por el servidor local del repositorio; la página las precarga en
una caché de texturas y solo cae al dibujo procedural si el archivo falta.

Los frames se escriben en ``frames/scene_<id>/frame_<índice>.png`` a 1080x1920.
"""

from __future__ import annotations

import functools
import json
import logging
import math
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Final
from urllib.parse import quote

try:  # Ejecución como módulo: python -m src.main
    from src.asset_catalog import (
        EMOTION_TO_POSE,
        background_hero,
        character_image,
        load_catalog,
        overlay_file,
        resolve_pose,
    )
    from src.models import Scene, VideoScript
    from src.timeline import build_timeline
    from src.utils import ensure_dir
except ModuleNotFoundError:  # Ejecución directa: python src/main.py
    from asset_catalog import (  # type: ignore[no-redef]
        background_hero,
        character_image,
        load_catalog,
        overlay_file,
        resolve_pose,
    )
    from models import Scene, VideoScript  # type: ignore[no-redef]
    from timeline import build_timeline  # type: ignore[no-redef]
    from utils import ensure_dir  # type: ignore[no-redef]

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

DEFAULT_FPS: Final[int] = 24
DEFAULT_WIDTH: Final[int] = 1080
DEFAULT_HEIGHT: Final[int] = 1920
FRAME_PATTERN: Final[str] = "frame_{index:04d}.png"

#: Flags de Chromium. Sin SwiftShader no hay WebGL en los runners de CI.
BROWSER_ARGS: Final[tuple[str, ...]] = (
    "--use-gl=angle",
    "--use-angle=swiftshader",
    "--enable-unsafe-swiftshader",
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu-sandbox",
    "--hide-scrollbars",
    "--mute-audio",
    "--disable-background-timer-throttling",
)

SCENE_READY_TIMEOUT_MS: Final[int] = 60_000
BOOT_TIMEOUT_MS: Final[int] = 60_000
DEFAULT_MEMORY_LIMIT_GB: Final[float] = 3.0
#: Perfil visual por defecto de Lambda Cinematic (CPU: medium hasta validar high).
DEFAULT_VISUAL_PROFILE: Final[str] = "medium"
#: Perfiles visuales admitidos por el motor cinematográfico.
VISUAL_PROFILES: Final[tuple[str, ...]] = ("low", "medium", "high")


class RenderError(RuntimeError):
    """El navegador no pudo renderizar una escena."""


class _QuietHandler(SimpleHTTPRequestHandler):
    """Sirve los archivos del repo sin llenar el log con cada petición."""

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        LOGGER.debug("http: " + format, *args)


def _repo_root() -> Path:
    """Devuelve la raíz del repositorio (el padre de ``src/``)."""
    return Path(__file__).resolve().parent.parent


def start_static_server(root: Path) -> tuple[ThreadingHTTPServer, str]:
    """Arranca un servidor HTTP efímero para servir el repo al navegador.

    Chromium no carga módulos ES desde ``file://``, así que las plantillas se
    sirven por HTTP en ``127.0.0.1``.

    Args:
        root: Directorio raíz a servir.

    Returns:
        El servidor (para cerrarlo) y su URL base, por ejemplo
        ``http://127.0.0.1:53421``.
    """
    handler = functools.partial(_QuietHandler, directory=str(root))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    _, port = server.server_address[:2]
    base_url = f"http://127.0.0.1:{int(port)}"
    LOGGER.info("Servidor de plantillas en %s (raíz %s)", base_url, root)
    return server, base_url


def frame_count(duration_sec: float, fps: int) -> int:
    """Calcula cuántos frames hacen falta para una duración.

    Args:
        duration_sec: Duración de la escena en segundos.
        fps: Frames por segundo.

    Returns:
        Número de frames, mínimo 1.
    """
    return max(1, math.ceil(duration_sec * fps))


#: Gestos principales de la producción y la pose del catálogo que los representa.
MAIN_GESTURES: Final[dict[str, str]] = {
    "saludo": "saludando",
    "pensativo": "pensativo",
    "explicativo": "explicativo",
    "hablando": "explicativo",
}
#: Pose prohibida: el personaje no debe caer nunca.
FORBIDDEN_POSES: Final[frozenset[str]] = frozenset({"cayendo"})


def _resolve_gesture(scene: Scene, catalog: dict[str, object], character_id: str) -> tuple[str, str]:
    """Traduce la pose del guion a uno de los cuatro gestos principales.

    Args:
        scene: Escena del guion.
        catalog: Catálogo cargado.
        character_id: Personaje canónico.

    Returns:
        ``(gesto, pose)`` con la pose válida del catálogo.
    """
    requested = (scene.character_pose or "").strip().lower()
    if requested in FORBIDDEN_POSES:
        requested = "explicativo"
    gesture = next(
        (name for name, pose in MAIN_GESTURES.items() if pose == requested), None
    )
    if gesture is None:
        # Se acepta la pose si existe en el catálogo, pero el cierre siempre saluda.
        gesture = requested or "explicativo"
    pose = MAIN_GESTURES.get(gesture, gesture)
    if scene.template.value == "close":
        return "saludo", MAIN_GESTURES["saludo"]
    resolved = resolve_pose(catalog, character_id, pose) or resolve_pose(
        catalog, character_id, "explicativo"
    )
    return gesture, resolved or pose


def _pose_sequence(
    scene: Scene,
    character_id: str,
    catalog: dict[str, object],
    root: Path,
) -> list[dict[str, object]]:
    """Construye la secuencia de poses del personaje dentro de una escena.

    Solo hay cuatro gestos principales. El cierre saluda siempre y nunca se
    cambia de pose a mitad: el personaje se mantiene estable mientras explica.

    Args:
        scene: Escena del guion.
        character_id: Personaje canónico.
        catalog: Catálogo cargado.
        root: Raíz del repositorio.

    Returns:
        Lista de ``{"url", "from_sec"}``; vacía si no hay imagen.
    """
    gesture, primary = _resolve_gesture(scene, catalog, character_id)
    secondary = primary
    if scene.template.value != "close" and scene.duration_sec > 5.0:
        # Un único cambio, y solo hacia un gesto distinto con sentido.
        candidates = (
            "explicativo",
            "pensativo",
            "saludando",
        )
        offset = scene.id % len(candidates)
        for candidate in candidates[offset:] + candidates[:offset]:
            resolved = resolve_pose(catalog, character_id, candidate)
            if resolved and resolved != primary:
                secondary = resolved
                break

    schedule = [(0.0, primary)]
    if secondary != primary:
        schedule.append((round(scene.duration_sec * 0.6, 3), secondary))

    sequence: list[dict[str, object]] = []
    for from_sec, pose in schedule:
        url = _asset_url(character_image(catalog, character_id, pose), root=root)
        if url:
            sequence.append(
                {"url": url, "from_sec": from_sec, "pose": pose, "gesture": gesture}
            )
    return sequence


def _asset_url(relative: str | None, *, root: Path) -> str:
    """Convierte una ruta relativa del catálogo en URL del servidor local.

    Args:
        relative: Ruta POSIX relativa al repositorio, tal como está en el catálogo.
        root: Raíz del repositorio (lo que sirve el servidor HTTP).

    Returns:
        URL absoluta de ruta (``/assets/...``) escapada, o cadena vacía si el
        archivo no existe (la página cae entonces al dibujo procedural).
    """
    if not relative:
        return ""
    if not (root / relative).is_file():
        LOGGER.warning("Asset del catálogo inexistente en disco: %s", relative)
        return ""
    return "/" + quote(relative, safe="/")


def _scene_payload(
    scene: Scene,
    width: int,
    height: int,
    *,
    character_id: str,
    root: Path,
    catalog: dict[str, object],
    visual_profile: str = DEFAULT_VISUAL_PROFILE,
    animation: dict[str, object] | None = None,
) -> dict[str, object]:
    """Serializa una escena para ``window.__initScene``.

    Args:
        scene: Escena validada del guion.
        width: Ancho del lienzo en píxeles.
        height: Alto del lienzo en píxeles.
        character_id: Personaje canónico del vídeo.
        root: Raíz del repositorio para comprobar que el asset existe.
        catalog: Catálogo de assets cargado.
        visual_profile: Perfil visual (``low``, ``medium`` o ``high``).

    Returns:
        Diccionario JSON-serializable con los parámetros de la escena y las URLs
        de sus assets.
    """
    background_url = _asset_url(
        background_hero(catalog, scene.background_asset), root=root
    )
    character_url = _asset_url(
        character_image(catalog, character_id, scene.character_pose), root=root
    )
    overlay_urls = [
        url
        for url in (
            _asset_url(overlay_file(catalog, overlay_id), root=root)
            for overlay_id in scene.overlays
        )
        if url
    ]
    pose_sequence = _pose_sequence(scene, character_id, catalog, root)

    return {
        "id": scene.id,
        "template": scene.template.value,
        "duration_sec": scene.duration_sec,
        "narration": scene.narration,
        "character": character_id,
        "character_emotion": scene.character_emotion.value,
        "character_pose": scene.character_pose,
        "camera_move": scene.camera_move.value,
        "background_variant": scene.background_variant.value,
        "background_asset": scene.background_asset,
        "background_url": background_url,
        "character_url": character_url,
        "pose_sequence": pose_sequence,
        "overlay_urls": overlay_urls,
        "animation": animation,
        "visual_profile": visual_profile,
        "grade": {"shadow": 0x0A1630, "highlight": 0xFFC38A, "strength": 0.85},
        "width": width,
        "height": height,
    }


def _browser_rss_bytes() -> int:
    """Suma la memoria residente de los procesos Chromium de Playwright.

    Returns:
        Bytes de RSS, o 0 si ``psutil`` no está disponible. La detección es una
        heurística: busca procesos de Chromium cuyo ``cmdline`` menciona
        ``playwright``.
    """
    try:
        import psutil
    except ModuleNotFoundError:
        LOGGER.debug("psutil no disponible; no se mide la memoria del navegador")
        return 0

    total = 0
    for process in psutil.process_iter(["name", "cmdline", "memory_info"]):
        try:
            name = (process.info["name"] or "").lower()
            if not name.startswith(("chrome", "chromium", "headless_shell")):
                continue
            cmdline = " ".join(process.info["cmdline"] or []).lower()
            if "playwright" not in cmdline:
                continue
            memory = process.info["memory_info"]
            if memory is not None:
                total += memory.rss
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return total


def _webgl_diagnostics(page: object) -> dict[str, object]:
    """Lee la información del contexto WebGL del navegador.

    Args:
        page: Página de Playwright con la escena ya inicializada.

    Returns:
        Diccionario con disponibilidad, vendor, renderer y versión. Si la
        lectura falla devuelve ``{"ok": False, "error": ...}``.
    """
    script = """
    (() => {
      const canvas = document.querySelector('canvas');
      if (!canvas) return { ok: false, error: 'sin canvas' };
      const gl = canvas.getContext('webgl2') || canvas.getContext('webgl');
      if (!gl) return { ok: false, error: 'sin contexto WebGL' };
      const debug = gl.getExtension('WEBGL_debug_renderer_info');
      return {
        ok: true,
        version: gl.getParameter(gl.VERSION),
        vendor: debug ? gl.getParameter(debug.UNMASKED_VENDOR_WEBGL) : gl.getParameter(gl.VENDOR),
        renderer: debug ? gl.getParameter(debug.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER),
        maxTexture: gl.getParameter(gl.MAX_TEXTURE_SIZE),
      };
    })()
    """
    try:
        return page.evaluate(script)  # type: ignore[attr-defined]
    except Exception as exc:  # nunca debe tumbar el render
        return {"ok": False, "error": str(exc)}


def _open_page(browser: object, base_url: str, width: int, height: int) -> object:
    """Abre la página del renderizador y espera a que cargue Three.js.

    Args:
        browser: Navegador de Playwright.
        base_url: URL base del servidor de plantillas.
        width: Ancho del viewport.
        height: Alto del viewport.

    Returns:
        La página lista para recibir escenas.

    Raises:
        RenderError: Si la página no termina de cargar sus módulos.
    """
    page = browser.new_page(  # type: ignore[attr-defined]
        viewport={"width": width, "height": height},
        device_scale_factor=1,
    )
    page.goto(f"{base_url}/templates/index.html", wait_until="load")
    try:
        page.wait_for_function("window.__booted === true", timeout=BOOT_TIMEOUT_MS)
    except Exception as exc:
        raise RenderError(
            "index.html no terminó de cargar Three.js (vendorizado en "
            f"lib/vendor/three.module.js): {exc}"
        ) from exc
    return page


def _render_scene(
    page: object,
    scene: Scene,
    output_dir: Path,
    fps: int,
    width: int,
    height: int,
    stats: dict[str, object] | None = None,
    *,
    character_id: str,
    root: Path,
    catalog: dict[str, object],
    visual_profile: str = DEFAULT_VISUAL_PROFILE,
    animation: dict[str, object] | None = None,
) -> Path:
    """Captura todos los frames de una escena.

    Args:
        page: Página de Playwright ya cargada.
        scene: Escena con la duración real fijada por el TTS.
        output_dir: Carpeta destino de los PNG.
        fps: Frames por segundo.
        width: Ancho del frame.
        height: Alto del frame.
        stats: Diccionario opcional donde dejar métricas de la escena.
        character_id: Personaje canónico del vídeo.
        root: Raíz del repositorio servida por HTTP.
        catalog: Catálogo de assets cargado.
        visual_profile: Perfil visual (``low``, ``medium`` o ``high``).

    Returns:
        La carpeta con los frames.

    Raises:
        RenderError: Si la escena no se inicializa o falla un frame.
    """
    for stale in output_dir.glob("frame_*.png"):
        stale.unlink()

    init_started = time.monotonic()
    payload = _scene_payload(
        scene,
        width,
        height,
        character_id=character_id,
        root=root,
        catalog=catalog,
        visual_profile=visual_profile,
        animation=animation,
    )
    page.evaluate("(payload) => window.__initScene(payload)", payload)  # type: ignore[attr-defined]

    try:
        page.wait_for_function("window.__sceneReady === true", timeout=SCENE_READY_TIMEOUT_MS)  # type: ignore[attr-defined]
    except Exception as exc:
        reason = page.evaluate("() => window.__lastRenderError")  # type: ignore[attr-defined]
        raise RenderError(f"Escena {scene.id}: no quedó lista ({reason}): {exc}") from exc

    init_sec = time.monotonic() - init_started
    total_frames = frame_count(scene.duration_sec, fps)
    clip = {"x": 0, "y": 0, "width": width, "height": height}
    capture_started = time.monotonic()

    # Verifica que la página enrutó al constructor correcto y no a un fallback.
    rendered_template = page.evaluate("() => window.__lastTemplate")  # type: ignore[attr-defined]
    expected_template = scene.template.value
    if rendered_template != expected_template:
        reason = page.evaluate("() => window.__lastRenderError")  # type: ignore[attr-defined]
        raise RenderError(
            f"Escena {scene.id}: se pidió la plantilla {expected_template!r} y la página "
            f"usó {rendered_template!r} ({reason})"
        )
    if stats is not None:
        stats["template"] = rendered_template
        stats["assets"] = page.evaluate("() => window.__assetReport")  # type: ignore[attr-defined]

    for index in range(total_frames):
        instant = index / fps
        ok = page.evaluate("(t) => window.__renderFrame(t)", instant)  # type: ignore[attr-defined]
        if not ok:
            reason = page.evaluate("() => window.__lastRenderError")  # type: ignore[attr-defined]
            raise RenderError(f"Escena {scene.id}, frame {index}: {reason}")

        page.screenshot(  # type: ignore[attr-defined]
            path=str(output_dir / FRAME_PATTERN.format(index=index)),
            type="png",
            clip=clip,
        )

    capture_sec = time.monotonic() - capture_started
    if stats is not None:
        stats.update(
            {
                "scene_id": scene.id,
                "frames": total_frames,
                "init_sec": round(init_sec, 3),
                "capture_sec": round(capture_sec, 3),
                "sec_per_frame": round(capture_sec / max(total_frames, 1), 4),
            }
        )

    LOGGER.info(
        "Escena %02d renderizada: %d frames (%.2f s a %d fps) en %s",
        scene.id,
        total_frames,
        scene.duration_sec,
        fps,
        output_dir,
    )
    return output_dir


def render_frames(
    script: VideoScript,
    frames_root: Path,
    *,
    fps: int = DEFAULT_FPS,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    memory_limit_gb: float = DEFAULT_MEMORY_LIMIT_GB,
    visual_profile: str = DEFAULT_VISUAL_PROFILE,
    animations: dict[int, dict[str, object]] | None = None,
) -> dict[int, Path]:
    """Renderiza todas las escenas del guion y devuelve sus carpetas de frames.

    Args:
        script: Guion validado, con las duraciones ya ajustadas por el TTS.
        frames_root: Carpeta raíz de frames (``frames/``).
        fps: Frames por segundo.
        width: Ancho del vídeo en píxeles.
        height: Alto del vídeo en píxeles.
        memory_limit_gb: Umbral de RSS del navegador a partir del cual se
            reinicia Chromium entre escenas.
        visual_profile: Perfil visual (``low``, ``medium`` o ``high``).

    Returns:
        Diccionario ``{scene.id: carpeta_de_frames}``.

    Raises:
        RenderError: Si Playwright no está instalado o una escena falla.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ModuleNotFoundError as exc:
        raise RenderError(
            "Playwright no está instalado. Ejecuta: pip install -r requirements.txt "
            "y python -m playwright install chromium --with-deps"
        ) from exc

    limit_bytes = int(memory_limit_gb * 1024**3)
    root = _repo_root()
    ensure_dir(frames_root)
    line = build_timeline(script.scenes, fps)
    catalog = load_catalog()

    server, base_url = start_static_server(root)
    result: dict[int, Path] = {}
    scene_stats: list[dict[str, object]] = []
    render_started = time.monotonic()
    browser_restarts = 0

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(args=list(BROWSER_ARGS))
            page = _open_page(browser, base_url, width, height)
            webgl: dict[str, object] = {"ok": False, "error": "no medido"}

            for scene, span in zip(script.scenes, line.spans, strict=False):
                output_dir = ensure_dir(Path(frames_root) / f"scene_{scene.id:03d}")
                stats: dict[str, object] = {"frames": span.frame_count}
                _render_scene(
                    page,
                    scene,
                    output_dir,
                    fps,
                    width,
                    height,
                    stats,
                    character_id=script.character,
                    root=root,
                    catalog=catalog,
                    visual_profile=visual_profile,
                    animation=(animations or {}).get(scene.id),
                )
                stats["start_sec"] = span.start_sec
                scene_stats.append(stats)
                result[scene.id] = output_dir

                # El canvas existe a partir de la primera escena: se mide aquí.
                if webgl.get("error") == "no medido":
                    webgl = _webgl_diagnostics(page)
                    LOGGER.info(
                        "WebGL: %s / %s",
                        webgl.get("vendor", "desconocido"),
                        webgl.get("renderer", "desconocido"),
                    )

                rss = _browser_rss_bytes()
                if rss:
                    LOGGER.debug(
                        "Memoria del navegador tras la escena %02d: %.2f GB",
                        scene.id,
                        rss / 1024**3,
                    )
                if rss > limit_bytes:
                    LOGGER.warning(
                        "El navegador usa %.2f GB (> %.2f GB): se reinicia antes de "
                        "la siguiente escena",
                        rss / 1024**3,
                        memory_limit_gb,
                    )
                    browser.close()
                    browser = playwright.chromium.launch(args=list(BROWSER_ARGS))
                    page = _open_page(browser, base_url, width, height)
                    browser_restarts += 1

            browser.close()
    finally:
        server.shutdown()
        server.server_close()

    elapsed = time.monotonic() - render_started
    diagnostics = {
        "fps": fps,
        "resolution": f"{width}x{height}",
        "visual_profile": visual_profile,
        "frames_total": sum(int(s["frames"]) for s in scene_stats),
        "render_sec": round(elapsed, 2),
        "sec_per_frame": round(elapsed / max(sum(int(s["frames"]) for s in scene_stats), 1), 4),
        "browser_args": list(BROWSER_ARGS),
        "browser_restarts": browser_restarts,
        "webgl": webgl,
        "scenes": scene_stats,
        "timeline_total_sec": line.total_sec,
    }
    (Path(frames_root) / "render_diag.json").write_text(
        json.dumps(diagnostics, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    LOGGER.info(
        "Render completado (%s): %d escenas, %d frames en %.1f s (%.3f s/frame)",
        visual_profile,
        len(result),
        diagnostics["frames_total"],
        elapsed,
        diagnostics["sec_per_frame"],
    )
    return result
