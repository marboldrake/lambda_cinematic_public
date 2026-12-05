"""Cliente de Gemini que produce guiones con plan de assets, música y fecha.

Flujo: se construye una instrucción de sistema con el *catálogo real* de assets
del repositorio (nombres, no rutas) y el perfil de canal activo; se pide a Gemini
un JSON con la forma de :class:`~src.models.VideoScript`; se valida con Pydantic
y, después, se comprueba que cada asset nombrado existe de verdad
(:mod:`src.asset_validation`). Cualquier fallo se reintenta con backoff.

Cada respuesta válida se guarda en ``state/ai_cache`` para no volver a consumir
la API por el mismo prompt (ver :mod:`src.ai_cache`).
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Final

from google import genai
from google.genai import types
from pydantic import ValidationError
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

try:  # Ejecución como módulo: python -m src.main
    from src import ai_cache
    from src.asset_catalog import load_catalog, prompt_digest
    from src.asset_validation import AssetPlanError, check_assets
    from src.channels import Channel, load_channel
    from src.models import (
        MAX_SCENES,
        MAX_TITLE_LEN,
        MIN_SCENES,
        BackgroundVariant,
        BassStyle,
        CameraMove,
        CharacterEmotion,
        ChordVoicing,
        LeadInstrument,
        MusicEnding,
        MusicGenre,
        MusicKey,
        MusicScale,
        PadStyle,
        PercussionStyle,
        Template,
        VideoScript,
    )
except ModuleNotFoundError:  # Ejecución directa: python src/main.py
    import ai_cache  # type: ignore[no-redef]
    from asset_catalog import load_catalog, prompt_digest  # type: ignore[no-redef]
    from asset_validation import AssetPlanError, check_assets  # type: ignore[no-redef]
    from channels import Channel, load_channel  # type: ignore[no-redef]
    from models import (  # type: ignore[no-redef]
        MAX_SCENES,
        MAX_TITLE_LEN,
        MIN_SCENES,
        BackgroundVariant,
        BassStyle,
        CameraMove,
        CharacterEmotion,
        ChordVoicing,
        LeadInstrument,
        MusicEnding,
        MusicGenre,
        MusicKey,
        MusicScale,
        PadStyle,
        PercussionStyle,
        Template,
        VideoScript,
    )

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

#: Modelo por defecto. Se puede cambiar sin tocar código con ``GEMINI_MODEL``.
DEFAULT_MODEL: Final[str] = "gemini-3.5-flash"

#: Reintentos ante fallo de red, de la API o de validación del JSON.
MAX_ATTEMPTS: Final[int] = 3
WAIT_MULTIPLIER_SEC: Final[float] = 1.0
WAIT_MIN_SEC: Final[float] = 2.0
WAIT_MAX_SEC: Final[float] = 30.0

#: Días por delante en los que Gemini debe programar la publicación.
PUBLISH_MIN_DAYS: Final[int] = 1
PUBLISH_MAX_DAYS: Final[int] = 7

#: Efectos que se listan por grupo en el prompt (el resto se resume como "+N").
SFX_IN_PROMPT_PER_GROUP: Final[int] = 40


class GeminiConfigError(RuntimeError):
    """Falta la API key de Gemini o su valor es inutilizable."""


class ScriptGenerationError(RuntimeError):
    """Gemini devolvió algo que no se puede convertir en un ``VideoScript``."""


def _model_name() -> str:
    """Devuelve el modelo configurado, con ``GEMINI_MODEL`` como override."""
    return os.environ.get("GEMINI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL


def _build_client() -> genai.Client:
    """Crea el cliente de Gemini a partir de ``GEMINI_API_KEY``.

    Returns:
        Cliente síncrono listo para ``client.models.generate_content``.

    Raises:
        GeminiConfigError: Si la variable de entorno no existe o está vacía.
    """
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise GeminiConfigError(
            "Falta GEMINI_API_KEY. En local, defínela en .env; en GitHub, como "
            "secret del repositorio (Settings > Secrets and variables > Actions)."
        )
    return genai.Client(api_key=api_key)


def _catalog_digest() -> str:
    """Resume el catálogo una sola vez por proceso."""
    return prompt_digest(load_catalog(), max_sfx=SFX_IN_PROMPT_PER_GROUP)


def _channel_rules(channel: Channel) -> str:
    """Traduce el perfil de canal a reglas legibles para el modelo."""
    lines: list[str] = [f"CANAL ACTIVO: {channel.name} ({channel.id})."]

    if channel.topic_domain:
        lines.append(
            f"Temática obligatoria del canal: {channel.topic_domain}. Si el tema pedido "
            "se sale de ella, enmárcalo dentro de la temática."
        )
    if channel.locked_character:
        lines.append(
            f"El personaje es SIEMPRE '{channel.locked_character}': úsalo en el campo "
            "'character' y no propongas otro."
        )
    else:
        lines.append(
            "Puedes elegir cualquier personaje del catálogo para este vídeo; el mismo "
            "personaje protagoniza todo el vídeo."
        )
    if channel.background_families:
        lines.append(
            "Fondos permitidos (solo estas familias): "
            + ", ".join(channel.background_families)
        )
    if channel.sfx_groups:
        lines.append(
            "Grupos de efectos permitidos: " + ", ".join(channel.sfx_groups)
        )
    if channel.overlay_groups:
        lines.append(
            "Grupos de overlays permitidos: " + ", ".join(channel.overlay_groups)
        )
    return "\n".join(lines)


def build_system_instruction(channel: Channel, digest: str) -> str:
    """Compone la instrucción de sistema (rol + reglas + catálogo + esquema).

    Args:
        channel: Perfil de canal activo.
        digest: Resumen del catálogo de assets.

    Returns:
        La instrucción completa.
    """
    today = datetime.now(UTC)
    earliest = (today + timedelta(days=PUBLISH_MIN_DAYS)).strftime("%Y-%m-%d")
    latest = (today + timedelta(days=PUBLISH_MAX_DAYS)).strftime("%Y-%m-%d")

    genres = ", ".join(item.value for item in MusicGenre)
    keys = ", ".join(item.value for item in MusicKey)
    scales = ", ".join(item.value for item in MusicScale)
    chords = ", ".join(item.value for item in ChordVoicing)
    percussion = ", ".join(item.value for item in PercussionStyle)
    bass = ", ".join(item.value for item in BassStyle)
    lead = ", ".join(item.value for item in LeadInstrument)
    pad = ", ".join(item.value for item in PadStyle)
    endings = ", ".join(item.value for item in MusicEnding)

    return f"""
