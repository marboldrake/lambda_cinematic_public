"""Control de calidad técnico de cada vídeo generado.

Valida el MP4 antes de dar la producción por buena: contenedor, códecs,
resolución, fps, duración, audio, decodificación, negros, silencio y presencia
de metadatos y subtítulos. Usa solo FFprobe y FFmpeg: nada pesado que instalar.

Lo que **no** mide: calidad narrativa o estética. Eso es subjetivo y este módulo
solo emite veredictos técnicos verificables.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

EXPECTED_WIDTH: Final[int] = 1080
EXPECTED_HEIGHT: Final[int] = 1920
EXPECTED_FPS: Final[float] = 24.0
FPS_TOLERANCE: Final[float] = 0.5
MIN_SIZE_BYTES: Final[int] = 150_000
DURATION_TOLERANCE_SEC: Final[float] = 3.0
BLACK_RATIO_MAX: Final[float] = 0.5
SILENCE_RATIO_MAX: Final[float] = 0.85
FFMPEG_TIMEOUT_SEC: Final[float] = 600.0

#: Comprobaciones cuya ausencia invalida el vídeo.
CRITICAL_CHECKS: Final[frozenset[str]] = frozenset(
    {
        "file_exists",
        "file_size",
        "video_codec",
        "audio_codec",
        "resolution",
        "frame_rate",
        "duration",
        "audio_stream",
        "decodes",
    }
)


@dataclass
class Check:
    """Resultado de una comprobación individual."""

    name: str
    passed: bool
    detail: str
    critical: bool = False


@dataclass
class QualityReport:
    """Informe técnico de un vídeo."""

    video: str
    passed: bool = False
    checks: list[Check] = field(default_factory=list)
    metrics: dict[str, float | int | str] = field(default_factory=dict)
    generated_at: str = ""

    def add(self, name: str, passed: bool, detail: str) -> None:
        """Añade una comprobación marcando si es crítica.

        Args:
            name: Identificador de la comprobación.
            passed: Si pasó.
            detail: Explicación legible del resultado.
        """
        self.checks.append(Check(name=name, passed=passed, detail=detail,
                                 critical=name in CRITICAL_CHECKS))

    def finalize(self) -> QualityReport:
        """Calcula el veredicto: falla si alguna comprobación crítica falla."""
        self.passed = all(check.passed for check in self.checks if check.critical)
        self.generated_at = datetime.now(UTC).isoformat(timespec="seconds")
        return self

    @property
    def failures(self) -> list[str]:
        """Nombres de las comprobaciones que fallaron."""
        return [check.name for check in self.checks if not check.passed]

    def to_dict(self) -> dict[str, object]:
        """Serializa el informe a JSON-serializable."""
        return {
            "video": self.video,
            "passed": self.passed,
            "generated_at": self.generated_at,
            "metrics": self.metrics,
            "checks": [asdict(check) for check in self.checks],
            "failures": self.failures,
        }


def _binary(name: str) -> str | None:
    """Busca un ejecutable de FFmpeg en el PATH."""
    return shutil.which(name)


def probe_media(path: Path) -> dict[str, object]:
    """Ejecuta ``ffprobe`` y devuelve su JSON.

    Args:
        path: Archivo de vídeo.

    Returns:
        Diccionario con ``streams`` y ``format``.

    Raises:
        RuntimeError: Si ffprobe falta o falla.
    """
    ffprobe = _binary("ffprobe")
    if ffprobe is None:
        raise RuntimeError("ffprobe no está en PATH")
    completed = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=FFMPEG_TIMEOUT_SEC,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"ffprobe falló: {completed.stderr.strip()[:300]}")
    return json.loads(completed.stdout or "{}")


def _ffmpeg_scan(path: Path, args: Sequence[str]) -> str:
    """Ejecuta FFmpeg con filtros de análisis y devuelve el stderr.

    Args:
        path: Archivo de vídeo.
        args: Argumentos extra de FFmpeg (filtros).

    Returns:
        El stderr completo, donde FFmpeg escribe los eventos detectados.

    Raises:
        RuntimeError: Si ffmpeg no está disponible o falla.
    """
    ffmpeg = _binary("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError("ffmpeg no está en PATH")
    completed = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostats", "-i", str(path), *args, "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=False,
        timeout=FFMPEG_TIMEOUT_SEC,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"ffmpeg falló al analizar: {completed.stderr.strip()[-300:]}")
    return completed.stderr


def _parse_black(stderr: str) -> tuple[float, int]:
    """Suma los tramos negros detectados por ``blackdetect``."""
    total = 0.0
    count = 0
    for line in stderr.splitlines():
        if "black_start:" not in line or "black_end:" not in line:
            continue
        try:
            start = float(line.split("black_start:")[1].split()[0])
            end = float(line.split("black_end:")[1].split()[0])
        except (IndexError, ValueError):
            continue
        total += max(end - start, 0.0)
        count += 1
    return total, count


def _parse_silence(stderr: str) -> float:
    """Suma los tramos de silencio detectados por ``silencedetect``."""
    total = 0.0
    started: float | None = None
    for line in stderr.splitlines():
        if "silence_start:" in line:
            try:
                started = float(line.split("silence_start:")[1].split()[0])
            except (IndexError, ValueError):
                started = None
        elif "silence_end:" in line and started is not None:
            try:
                end = float(line.split("silence_end:")[1].split()[0])
            except (IndexError, ValueError):
                continue
            total += max(end - started, 0.0)
            started = None
    return total


def validate_video(
    video_path: Path,
    *,
    expected_duration_sec: float,
    metadata_path: Path | None = None,
    subtitles_path: Path | None = None,
    captions_count: int | None = None,
    fps: float = EXPECTED_FPS,
) -> QualityReport:
    """Valida técnicamente un vídeo y devuelve el informe.

    Args:
        video_path: MP4 a validar.
        expected_duration_sec: Duración que debería tener según la timeline.
        metadata_path: ``metadata.txt`` asociado.
        subtitles_path: ``.ass`` usado para quemar subtítulos (compositor FFmpeg).
        captions_count: Grupos de subtítulo quemados (compositor Remotion); si se
            indica y es mayor que cero, el check de subtítulos pasa.
        fps: Frames por segundo esperados.

    Returns:
        El informe, con ``passed`` a ``False`` si algo crítico falla.
    """
    path = Path(video_path)
    report = QualityReport(video=str(path))

    if not path.is_file():
        report.add("file_exists", False, "el archivo no existe")
        return report.finalize()

    size = path.stat().st_size
    report.metrics["size_bytes"] = size
    report.add("file_exists", True, f"{path.name} ({size} bytes)")
    report.add("file_size", size >= MIN_SIZE_BYTES, f"{size} bytes (mínimo {MIN_SIZE_BYTES})")

    try:
        info = probe_media(path)
    except Exception as exc:  # ffprobe ausente o contenedor roto
        report.add("probe", False, f"ffprobe no pudo leer el archivo: {exc}")
        return report.finalize()

    streams = info.get("streams", []) or []
    fmt = info.get("format", {}) or {}
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    if video is None:
        report.add("video_codec", False, "no hay pista de vídeo")
    else:
        report.metrics["video_codec"] = str(video.get("codec_name", ""))
        report.add("video_codec", video.get("codec_name") == "h264",
                   f"codec={video.get('codec_name')} pix_fmt={video.get('pix_fmt')}")
        report.metrics["width"] = int(video.get("width", 0) or 0)
        report.metrics["height"] = int(video.get("height", 0) or 0)
        report.add("resolution",
                   video.get("width", 0) >= EXPECTED_WIDTH
                   and video.get("height", 0) >= EXPECTED_HEIGHT,
                   f"{video.get('width')}x{video.get('height')} "
                   f"(mínimo {EXPECTED_WIDTH}x{EXPECTED_HEIGHT})")

        rate = str(video.get("r_frame_rate", "0/1"))
        try:
            num, den = rate.split("/")
            measured_fps = float(num) / float(den or 1)
        except (ValueError, ZeroDivisionError):
            measured_fps = 0.0
        report.metrics["fps"] = round(measured_fps, 3)
        report.add("frame_rate", abs(measured_fps - fps) <= FPS_TOLERANCE,
                   f"{rate} = {measured_fps:.2f} fps (esperado {fps})")

    if audio is None:
        report.add("audio_codec", False, "no hay pista de audio")
        report.add("audio_stream", False, "no hay pista de audio")
    else:
        report.metrics["audio_codec"] = str(audio.get("codec_name", ""))
        report.add("audio_codec", audio.get("codec_name") == "aac",
                   f"codec={audio.get('codec_name')} sr={audio.get('sample_rate')} ch={audio.get('channels')}")
        report.add("audio_stream", True,
                   f"{audio.get('channels')} canales a {audio.get('sample_rate')} Hz")

    try:
        duration = float(fmt.get("duration", 0.0) or 0.0)
    except (TypeError, ValueError):
        duration = 0.0
    report.metrics["duration_sec"] = round(duration, 3)
    report.add(
        "duration",
        abs(duration - expected_duration_sec) <= DURATION_TOLERANCE_SEC,
        f"{duration:.2f} s (esperado {expected_duration_sec:.2f} ± {DURATION_TOLERANCE_SEC})",
    )

    try:
        _ffmpeg_scan(path, ["-v", "error"])
        report.add("decodes", True, "decodificación completa sin errores")
    except Exception as exc:
        report.add("decodes", False, f"la decodificación falló: {exc}")

    try:
        black_sec, black_segments = _parse_black(
            _ffmpeg_scan(path, ["-vf", "blackdetect=d=1.0:pix_th=0.10"])
        )
        ratio = black_sec / duration if duration else 1.0
        report.metrics["black_seconds"] = round(black_sec, 2)
        report.metrics["black_segments"] = black_segments
        report.add("black_frames", ratio <= BLACK_RATIO_MAX,
                   f"{black_sec:.2f} s en negro ({ratio:.0%}) en {black_segments} tramo(s)")
    except Exception as exc:
        report.add("black_frames", False, f"no se pudo analizar el negro: {exc}")

    try:
        silence_sec = _parse_silence(
            _ffmpeg_scan(path, ["-af", "silencedetect=noise=-45dB:d=3"])
        )
        ratio = silence_sec / duration if duration else 1.0
        report.metrics["silence_seconds"] = round(silence_sec, 2)
        report.add("silence", ratio <= SILENCE_RATIO_MAX,
                   f"{silence_sec:.2f} s de silencio ({ratio:.0%})")
    except Exception as exc:
        report.add("silence", False, f"no se pudo analizar el silencio: {exc}")

    if metadata_path is not None:
        exists = Path(metadata_path).is_file()
        detail = "metadata.txt presente" if exists else "falta metadata.txt"
        report.add("metadata", exists, detail)
    if subtitles_path is not None:
        exists = Path(subtitles_path).is_file()
        report.add("subtitles", exists, "subtítulos .ass presentes" if exists else "faltan subtítulos")
    if captions_count is not None:
        report.metrics["captions"] = captions_count
        report.add(
            "subtitles",
            captions_count > 0,
            f"{captions_count} grupos de subtítulo quemados",
        )

    return report.finalize()


def save_report(report: QualityReport, path: Path) -> Path:
    """Escribe el informe en JSON.

    Args:
        report: Informe a persistir.
        path: Ruta del JSON de salida.

    Returns:
        La ruta escrita.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return path


def log_report(report: QualityReport) -> None:
    """Registra el informe en el log con el nivel adecuado.

    Args:
        report: Informe a registrar.
    """
    if report.passed:
        LOGGER.info("Calidad OK: %s", report.video)
        return
    LOGGER.error(
        "Calidad FALLIDA en %s: %s", report.video, ", ".join(report.failures) or "sin detalles"
    )
