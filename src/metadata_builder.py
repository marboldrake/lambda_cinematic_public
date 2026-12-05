"""Construcción del archivo de metadatos (.txt) que acompaña a cada vídeo.

El archivo es la ficha que se usa al subir a YouTube y para revisar a mano qué se
publicó: título, descripción, hashtags y la hora ideal de publicación en UTC y en
Canarias. El formato es fijo y lo consume el resto del pipeline, así que cualquier
cambio aquí rompe la subida.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from pathlib import Path
from typing import Final

try:  # Ejecución como módulo: python -m src.main
    from src.channels import Channel
    from src.models import VideoScript
    from src.utils import ensure_dir
except ModuleNotFoundError:  # Ejecución directa: python src/main.py
    from channels import Channel  # type: ignore[no-redef]
    from models import VideoScript  # type: ignore[no-redef]
    from utils import ensure_dir  # type: ignore[no-redef]

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

#: Mínimo de hashtags que se generan aunque la descripción no traiga ninguno.
MIN_HASHTAGS: Final[int] = 3
#: Máximo de hashtags que se escriben (YouTube no premia más y ensucia el texto).
MAX_HASHTAGS: Final[int] = 8
#: Longitud mínima de una palabra para considerarla candidata a hashtag.
MIN_WORD_LEN: Final[int] = 4

#: Hashtags ya presentes en la descripción: #seguido de letras, números o guion bajo.
_EXPLICIT_HASHTAG_RE: Final[re.Pattern[str]] = re.compile(r"#(\w+)", re.UNICODE)
_WORD_RE: Final[re.Pattern[str]] = re.compile(r"[^\W\d_]{4,}", re.UNICODE)

#: Palabras vacías que nunca sirven como hashtag en español.
_STOPWORDS: Final[frozenset[str]] = frozenset(
    {
        "para", "pero", "porque", "cuando", "donde", "desde", "hasta", "sobre",
        "entre", "aunque", "mientras", "tambien", "también", "ademas", "además",
        "esto", "estos", "estas", "este", "esta", "esos", "esas", "aquel",
        "hacer", "hacemos", "hacerlo", "tiene", "tienen", "tenemos", "puede",
        "pueden", "podemos", "solo", "sólo", "como", "muy", "mas",
        "más", "todo", "toda", "todos", "todas", "nada", "algo", "algunos",
        "aqui", "aquí", "alli", "allí", "cada", "otro", "otra",
        "otros", "otras", "mismo", "misma", "sigue", "sigues", "sabes", "sabia",
        "sabía", "nunca", "siempre", "ahora", "entonces", "despues", "después",
        "antes", "durante", "contra", "hacia", "segun", "según", "quiza",
        "quizá", "tanto", "poco", "mucho", "mucha", "muchos", "muchas",
    }
)


def _to_ascii(token: str) -> str:
    """Convierte un token a ASCII sin acentos y solo con caracteres de hashtag.

    Args:
        token: Palabra original, posiblemente con acentos o signos.

    Returns:
        El token normalizado en minúsculas, con letras, dígitos y ``_``.
    """
    decomposed = unicodedata.normalize("NFKD", token)
    without_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"[^0-9A-Za-z_]", "", without_marks).lower()


def build_hashtags(
    description: str, *, max_count: int = MAX_HASHTAGS
) -> list[str]:
    """Extrae y completa los hashtags que van al archivo de metadatos.

    Primero conserva los hashtags que ya vienen en la descripción y después
    rellena con palabras significativas de la propia descripción, sin repetir.

    Args:
        description: Descripción del vídeo generada por el modelo.
        max_count: Número máximo de hashtags a devolver.

    Returns:
        Lista de hashtags con ``#``, únicos y en orden de aparición.
    """
    hashtags: list[str] = []
    seen: set[str] = set()

    def add(candidate: str) -> None:
        normalized = _to_ascii(candidate)
        if not normalized or normalized in seen:
            return
        seen.add(normalized)
        hashtags.append(f"#{normalized}")

    for match in _EXPLICIT_HASHTAG_RE.finditer(description):
        if len(hashtags) >= max_count:
            return hashtags
        add(match.group(1))

    for word in _WORD_RE.findall(description):
        if len(hashtags) >= max_count:
            break
        if word.lower() in _STOPWORDS:
            continue
        add(word)

    return hashtags


def build_metadata_txt(
    script: VideoScript, output_path: Path, *, channel: Channel | None = None
) -> None:
    """Escribe el archivo de metadatos del guion en ``output_path``.

    El formato es exacto y estable: lo leen el resto del pipeline y la subida a
    YouTube. Se escribe siempre en UTF-8 y con saltos de línea ``\\n``.

    Args:
        script: Guion ya validado del que se toman título, descripción y horas.
        output_path: Ruta del ``.txt`` a generar. Si su directorio no existe, se
            crea.
        channel: Perfil de canal, solo para dejar constancia en la ficha.

    Raises:
        OSError: Si no se puede escribir el archivo.
    """
    target = Path(output_path)
    ensure_dir(target.parent if str(target.parent) else Path("."))

    hashtags = build_hashtags(script.description)
    hashtag_line = " ".join(hashtags) if hashtags else "#shorts"
    backgrounds = sorted({scene.background_asset for scene in script.scenes})

    content = (
        f"TÍTULO: {script.title}\n"
        "DESCRIPCIÓN:\n"
        f"{script.description}\n"
        "\n"
        "HASHTAGS:\n"
        f"{hashtag_line}\n"
        "\n"
        f"HORA_IDEAL_UTC: {script.ideal_publish_time_utc}\n"
        f"HORA_IDEAL_CANARIAS: {script.ideal_publish_time_canarias}\n"
        f"PUBLICACION_PROGRAMADA_UTC: {script.publish_at_utc or 'sin programar'}\n"
        f"CANAL: {channel.id if channel else 'sin canal'}\n"
        f"PERSONAJE: {script.character}\n"
        f"FONDOS: {', '.join(backgrounds)}\n"
        f"MUSICA: {script.music.genre.value} ({script.music.emotion}, "
        f"{script.music.atmosphere}) en {script.music.key_root.value} "
        f"{script.music.scale.value}, {script.music.bpm} bpm, "
        f"semilla {script.music.variation_seed}\n"
    )

    target.write_text(content, encoding="utf-8", newline="\n")
    LOGGER.info(
        "Metadatos escritos en %s (%d hashtags, %d bytes)",
        target,
        len(hashtags),
        len(content.encode("utf-8")),
    )