Eres guionista y director de YouTube Shorts virales: ritmo rápido, tensión
creciente, frases cortas y un final que invita a comentar. Escribes en español
neutro y decides también la puesta en escena (assets) y la música.

{_channel_rules(channel)}

ESTRUCTURA NARRATIVA OBLIGATORIA (cinco bloques, en este orden)
1. hook      — escena 1. Frase de máximo 10 palabras que genera curiosidad.
               PROHIBIDO empezar con "En este vídeo...".
2. context   — escena 2. Sitúa el escenario y da el dato que hace falta.
3. development — una o más escenas que desarrollan la historia.
4. climax    — al menos una escena del pico de tensión (el giro o el momento
               más fuerte). Debe existir siempre.
5. close     — última escena. Cierre con pregunta o llamada a la acción.
Genera entre {MIN_SCENES} y {MAX_SCENES} escenas en total y usa las CINCO
plantillas (hook, context, development, climax, close).

NARRACIÓN
- Duración total entre 30 y 45 segundos a ~2.5 palabras por segundo.
- Español neutro, directo, enérgico. Sin muletillas.

CATÁLOGO DE ASSETS DISPONIBLES (usa EXACTAMENTE estos identificadores)
{digest}

REGLAS DEL PLAN DE ASSETS
1. 'character': un identificador de PERSONAJES. Elige el que encaje con la
   historia (o el fijo del canal si lo hay).
2. Cada escena lleva 'background_asset' del catálogo de FONDOS y 'character_pose'
   de las poses del personaje elegido. Usa al menos DOS fondos distintos y al
   menos TRES poses distintas en el vídeo.
   COHERENCIA ARTÍSTICA: todos los fondos del vídeo deben ser de la MISMA familia
   (todas las escenas de 'nature/...', o todas de 'city/...', etc.), variando la
   variante concreta para que la escena cambie sin parecer otro vídeo. Por
   ejemplo: nature/nature_1, nature/nature_4, nature/nature_7.
