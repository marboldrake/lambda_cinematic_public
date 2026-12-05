"""Subtítulos animados y rótulo de cierre a partir de los tiempos reales.

``edge-tts`` devuelve, además del audio, un evento ``WordBoundary`` por palabra
con su instante de entrada y su duración. Con esos tiempos se generan dos cosas:

* **Subtítulos** en grupos de 2-4 palabras: entrada con rebote, palabra activa
  resaltada y contorno grueso para que se lean sobre cualquier fondo.
* **Rótulo de cierre**: la pregunta final del guion aparece arriba, letra a
  letra, durante la escena de cierre.

El mismo dato (``caption_payload`` / ``closing_title_payload``) alimenta la
composición con Remotion y el ``.ass`` del compositor FFmpeg, así que los dos
caminos producen el mismo texto con los mismos tiempos.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

try:  # Ejecución como módulo: python -m src.main
    from src.models import VideoScript
    from src.timeline import Timeline
except ModuleNotFoundError:  # Ejecución directa: python src/main.py
    from models import VideoScript  # type: ignore[no-redef]
    from timeline import Timeline  # type: ignore[no-redef]

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

#: Tipografía del subtítulo (los .ttf viven en ``assets/fonts``).
FONT_NAME: Final[str] = "Montserrat"
#: Peso usado para el rótulo de cierre.
TITLE_FONT_WEIGHT: Final[str] = "Black"
#: Nombre de familia que resuelve fontconfig para el peso Black.
TITLE_FONT_NAME: Final[str] = "Montserrat Black"

FONT_SIZE: Final[int] = 72
OUTLINE: Final[int] = 6
SHADOW: Final[int] = 2
MARGIN_V: Final[int] = 470
TITLE_FONT_SIZE: Final[int] = 58
TITLE_MARGIN_V: Final[int] = 150
#: Milisegundos entre la aparición de una letra y la siguiente del rótulo.
TITLE_STAGGER_SEC: Final[float] = 0.035
#: Longitud máxima del rótulo de cierre.
TITLE_MAX_CHARS: Final[int] = 80

#: Colores ASS en formato &HAABBGGRR.
COLOR_ACTIVE: Final[str] = "&H0000E5FF"  # amarillo (BGR: BB=00, GG=E5, RR=FF)
COLOR_BASE: Final[str] = "&H00FFFFFF"
COLOR_OUTLINE: Final[str] = "&H00000000"

#: Caracteres máximos por línea y por grupo de subtítulo.
MAX_CHARS_PER_LINE: Final[int] = 20
MAX_LINES: Final[int] = 2
MAX_WORDS_PER_GROUP: Final[int] = 4
MAX_GROUP_SEC: Final[float] = 3.0
#: Longitud mínima de una palabra para poder destacarse.
MIN_HIGHLIGHT_LEN: Final[int] = 5
#: Puntuación mínima para destacar una palabra del grupo.
MIN_HIGHLIGHT_SCORE: Final[int] = 7

#: Palabras que nunca se destacan.
_STOPWORDS: Final[frozenset[str]] = frozenset(
    {
        "para", "pero", "porque", "cuando", "donde", "desde", "hasta", "sobre",
        "entre", "aunque", "mientras", "tambien", "también", "ademas", "además",
        "esto", "estos", "estas", "este", "esta", "esos", "esas", "aquel",
        "hacer", "hacemos", "tiene", "tienen", "tenemos", "puede", "pueden",
        "podemos", "solo", "sólo", "como", "muy", "mas", "más", "todo", "toda",
        "todos", "todas", "nada", "algo", "algunos", "aqui", "aquí", "alli",
        "allí", "cada", "otro", "otra", "otros", "otras", "mismo", "misma",
        "sigue", "sabes", "nunca", "siempre", "ahora", "entonces", "despues",
        "después", "antes", "durante", "contra", "hacia", "segun", "según",
        "quiza", "quizá", "tanto", "poco", "mucho", "mucha", "muchos", "muchas",
        "cosa", "cosas", "hace", "hacen", "seria", "sería", "estan",
        "están", "estaba", "estaban", "fuera", "fueron", "sido", "siendo",
    }
)

_QUESTION_RE: Final[re.Pattern[str]] = re.compile(r"[^.!?]*\?")

_ASS_HEADER: Final[str] = """[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,{font},{size},&H00FFFFFF,&H000000FF,{outline_color},&HA0000000,-1,0,0,0,100,100,1,0,1,{outline},{shadow},2,40,40,{margin_v},1
Style: Title,{title_font},{title_size},&H00FFFFFF,&H000000FF,{outline_color},&H80000000,-1,0,0,0,100,100,1.5,0,1,{outline},{shadow},8,60,60,{title_margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


@dataclass(frozen=True)
class Word:
    """Una palabra con su tiempo absoluto dentro del vídeo."""

    text: str
    start_sec: float
    end_sec: float


@dataclass(frozen=True)
class CaptionLine:
    """Un grupo de palabras que se muestra a la vez.

    ``highlight_index`` marca la única palabra que puede llevar el color de
    acento. Si es ``None``, el grupo entero se queda en el color base: no todas
    las palabras se destacan.

    ``anchor`` y ``vertical`` dicen dónde va el texto: ``top`` con la fracción
    de altura desde arriba, o ``bottom`` con la fracción desde abajo. Se calcula
    por escena para no tapar al personaje.
    """

    words: tuple[Word, ...]
    start_sec: float
    end_sec: float
    highlight_index: int | None = None
    anchor: str = "top"
    vertical: float = 0.12

    @property
    def text(self) -> str:
        """Texto plano del grupo."""
        return " ".join(word.text for word in self.words)


#: Zona del personaje en pantalla (fracción de altura): de la cabeza a los pies.
CHARACTER_TOP_FRACTION: Final[float] = 0.62
#: Franjas candidatas: (nombre, fracción central, fracción ocupada).
CAPTION_BANDS: Final[dict[str, tuple[float, float]]] = {
    "top": (0.10, 0.14),
    "upper": (0.30, 0.14),
    "bottom": (0.10, 0.12),
}
#: Fracción que ocupa el rótulo de cierre desde arriba.
TITLE_ZONE_BOTTOM: Final[float] = 0.32


def caption_band(scene_template: str, *, has_closing_title: bool = False) -> tuple[str, float]:
    """Elige la franja libre para los subtítulos de una escena.

    El personaje ocupa la mitad inferior, así que el texto va arriba. En la
    escena de cierre el rótulo letra a letra ocupa la franja superior, por lo que
    los subtítulos bajan lo justo para no chocar.

    Args:
        scene_template: Plantilla de la escena (``hook``, ``close``...).
        has_closing_title: Si la escena lleva rótulo de cierre arriba.

    Returns:
        ``(anchor, vertical)`` con la fracción de altura.
    """
    if has_closing_title or scene_template == "close":
        return "top", 0.36
    return "top", CAPTION_BANDS["top"][0]


def keywords_of(script: VideoScript) -> set[str]:
    """Extrae las palabras significativas del título y del gancho.

    Args:
        script: Guion del vídeo.

    Returns:
        Conjunto de palabras normalizadas que merecen acento en los subtítulos.
    """
    text = f"{script.title} {script.hook}"
    tokens = _normalize_for_match(text).split()
    return {token for token in tokens if len(token) >= MIN_HIGHLIGHT_LEN}


def pick_highlight(words: Sequence[Word], keywords: set[str]) -> int | None:
    """Elige la palabra que merece acento dentro de un grupo.

    La idea es que el amarillo no parpadee en cada palabra: se destaca una sola
    palabra por grupo y solo si es realmente relevante (aparece en el título o
    el gancho, o es larga o numérica).

    Args:
        words: Palabras del grupo.
        keywords: Palabras clave del vídeo.

    Returns:
        Índice de la palabra a destacar, o ``None`` si ninguna destaca.
    """
    best_index: int | None = None
    best_score = 0
    for index, word in enumerate(words):
        token = _normalize_for_match(word.text)
        if len(token) < MIN_HIGHLIGHT_LEN or token in _STOPWORDS:
            continue
        score = len(token)
        if token in keywords:
            score += 8
        if any(character.isdigit() for character in word.text):
            score += 4
        if score > best_score:
            best_index, best_score = index, score
    return best_index if best_score >= MIN_HIGHLIGHT_SCORE else None


@dataclass(frozen=True)
class ClosingTitle:
    """Pregunta final que se revela letra a letra en la parte superior."""

    text: str
    start_sec: float
    end_sec: float
    stagger_sec: float = TITLE_STAGGER_SEC


def load_words(path: Path) -> list[Word]:
    """Carga los tiempos de palabra guardados por el TTS.

    Args:
        path: Archivo ``scene_XX.words.json``.

    Returns:
        Lista de palabras ordenadas; vacía si el archivo no existe o está mal.
    """
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        LOGGER.warning("Tiempos de palabra ilegibles (%s): %s", path.name, exc)
        return []
    words: list[Word] = []
    for item in payload if isinstance(payload, list) else []:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text", "")).strip()
        if not text:
            continue
        words.append(
            Word(
                text=text,
                start_sec=float(item.get("start", 0.0)),
                end_sec=float(item.get("end", item.get("start", 0.0))),
            )
        )
    return words


def _escape(text: str) -> str:
    """Limpia el texto para un diálogo ASS."""
    cleaned = text.replace("{", "(").replace("}", ")").replace("\\", "/")
    return " ".join(unicodedata.normalize("NFC", cleaned).split())


def group_words(
    words: Sequence[Word],
    *,
    max_words: int = MAX_WORDS_PER_GROUP,
    max_chars: int = MAX_CHARS_PER_LINE * MAX_LINES,
    max_sec: float = MAX_GROUP_SEC,
) -> list[list[Word]]:
    """Agrupa palabras en subtítulos legibles.

    Args:
        words: Palabras con tiempos.
        max_words: Máximo de palabras por grupo.
        max_chars: Máximo de caracteres por grupo.
        max_sec: Duración máxima de un grupo.

    Returns:
        Lista de grupos (cada uno, una lista de palabras).
    """
    groups: list[list[Word]] = []
    current: list[Word] = []

    for word in words:
        if not current:
            current = [word]
            continue
        candidate = [*current, word]
        length = len(" ".join(w.text for w in candidate))
        duration = candidate[-1].end_sec - candidate[0].start_sec
        if length > max_chars or len(candidate) > max_words or duration > max_sec:
            groups.append(current)
            current = [word]
        else:
            current = candidate

    if current:
        groups.append(current)
    return groups


def build_captions(
    words: Sequence[Word],
    *,
    scene_start_sec: float,
    scene_end_sec: float,
    keywords: set[str] | None = None,
    anchor: str = "top",
    vertical: float = 0.12,
) -> list[CaptionLine]:
    """Convierte las palabras de una escena en grupos de subtítulo absolutos.

    Args:
        words: Palabras relativas al inicio de la escena.
        scene_start_sec: Instante absoluto en el que empieza la escena.
        scene_end_sec: Instante absoluto en el que termina la escena.
        keywords: Palabras del título y del gancho, para elegir el acento.
        anchor: Franja donde colocar el texto (``top`` o ``bottom``).
        vertical: Fracción de altura desde el borde elegido.

    Returns:
        Grupos con tiempos absolutos y recortados a la escena.
    """
    absolute = [
        Word(
            text=word.text,
            start_sec=min(max(scene_start_sec + word.start_sec, scene_start_sec), scene_end_sec),
            end_sec=min(max(scene_start_sec + word.end_sec, scene_start_sec), scene_end_sec),
        )
        for word in words
    ]
    groups = group_words(absolute)
    accent_words = keywords if keywords is not None else set()
    lines: list[CaptionLine] = []
    for group in groups:
        if not group:
            continue
        start = group[0].start_sec
        end = max(group[-1].end_sec, start + 0.2)
        lines.append(
            CaptionLine(
                words=tuple(group),
                start_sec=start,
                end_sec=min(end, scene_end_sec),
                highlight_index=pick_highlight(group, accent_words),
                anchor=anchor,
                vertical=vertical,
            )
        )
    return lines


def fallback_captions(script: VideoScript, timeline: Timeline) -> list[CaptionLine]:
    """Genera grupos por escena cuando no hay tiempos de palabra.

    Args:
        script: Guion del vídeo.
        timeline: Línea temporal central.

    Returns:
        Grupos aproximados: la narración completa de cada escena.
    """
    accent_words = keywords_of(script)
    lines: list[CaptionLine] = []
    for scene, span in zip(script.scenes, timeline.spans, strict=False):
        tokens = scene.narration.split()
        count = max(len(tokens), 1)
        step = span.duration_sec / count
        timed = [
            Word(
                text=token,
                start_sec=span.start_sec + index * step,
                end_sec=span.start_sec + (index + 1) * step,
            )
            for index, token in enumerate(tokens)
        ]
        for group in group_words(timed):
            start = group[0].start_sec
            end = max(group[-1].end_sec, start + 0.2)
            lines.append(
                CaptionLine(
                    words=tuple(group),
                    start_sec=start,
                    end_sec=end,
                    highlight_index=pick_highlight(group, accent_words),
                )
            )
    return lines


def closing_title(script: VideoScript, timeline: Timeline) -> ClosingTitle | None:
    """Extrae la pregunta de cierre y su ventana temporal.

    Toma la última frase interrogativa de la narración de la escena final y, si
    no hay ninguna, la narración completa. El rótulo aparece al principio de la
    escena de cierre y se queda hasta el final del vídeo.

    Args:
        script: Guion del vídeo.
        timeline: Línea temporal central.

    Returns:
        El rótulo, o ``None`` si no hay escena de cierre o texto utilizable.
    """
    if not script.scenes:
        return None

    last_scene = script.scenes[-1]
    span = timeline.span_for(last_scene.id)
    narration = " ".join(last_scene.narration.split())

    matches = _QUESTION_RE.findall(narration)
    text = matches[-1].strip() if matches else narration
    if not text:
        return None

    if len(text) > TITLE_MAX_CHARS:
        cut = text[:TITLE_MAX_CHARS]
        if " " in cut:
            cut = cut[: cut.rfind(" ")]
        text = cut.rstrip(" ,;:") + "…"

    start = span.start_sec + min(0.6, span.duration_sec * 0.15)
    end = max(span.end_sec, start + 1.0)
    stagger = min(TITLE_STAGGER_SEC, 1.8 / max(len(text), 1))
    return ClosingTitle(text=text, start_sec=start, end_sec=end, stagger_sec=stagger)


def _ass_time(seconds: float) -> str:
    """Formatea segundos al formato de tiempo de ASS (``H:MM:SS.cc``)."""
    total = max(seconds, 0.0)
    hours = int(total // 3600)
    minutes = int((total % 3600) // 60)
    secs = total % 60
    return f"{hours:d}:{minutes:02d}:{secs:05.2f}"


def _wrap_group(line: CaptionLine) -> list[str]:
    """Parte el grupo en una o dos líneas equilibradas."""
    text = " ".join(word.text for word in line.words)
    if len(text) <= MAX_CHARS_PER_LINE:
        return [text]

    words = text.split()
    best_index = 1
    best_difference = float("inf")
    for split in range(1, len(words)):
        first = len(" ".join(words[:split]))
        second = len(" ".join(words[split:]))
        difference = abs(first - second)
        if difference < best_difference:
            best_difference = difference
            best_index = split
    return [" ".join(words[:best_index]), " ".join(words[best_index:])]


def _animated_text(line: CaptionLine, active: int) -> str:
    """Compone el texto del grupo con la palabra activa resaltada.

    Solo se colorea la palabra marcada como importante; el resto se queda en el
    color base aunque sea la que suena en ese instante (así no todo parpadea en
    amarillo).

    Args:
        line: Grupo de palabras.
        active: Índice de la palabra activa dentro del grupo.

    Returns:
        Texto ASS con las etiquetas de override necesarias.
    """
    pieces: list[str] = []
    for index, word in enumerate(line.words):
        safe = _escape(word.text)
        if index == line.highlight_index and index == active:
            pieces.append(
                f"{{\\c{COLOR_ACTIVE}\\fscx110\\fscy110\\bord7}}{safe}"
                f"{{\\c{COLOR_BASE}\\fscx100\\fscy100\\bord{OUTLINE}}}"
            )
        elif index == active:
            pieces.append(f"{{\\fscx104\\fscy104}}{safe}{{\\fscx100\\fscy100}}")
        else:
            pieces.append(safe)

    joined = " ".join(pieces)
    wrapped = _wrap_group(line)
    if len(wrapped) == 1:
        return joined
    first_line = wrapped[0]
    if first_line and joined.startswith(first_line):
        return joined[: len(first_line)] + "\\N" + joined[len(first_line) :].lstrip()
    return joined


def build_ass(
    lines: Sequence[CaptionLine],
    output_path: Path,
    *,
    width: int,
    height: int,
    font: str = FONT_NAME,
    font_size: int = FONT_SIZE,
    title: ClosingTitle | None = None,
) -> Path:
    """Escribe el ``.ass`` animado.

    Args:
        lines: Grupos de subtítulo con tiempos absolutos.
        output_path: Ruta del ``.ass``.
        width: Ancho de referencia.
        height: Alto de referencia.
        font: Familia tipográfica del subtítulo.
        font_size: Tamaño en píxeles a la resolución de referencia.
        title: Rótulo de cierre que se revela letra a letra.

    Returns:
        La ruta del archivo escrito.
    """
    events: list[str] = []
    for line in lines:
        if not line.words:
            continue
        total = max(len(line.words), 1)
        for index, word in enumerate(line.words):
            start = word.start_sec
            end = (
                line.words[index + 1].start_sec
                if index + 1 < total
                else max(line.end_sec, start + 0.15)
            )
            if end <= start:
                end = start + 0.12
            position = _position_tag(line, width=width, height=height)
            pop = (
                "{\\fscx78\\fscy78\\t(0,110,\\fscx104\\fscy104)\\t(110,200,\\fscx100\\fscy100)}"
                if index == 0
                else ""
            )
            events.append(
                f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Sub,,0,0,0,,"
                f"{position}{pop}{_animated_text(line, index)}"
            )

    if title is not None and title.text.strip():
        events.extend(_title_events(title))

    content = _ASS_HEADER.format(
        width=width,
        height=height,
        font=font,
        size=font_size,
        outline=OUTLINE,
        shadow=SHADOW,
        outline_color=COLOR_OUTLINE,
        margin_v=MARGIN_V,
        title_font=TITLE_FONT_NAME,
        title_size=TITLE_FONT_SIZE,
        title_margin_v=TITLE_MARGIN_V,
    ) + "\n".join(events) + "\n"
    output_path.write_text(content, encoding="utf-8", newline="\n")
    LOGGER.info("Subtítulos animados en %s (%d eventos)", output_path.name, len(events))
    return output_path


def _position_tag(line: CaptionLine, *, width: int, height: int) -> str:
    """Genera la etiqueta ASS que coloca el grupo en su franja segura.

    Args:
        line: Grupo de subtítulo con su franja.
        width: Ancho de referencia.
        height: Alto de referencia.

    Returns:
        Etiqueta ``\\an``/``\\pos`` lista para anteponer al texto.
    """
    if line.anchor == "bottom":
        y = int(height * (1.0 - line.vertical))
        return f"{{\\an2\\pos({width // 2},{y})}}"
    y = int(height * line.vertical)
    return f"{{\\an8\\pos({width // 2},{y})}}"


def _title_events(title: ClosingTitle) -> list[str]:
    """Genera los eventos del rótulo: una letra más por cada paso.

    Args:
        title: Rótulo con texto y ventana temporal.

    Returns:
        Lista de líneas ``Dialogue`` con el texto revelado de forma progresiva.
    """
    text = _escape(title.text)
    if not text:
        return []

    events: list[str] = []
    revealed = ""
    for index, char in enumerate(text):
        revealed += char
        start = title.start_sec + index * title.stagger_sec
        end = (
            title.start_sec + (index + 1) * title.stagger_sec
            if index + 1 < len(text)
            else title.end_sec
        )
        if end <= start:
            end = start + 0.05
        pop = "{\\fscx70\\fscy70\\t(0,120,\\fscx103\\fscy103)\\t(120,220,\\fscx100\\fscy100)}"
        events.append(
            f"Dialogue: 1,{_ass_time(start)},{_ass_time(end)},Title,,0,0,0,,"
            f"{pop}{revealed}"
        )
    return events


def drop_title_duplicates(
    lines: Sequence[CaptionLine], title: ClosingTitle | None
) -> list[CaptionLine]:
    """Quita los subtítulos que repiten el rótulo de cierre.

    Cuando la pregunta final ya se muestra arriba, volver a leerla abajo sobra:
    se eliminan los grupos que caen dentro de la ventana del rótulo y cuyo texto
    forma parte de él.

    Args:
        lines: Grupos de subtítulo.
        title: Rótulo de cierre, si lo hay.

    Returns:
        Los grupos que no duplican el rótulo.
    """
    if title is None:
        return list(lines)

    title_text = _normalize_for_match(title.text)
    kept: list[CaptionLine] = []
    for line in lines:
        inside = title.start_sec - 0.05 <= line.start_sec <= title.end_sec
        text = _normalize_for_match(" ".join(word.text for word in line.words))
        if inside and text and text in title_text:
            continue
        kept.append(line)
    return kept


def _normalize_for_match(text: str) -> str:
    """Deja solo letras y espacios, en minúsculas, para comparar textos."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join("".join(ch if ch.isalnum() else " " for ch in plain).split())


def caption_payload(lines: Sequence[CaptionLine]) -> list[dict[str, object]]:
    """Serializa los subtítulos para el compositor de Remotion.

    Args:
        lines: Grupos de subtítulo.

    Returns:
        Lista de dicts con tiempos y palabras.
    """
    return [
        {
            "startSec": round(line.start_sec, 3),
            "endSec": round(line.end_sec, 3),
            "highlight": line.highlight_index,
            "anchor": line.anchor,
            "vertical": round(line.vertical, 4),
            "words": [
                {
                    "text": word.text,
                    "startSec": round(word.start_sec, 3),
                    "endSec": round(word.end_sec, 3),
                }
                for word in line.words
            ],
        }
        for line in lines
    ]


def closing_title_payload(title: ClosingTitle | None) -> dict[str, object] | None:
    """Serializa el rótulo de cierre para Remotion.

    Args:
        title: Rótulo calculado, o ``None``.

    Returns:
        Diccionario con texto, tiempos y cadencia, o ``None``.
    """
    if title is None:
        return None
    return {
        "text": title.text,
        "startSec": round(title.start_sec, 3),
        "endSec": round(title.end_sec, 3),
        "staggerSec": round(title.stagger_sec, 4),
    }


def build_from_words(
    script: VideoScript,
    timeline: Timeline,
    words_by_scene: Mapping[int, Sequence[Word]],
) -> list[CaptionLine]:
    """Construye los subtítulos de todo el vídeo.

    Args:
        script: Guion del vídeo.
        timeline: Línea temporal central.
        words_by_scene: ``{scene_id: palabras}`` leídas del TTS.

    Returns:
        Grupos de subtítulo de todo el vídeo; si no hay tiempos reales se usa la
        aproximación por escena.
    """
    if not words_by_scene:
        LOGGER.warning("Sin tiempos de palabra: subtítulos aproximados por escena")
        return fallback_captions(script, timeline)

    accent_words = keywords_of(script)
    lines: list[CaptionLine] = []
    for scene in script.scenes:
        span = timeline.span_for(scene.id)
        words = list(words_by_scene.get(scene.id, ()))
        if not words:
            continue
        anchor, vertical = caption_band(
            scene.template.value,
            has_closing_title=scene.template.value == "close",
        )
        lines.extend(
            build_captions(
                words,
                scene_start_sec=span.start_sec,
                scene_end_sec=span.end_sec,
                keywords=accent_words,
                anchor=anchor,
                vertical=vertical,
            )
        )
    if not lines:
        LOGGER.warning("Tiempos de palabra vacíos: subtítulos aproximados por escena")
        return fallback_captions(script, timeline)
    return lines
