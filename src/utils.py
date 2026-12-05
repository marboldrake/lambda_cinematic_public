"""Utilidades transversales del pipeline de generación de Shorts.

El módulo no depende de librerías de terceros de forma obligatoria:
``python-dotenv`` se importa de forma perezosa para que el mismo código funcione
en CI (sin ``.env``) y en local (con ``.env``).

Uso típico en ``src/main.py``::

    from src.utils import (
        get_audio_duration,
        load_dotenv_file,
        ensure_dir,
        setup_logging,
        validate_runtime_env,
    )

    setup_logging()
    load_dotenv_file()
    validate_runtime_env()
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Final

__all__ = [
    "ConfigError",
    "DEFAULT_DATE_FORMAT",
    "DEFAULT_LOG_FORMAT",
    "REQUIRED_ENV_VARS",
    "ensure_dir",
    "get_audio_duration",
    "get_bool_env",
    "get_env",
    "get_int_env",
    "get_required_env",
    "load_dotenv_file",
    "setup_logging",
    "validate_runtime_env",
]

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

#: Formato de log exigido por el proyecto.
DEFAULT_LOG_FORMAT: Final[str] = "[%(asctime)s] %(levelname)s %(name)s: %(message)s"
DEFAULT_DATE_FORMAT: Final[str] = "%Y-%m-%d %H:%M:%S"

#: Variables de entorno sin las que el pipeline no puede arrancar.
REQUIRED_ENV_VARS: Final[tuple[str, ...]] = ("GEMINI_API_KEY",)

_FFPROBE_TIMEOUT_SEC: Final[int] = 60

_TRUE_VALUES: Final[frozenset[str]] = frozenset({"1", "true", "t", "yes", "y", "on", "si", "sí"})
_FALSE_VALUES: Final[frozenset[str]] = frozenset({"0", "false", "f", "no", "n", "off"})


class ConfigError(RuntimeError):
    """Falta una variable de entorno obligatoria o su valor no es válido."""


def _resolve_level(level: int | str) -> int:
    """Convierte un nivel de logging en su entero equivalente.

    Args:
        level: Nivel como entero (``logging.DEBUG``) o como nombre
            (``"INFO"``, ``"debug"``).

    Returns:
        El nivel numérico de ``logging``.

    Raises:
        ConfigError: Si el nombre del nivel no existe.
    """
    if isinstance(level, int):
        return level

    numeric = logging.getLevelName(level.strip().upper())
    if not isinstance(numeric, int):
        raise ConfigError(f"Nivel de logging desconocido: {level!r}")
    return numeric


def setup_logging(level: int | str = logging.INFO) -> None:
    """Configura el logging raíz con el formato del proyecto.

    Es idempotente: cada llamada reemplaza la configuración previa, de modo que
    no se duplican handlers si el módulo se importa varias veces.

    Args:
        level: Nivel mínimo a emitir. Por defecto ``logging.INFO``.
    """
    logging.basicConfig(
        level=_resolve_level(level),
        format=DEFAULT_LOG_FORMAT,
        datefmt=DEFAULT_DATE_FORMAT,
        force=True,
    )


def load_dotenv_file(path: str | Path = ".env") -> bool:
    """Carga variables desde un ``.env`` local, si existe.

    En GitHub Actions el archivo no existe y la función es un no-op silencioso:
    los valores llegan como variables de entorno del runner.

    Args:
        path: Ruta del archivo ``.env``. Relativa al directorio de trabajo.

    Returns:
        ``True`` si el archivo existía y se cargó; ``False`` en caso contrario.
    """
    dotenv_path = Path(path)
    if not dotenv_path.is_file():
        return False

    try:
        from dotenv import load_dotenv
    except ModuleNotFoundError:
        LOGGER.warning("python-dotenv no está instalado; se ignora %s", dotenv_path)
        return False

    # override=False: lo que ya viene del entorno (CI, shell) tiene prioridad.
    load_dotenv(dotenv_path=dotenv_path, override=False)
    LOGGER.info("Variables de entorno cargadas desde %s", dotenv_path)
    return True


def get_env(name: str, *, default: str | None = None) -> str | None:
    """Lee una variable de entorno y normaliza el valor.

    Args:
        name: Nombre de la variable.
        default: Valor devuelto si la variable falta o está vacía.

    Returns:
        El valor sin espacios en los extremos, o ``default`` si la variable no
        está definida o está vacía.
    """
    raw = os.environ.get(name)
    if raw is None:
        return default

    value = raw.strip()
    return value or default


def get_required_env(name: str) -> str:
    """Lee una variable de entorno obligatoria.

    Args:
        name: Nombre de la variable.

    Returns:
        El valor de la variable, ya normalizado.

    Raises:
        ConfigError: Si la variable no está definida o está vacía.
    """
    value = get_env(name)
    if value is None:
        raise ConfigError(
            f"Falta la variable de entorno obligatoria {name!r}. "
            f"En local, defínela en .env; en GitHub, como secret del repositorio."
        )
    return value


def get_int_env(name: str, default: int) -> int:
    """Lee una variable de entorno entera.

    Args:
        name: Nombre de la variable.
        default: Valor usado si la variable falta o está vacía.

    Returns:
        El valor entero.

    Raises:
        ConfigError: Si el valor no es un entero válido.
    """
    raw = get_env(name)
    if raw is None:
        return default

    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"La variable {name!r} debe ser un entero, no {raw!r}.") from exc


def get_bool_env(name: str, *, default: bool = False) -> bool:
    """Lee una variable de entorno booleana.

    Reconoce ``1/true/yes/on`` y ``0/false/no/off`` (sin distinguir mayúsculas).

    Args:
        name: Nombre de la variable.
        default: Valor usado si la variable falta o está vacía.

    Returns:
        El valor booleano.

    Raises:
        ConfigError: Si el valor no es un booleano reconocible.
    """
    raw = get_env(name)
    if raw is None:
        return default

    normalized = raw.lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False

    raise ConfigError(
        f"La variable {name!r} debe ser un booleano reconocible, no {raw!r}. "
        f"Valores admitidos: 1/0, true/false, yes/no, on/off."
    )


def validate_runtime_env(required: Sequence[str] = REQUIRED_ENV_VARS) -> None:
    """Valida que todas las variables obligatorias estén presentes.

    Informa de todas las que faltan de una vez, en lugar de fallar una por una.

    Args:
        required: Nombres de variables a comprobar.

    Raises:
        ConfigError: Si falta alguna variable de la lista.
    """
    missing = [name for name in required if get_env(name) is None]
    if not missing:
        LOGGER.debug("Variables de entorno obligatorias presentes: %s", ", ".join(required))
        return

    raise ConfigError(
        "Faltan variables de entorno obligatorias: "
        + ", ".join(missing)
        + ". Configúralas como secrets del repositorio o en un .env local."
    )


def ensure_dir(path: str | Path) -> Path:
    """Crea un directorio (y sus padres) si no existe.

    Args:
        path: Ruta del directorio, absoluta o relativa al directorio actual.

    Returns:
        La ruta absoluta y resuelta del directorio.

    Raises:
        NotADirectoryError: Si la ruta existe y no es un directorio.
    """
    directory = Path(path).expanduser()
    if directory.exists() and not directory.is_dir():
        raise NotADirectoryError(f"{directory} existe y no es un directorio")
    directory.mkdir(parents=True, exist_ok=True)
    return directory.resolve()


def get_audio_duration(path: str | Path) -> float:
    """Obtiene la duración de un archivo de audio o vídeo con ``ffprobe``.

    Args:
        path: Ruta del archivo a inspeccionar.

    Returns:
        Duración en segundos, como ``float`` (p. ej. ``39.842``).

    Raises:
        FileNotFoundError: Si el archivo no existe.
        RuntimeError: Si ``ffprobe`` no está disponible, falla o devuelve un
            valor no numérico.
    """
    media_path = Path(path)
    if not media_path.is_file():
        raise FileNotFoundError(f"No existe el archivo de audio: {media_path}")

    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        raise RuntimeError(
            "ffprobe no está disponible en PATH. Instala FFmpeg: "
            "https://ffmpeg.org/download.html (en ubuntu-latest ya viene incluido)."
        )

    command: list[str] = [
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]

    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            timeout=_FFPROBE_TIMEOUT_SEC,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"ffprobe agotó el tiempo en {media_path}") from exc

    if completed.returncode != 0:
        error = completed.stderr.strip() or "sin salida en stderr"
        raise RuntimeError(f"ffprobe falló para {media_path}: {error}")

    raw_duration = completed.stdout.strip()
    try:
        return float(raw_duration)
    except ValueError as exc:
        raise RuntimeError(
            f"ffprobe no devolvió una duración numérica para {media_path}: {raw_duration!r}"
        ) from exc