3. 'overlays' (0 a 2 por escena): solo cuando aporten (un logo, un gráfico de
   finanzas, un icono de IA). Nunca inventes un identificador.
4. 'sfx_cues': entre 2 y 6 en todo el vídeo. Colócalos en momentos de movimiento
   o de golpe narrativo (una entrada, una transición, el clímax). Cada efecto
   lleva 'asset' (del catálogo), 'at_sec' (segundo dentro de la escena),
   'duration_sec' (recorte deseado; null para usar el archivo completo) y 'gain'
   (0.05-1.5). Los efectos NO deben tapar la voz: gain moderado.
5. 'character_emotion' (neutral, surprised, angry, happy, thinking) describe el
   tono; 'character_pose' es la imagen concreta que se dibuja.
6. 'camera_move' (dolly_in, pan_left, pan_right, shake, static, zoom_out): al
   menos 3 distintos y nunca dos escenas seguidas con el mismo.
7. 'duration_sec' por escena: mayor que 0 y como máximo 20.

MÚSICA (eres el director musical: decide la identidad sonora de ESTE vídeo)
Rellena 'music' pensando en lo que cuenta la historia, no en una plantilla:
- 'genre': {genres}. Elige la familia que encaje (catástrofe → cinematic;
  tecnología → electronic; misterio → mystery; curiosidad ligera → corporate o
  ambient).
- 'emotion' y 'atmosphere': 1-4 palabras cada una, en español.
- 'bpm' (60-190): rápido para acción, lento para tensión o misterio.
- 'key_root' ({keys}) y 'scale' ({scales}): la tonalidad cambia el color; menor
  para tensión, mayor para descubrimiento, dorian/frigio para épica oscura.
- 'progression': entre 2 y 8 grados de la escala (0=tónica, 6=séptimo grado),
  sin repetir el mismo grado seguido. Ejemplos: [0,5,3,4], [0,3,4,0], [0,6,5,4].
- 'chords': {chords}; 'percussion': {percussion}; 'bass_style': {bass};
  'lead': {lead}; 'pad': {pad}.
- 'melody_density' (0-1): poca melodía en misterio, más en tecnología.
- 'harmonic_rhythm_bars' (1-4): cada cuántos compases cambia el acorde.
- 'energy', 'tension', 'brightness' (0-1).
- 'impact_positions': hasta 6 posiciones relativas (0-1) de golpes musicales
  (suele coincidir con el clímax).
- 'phase_energy': energía objetivo de cada fase {{"hook", "context",
  "development", "climax", "close"}}, todas 0-1. El clímax debe ser el máximo.
- 'ending': {endings}. 'resolve' si el cierre es tranquilo, 'cut' si es seco,
  'riser' si termina en suspenso.
- 'variation_seed': entero distinto en cada vídeo (no lo repitas entre vídeos).

Dos vídeos de la misma tanda deben sonar a dos canciones distintas, no a la
misma canción con otro volumen.

PUBLICACIÓN
Hoy es {today.strftime("%Y-%m-%d")} (UTC). Elige la mejor fecha y hora para
publicar este Short entre {earliest} y {latest} y escribe 'publish_at_utc' como
fecha ISO 8601 en UTC terminada en Z (por ejemplo "2026-06-01T18:30:00Z").
Indica también 'ideal_publish_time_utc' ("18:30 UTC") y
'ideal_publish_time_canarias' (la misma hora en Canarias, indicando si es UTC+0
o UTC+1).

FORMATO DE SALIDA
Devuelve EXCLUSIVAMENTE un objeto JSON válido, sin markdown, sin comentarios y
sin campos adicionales:

{{
  "title": "string, máximo {MAX_TITLE_LEN} caracteres",
  "description": "string, descripción para YouTube con 3-8 hashtags al final",
  "hook": "string, misma frase que la narración de la escena 1",
  "character": "abogado",
  "scenes": [
    {{
      "id": 1,
      "template": "hook",
      "duration_sec": 3.5,
      "narration": "texto narrado en la escena",
      "character_emotion": "surprised",
      "character_pose": "sorprendido",
      "camera_move": "dolly_in",
      "background_variant": "gradient",
      "background_asset": "nature/nature_3",
      "overlays": [],
      "sfx_cues": [
        {{"asset": "extras/mixkit_air_woosh_1489", "at_sec": 0.2, "duration_sec": 1.2, "gain": 0.8}}
      ]
    }}
  ],
  "music": {{
    "genre": "cinematic",
    "emotion": "tensión creciente",
    "atmosphere": "oscura y épica",
    "bpm": 92,
    "key_root": "D",
    "scale": "minor",
    "progression": [0, 5, 3, 4],
    "chords": "triads",
    "percussion": "cinematic",
    "bass_style": "sub",
    "lead": "bell",
    "pad": "dark",
    "melody_density": 0.3,
    "harmonic_rhythm_bars": 2,
    "energy": 0.7,
    "tension": 0.9,
    "brightness": 0.25,
    "impact_positions": [0.15, 0.68],
    "phase_energy": {{
      "hook": 0.55,
      "context": 0.4,
      "development": 0.6,
      "climax": 0.95,
      "close": 0.3
    }},
    "ending": "resolve",
    "variation_seed": 7
  }},
  "publish_at_utc": "2026-06-01T18:30:00Z",
  "ideal_publish_time_utc": "18:30 UTC",
  "ideal_publish_time_canarias": "18:30 (Canarias, UTC+1)"
}}

VALORES PERMITIDOS (usa exactamente estas cadenas)
- template: {", ".join(t.value for t in Template)}
- character_emotion: {", ".join(e.value for e in CharacterEmotion)}
- camera_move: {", ".join(m.value for m in CameraMove)}
- background_variant: {", ".join(b.value for b in BackgroundVariant)}
- music.genre: {genres}
- music.key_root: {keys}
- music.scale: {scales}
- music.chords: {chords}
- music.percussion: {percussion}
- music.bass_style: {bass}
- music.lead: {lead}
- music.pad: {pad}
- music.ending: {endings}

RESTRICCIONES QUE SE VALIDAN AUTOMÁTICAMENTE
- Escena 1 = hook, escena 2 = context, última escena = close, y al menos un
  climax. Deben aparecer las cinco plantillas.
- Entre {MIN_SCENES} y {MAX_SCENES} escenas; 'duration_sec' > 0 y <= 20.
- Al menos 2 fondos distintos, 3 poses distintas, 3 emociones distintas y 3
  movimientos de cámara distintos, nunca dos iguales seguidos.
- Entre 2 y 6 efectos de sonido en total.
- Todos los identificadores de assets deben existir en el catálogo.
""".strip()


def _build_user_prompt(
    topic: str | None,
    history: Sequence[str] | None,
    *,
    avoid_assets: Sequence[str] = (),
    style_hint: str = "",
) -> str:
    """Compone el mensaje de usuario con tema, histórico y assets ya usados.

    Args:
        topic: Tema pedido. ``None`` o vacío deja que Gemini elija.
        history: Títulos ya publicados, para no repetirlos.
        avoid_assets: Fondos u otros assets ya usados en esta tanda; el vídeo
            nuevo debe usar otros.
        style_hint: Nota adicional de estilo (por ejemplo, para el vídeo 2).

    Returns:
        El prompt listo para enviar.
    """
    lines: list[str] = []

    if topic and topic.strip():
        lines.append(f"Tema obligatorio del Short: {topic.strip()}.")
    else:
        lines.append(
            "Elige tú un tema nuevo que funcione como Short viral dentro de la "
            "temática del canal. No pidas confirmación."
        )

    recent = [item.strip() for item in (history or []) if item and item.strip()]
    if recent:
        lines += ["", "TEMAS YA PUBLICADOS (no los repitas ni los reformules):"]
        lines.extend(f"- {item}" for item in recent[-15:])

    avoided = [item.strip() for item in avoid_assets if item and item.strip()]
    if avoided:
        lines += ["", "YA USADOS EN ESTA MISMA TANDA (no los repitas):"]
        lines.extend(f"- {item}" for item in avoided)

    if style_hint:
        lines += ["", f"AJUSTE DE ESTA ENTREGA: {style_hint}"]

    lines += ["", "Devuelve solo el objeto JSON del guion, cumpliendo todas las reglas."]
    return "\n".join(lines)


@retry(
    reraise=True,
    stop=stop_after_attempt(MAX_ATTEMPTS),
    wait=wait_exponential(
        multiplier=WAIT_MULTIPLIER_SEC, min=WAIT_MIN_SEC, max=WAIT_MAX_SEC
    ),
    retry=retry_if_exception_type(ScriptGenerationError),
    before_sleep=before_sleep_log(LOGGER, logging.WARNING),
)
def _request_script(
    client: genai.Client,
    prompt: str,
    *,
    system_instruction: str,
    channel: Channel,
) -> VideoScript:
    """Hace una llamada a Gemini y devuelve el guion validado.

    Args:
        client: Cliente ya construido.
        prompt: Mensaje de usuario.
        system_instruction: Instrucción de sistema completa.
        channel: Perfil de canal para validar los assets.

    Returns:
        El guion validado y con los assets canonicalizados.

    Raises:
        ScriptGenerationError: Si la API falla, la respuesta no es JSON, el JSON
            no cumple el esquema o algún asset no existe. Tenacity lo reintenta.
    """
    key = ai_cache.cache_key(_model_name(), system_instruction, prompt)
    cached = ai_cache.load(key)
    if cached is not None:
        try:
            return check_assets(
                VideoScript.model_validate(cached), load_catalog(), channel
            )
        except (ValidationError, AssetPlanError) as exc:
            LOGGER.warning("Entrada de caché inválida (%s); se regenera", exc)

    try:
        response = client.models.generate_content(
            model=_model_name(),
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
            ),
        )
    except Exception as exc:  # errores de red, cuota, 5xx o modelo inexistente
        raise ScriptGenerationError(f"Fallo al llamar a Gemini: {exc}") from exc

    raw_text = (response.text or "").strip()
    if not raw_text:
        raise ScriptGenerationError(
            "Gemini devolvió una respuesta vacía (posible bloqueo por seguridad)."
        )

    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ScriptGenerationError(
            f"La respuesta no es JSON válido: {exc}. Inicio: {raw_text[:200]!r}"
        ) from exc

    if not isinstance(payload, dict):
        raise ScriptGenerationError(
            f"Se esperaba un objeto JSON y llegó {type(payload).__name__}."
        )

    try:
        script = VideoScript.model_validate(payload)
    except ValidationError as exc:
        raise ScriptGenerationError(
            f"El JSON no cumple el esquema del guion: {exc}"
        ) from exc

    try:
        script = check_assets(script, load_catalog(), channel)
    except AssetPlanError as exc:
        raise ScriptGenerationError(f"Plan de assets no válido: {exc}") from exc

    ai_cache.save(key, script.model_dump(mode="json"))
    return script


def generate_video_script(
    topic: str | None = None,
    history: Sequence[str] | None = None,
    *,
    channel: Channel | None = None,
    avoid_assets: Sequence[str] = (),
    style_hint: str = "",
) -> VideoScript:
    """Genera y valida el guion de un Short.

    Args:
        topic: Tema concreto. Si es ``None`` o está vacío, Gemini elige uno.
        history: Títulos o temas ya publicados, para evitar repeticiones.
        channel: Perfil de canal; si falta se carga el de ``CHANNEL``.
        avoid_assets: Assets que el nuevo vídeo no debe reutilizar.
        style_hint: Nota de estilo para esta entrega.

    Returns:
        Un :class:`~src.models.VideoScript` validado.

    Raises:
        GeminiConfigError: Si falta ``GEMINI_API_KEY`` o el perfil de canal.
        ScriptGenerationError: Si se agotan los reintentos sin guion válido.
    """
    active_channel = channel if channel is not None else load_channel()
    client = _build_client()
    system_instruction = build_system_instruction(active_channel, _catalog_digest())
    prompt = _build_user_prompt(
        topic, history, avoid_assets=avoid_assets, style_hint=style_hint
    )

    LOGGER.info(
        "Solicitando guion a %s (canal=%s, tema=%s, histórico=%d, evitar=%d assets)",
        _model_name(),
        active_channel.id,
        topic or "automático",
        len(history or []),
        len(avoid_assets),
    )

    script = _request_script(
        client,
        prompt,
        system_instruction=system_instruction,
        channel=active_channel,
    )
    LOGGER.info(
        "Guion recibido: %r (%d escenas, personaje %s, %d efectos, publicación %s)",
        script.title,
        len(script.scenes),
        script.character,
        sum(len(scene.sfx_cues) for scene in script.scenes),
        script.publish_at_utc or "sin programar",
    )
    return script
