# Cambios de la versión 2 (assets, Remotion, publicación programada)

Este documento responde, punto por punto, a la lista de cambios pedida en
`LAMBDA YOUTUBE AUTOMATIZATION.md`. Para cada punto: qué se hizo, dónde está el
código y cómo se activa o se desactiva.

## Resumen de lo pedido

| # | Petición | Estado | Dónde |
|---|----------|--------|-------|
| 1 | Instalar los skills de three.js | Hecho | `.claude/skills/threejs-*` |
| 2 | Catálogo de nombres de assets (personajes, audio, fondos, IA, marcas, finanzas) | Hecho | `assets/asset_catalog.json`, `assets/ASSET_NAMES.md` |
| 2b | Gemini elige assets y duraciones por escena | Hecho | `src/gemini_agent.py`, `src/models.py`, `src/asset_validation.py` |
| 2c | Música: Gemini redacta la configuración y se genera en local | Hecho | `src/music_generator.py` |
| 3 | Subtítulos llamativos con animaciones | Hecho | `src/captions.py`, `remotion/src/Captions.tsx` |
| 4 | Efectos de audio en planos de movimiento | Hecho | `SfxCue` por escena, `src/composer.py` |
| 5 | Remotion en lugar de FFmpeg | Hecho (con respaldo) | `remotion/`, `src/remotion_composer.py` |
| 6 | Assets y música distintos por vídeo de la tanda | Hecho | `src/main.py`, `src/script_provider.py` |
| 7 | Universalizar el workflow (un personaje por canal) | Hecho | `config/channels/*.json`, `src/channels.py` |
| 8 | Estructura Hook → Contexto → Desarrollo → Clímax → Cierre | Hecho | `src/models.py`, `templates/scene_context.js` |
| 9 | 24 fps y vertical 1080p como mínimo | Hecho (validado en QC) | `src/quality_control.py` |
| 10 | Conector YouTube con fecha/hora elegida por Gemini, desconectado | Hecho (apagado) | `src/youtube_uploader.py` |
| 11 | Aviso al terminar la ejecución programada | Hecho | `src/notifier.py`, workflow |

## 1. Skills de three.js

Se instalaron los 13 skills de <https://github.com/CloudAI-X/threejs-skills> en
`.claude/skills/` (ámbito de proyecto) junto con su licencia MIT.

Aviso de versión: los skills documentan **three.js r186**, mientras el proyecto
vendoriza **r160** (`lib/vendor/three.module.js`). El código usa solo API estable
entre ambas (renderer, escena, cámara, materiales básicos, texturas), así que se
mantiene r160 para no arriesgar el render; si se sube a r186, revisar
`HDRLoader`, `Timer` y `RenderPipeline` de los skills.

## 2. Catálogo de assets

`scripts/build_asset_catalog.py` recorre `assets/` y genera:

* `assets/asset_catalog.json`: inventario con identificadores estables.
* `assets/ASSET_NAMES.md`: solo nombres, legible.

Contenido medido: **10 personajes** (12 poses cada uno), **27 fondos** en 6
familias, **472 efectos de audio** con su duración real medida por `ffprobe`, y
**139 overlays** (IA, marcas, finanzas). El catálogo no se recalcula en cada
ejecución: se genera una vez (`python scripts/build_asset_catalog.py`) y el
workflow solo comprueba que exista (`--check`).

Los identificadores son los que consume el LLM y valida el pipeline. Ejemplos:

* personaje: `abogado`, `astonauta`, `guerro_romano`, `yo`
* pose: `explicativo`, `indicando`, `sorprendido`, `saludando`
* fondo: `nature/nature_3`, `city/city_2`, `apocaliptic/postapocalypce2/bright`
* efecto: `nature/mixkit_thunder_strike_in_storm_2405`
* overlay: `ia/ia_gpu`, `marcas_tecnologicas/tecnologia_nvidia`

### 2b. Plan de assets generado por Gemini

`VideoScript` incorpora, por escena, `background_asset`, `character_pose`,
`overlays` y `sfx_cues` (con `at_sec`, `duration_sec` y `gain`), además de un
bloque `music` y la fecha de publicación. El prompt incluye el catálogo real
(identificadores, no rutas) para que el modelo elija entre lo que existe.

La validación es en dos capas: Pydantic comprueba la forma; `asset_validation`
canonicaliza lo que se parece (`astronauta` → `astonauta`, `walking` →
`caminando`) y, si el asset no existe o el canal lo prohíbe, lanza un error que
provoca un reintento con el mensaje concreto.

Para no gastar IA dos veces por lo mismo hay caché en disco
(`state/ai_cache/`): la clave es el hash de modelo + instrucción + prompt y las
entradas válidas se reutilizan. Se desactiva con `AI_CACHE_DISABLE=true`.

## 2c. Música

`src/music_generator.py` traduce el bloque `music` del guion al
`music_config.json` que ya entendía el generador de Python del repositorio
(`assets/music/lambda_adaptive_music_test/music_generator.py`), lo escribe en el
directorio de trabajo del vídeo (nunca sobre el archivo original) y ejecuta el
generador. La curva `intensity_curve` se reescala a la duración real del vídeo
(que decide el TTS, no el guion). Requiere `numpy`; si falta, el vídeo se
produce sin música y se avisa en el log.

## 2d. Voz

Voz masculina, grave y narrativa: `es-CO-GonzaloNeural` con `TTS_PITCH="-10Hz"` y
`TTS_RATE="-5%"` (más lenta, más de narrador). Se eligió midiendo la frecuencia
fundamental mediana de todas las voces masculinas en español con
`scripts/probe_voice.py`:

| Voz | F0 mediana |
|-----|-----------|
| `es-CO-GonzaloNeural` | 97,6 Hz |
| `es-US-AlonsoNeural` | 99,7 Hz |
| `es-MX-JorgeNeural` | 103,9 Hz |
| `es-GQ-JavierNeural` | 107,4 Hz |
| `es-PE-AlexNeural` | 111,5 Hz |
| `es-ES-AlvaroNeural` (antes) | 121,2 Hz |

Con `-10Hz` la voz baja a ~92 Hz. Todo es configurable por entorno
(`TTS_VOICE`, `TTS_RATE`, `TTS_PITCH`) o por canal (`tts_voice` en
`config/channels/*.json`).

## 3. Subtítulos animados

`edge-tts` devuelve los tiempos de cada palabra (`boundary="WordBoundary"`) y se
guardan en `audio/scene_XX.words.json`. Con ellos:

* **Remotion** ([`remotion/src/Captions.tsx`](../remotion/src/Captions.tsx)):
  tipografía Montserrat Black (incluida en `assets/fonts`), palabras en blanco
  con contorno negro y **la palabra activa sobre una pastilla amarilla** con
  texto negro, entrada del grupo con rebote y micro-salto al activarse cada
  palabra. La caja de cada palabra reserva su espacio, así el texto no baila.
* **FFmpeg** ([`src/captions.py`](../src/captions.py)): mismo contenido en
  `.ass`, con Montserrat, contorno grueso y la palabra activa en amarillo y algo
  más grande (karaoke).

Los dos caminos leen el mismo `caption_payload`, así que el texto y los tiempos
coinciden.

### Rótulo de cierre

La última frase interrogativa del guion se extrae en
`captions.closing_title()` y aparece **arriba, letra a letra**, durante la escena
de cierre: caja redondeada con borde de acento, mayúsculas en Montserrat Black,
cada letra con su propio muelle y una cadencia calculada para que el texto se
complete antes del final. Los subtítulos que repetirían esa misma pregunta se
eliminan de la parte inferior (`drop_title_duplicates`).

* Remotion: [`remotion/src/ClosingTitle.tsx`](../remotion/src/ClosingTitle.tsx).
* FFmpeg: los mismos pasos como eventos `Title` del `.ass`.

## 4. Efectos de sonido

Cada escena puede llevar hasta 3 `sfx_cues`; el total del vídeo debe estar entre
2 y 6. El compositor los coloca en su segundo exacto, con ganancia y recorte
(`atrim`) ajustables, para que no tapen la voz.

## 5. Remotion

`remotion/` es un proyecto independiente con una composición (`Short`) que
ensambla los clips de escena, la voz, la música, los efectos y los subtítulos, y
codifica el `short.mp4`. Python (`src/remotion_composer.py`) publica los medios
en `remotion/public/run/<id>/` con enlaces duros y pasa las props en JSON.

Control con `COMPOSITOR`:

* `auto` (por defecto en el workflow): intenta Remotion y, si falla, cae a FFmpeg
  dejando el motivo en `work/compose_diag.json`.
* `remotion`: exige Remotion (falla si no puede).
* `ffmpeg`: camino clásico (concat + mezcla + `.ass` quemado).

FFmpeg sigue siendo necesario para convertir frames en clips y para el control
de calidad. Se ejecuta con `--concurrency=1` y `--x264-preset=veryfast` para no
saturar la CPU del runner aunque tarde más.

## 6. Dos vídeos, dos estéticas

El orquestador pasa al segundo vídeo la lista de fondos ya usados y su firma
musical, y verifica que no compartan ni fondos ni semilla musical
(`shared_assets`). Si los comparten, pide otro guion.

## 7. Canales

`config/channels/*.json` describe cada canal: personaje fijo (`locked_character`),
familias de fondos, grupos de efectos y de overlays permitidos, temática, voz y
duración objetivo. Se elige con `CHANNEL` (por defecto `what_if`).

* `what_if.json`: canal abierto, cualquier personaje y cualquier asset.
* `astronauta.json`: personaje fijo `astonauta`, solo fondos
  `apocaliptic`/`nature` y efectos tecnológicos/naturaleza.

Duplicar uno de ellos es todo lo necesario para abrir un canal nuevo.

## 8. Estructura narrativa

`Template` añade `context` y el validador exige: `hook` primero, `context`
segundo, `close` último, al menos un `climax` y las cinco plantillas presentes.
La nueva `templates/scene_context.js` enmarca el plano con corchetes y un velo
suave.

## 9. Formato

El control de calidad exige H.264, AAC, 24 fps y resolución **mínima**
1080x1920 (antes era igualdad estricta).

## 10. Publicación programada en YouTube

`src/youtube_uploader.py` usa `script.publish_at_utc` (fecha ISO 8601 en UTC que
elige Gemini, entre 1 y 7 días vista) y, si no sirve, la hora ideal de Canarias.
Sube en privado con `publishAt`, que es como YouTube programa un estreno.

Sigue **desconectado**: `UPLOAD_TO_YOUTUBE=false` en el workflow. Para
activarlo hacen falta los secretos `YT_CLIENT_ID`, `YT_CLIENT_SECRET` y
`YT_REFRESH_TOKEN`, y poner la variable a `true`. Las fechas elegidas se anotan
en `state/schedule.json` con estado `pendiente`.

## 11. Aviso al terminar

`src/notifier.py` escribe el resumen en el job summary, lo envía por correo si
existen `GMAIL_USER`, `GMAIL_APP_PASSWORD` y `NOTIFY_EMAIL`, y deja constancia en
`state/last_notification.txt`. El workflow lo ejecuta con `if: always()`, tanto
en ejecuciones manuales como en la programada.

Cron: `0 8 * * *` (08:00 UTC), que son las 00:00 en Pacífico (PST) y las 08:00
en Canarias en invierno. En verano Canarias son las 09:00.

Las notificaciones push en el móvil las envía la app de GitHub según la
configuración de notificaciones de Actions del usuario; no requieren token
adicional.

## Medidas verificadas

Verificado en GitHub Actions (run `47372801830`, 2026-12-04, rama
`feat/production-two-shorts`, 2 vídeos, Gemini real, `COMPOSITOR=auto`):

* Resultado: **job en verde**, 2/2 vídeos con calidad OK.
* Catálogo: 10 personajes, 27 fondos, 472 efectos con duración, 139 overlays.
* Vídeo 1: 29,8 s, personaje `ingeniero`, `compositor=remotion` (138,7 s),
  715 frames renderizados (0,346 s/frame), 19 grupos de subtítulo.
* Vídeo 2: 39,3 s, personaje `astonauta`, `compositor=remotion` (168,5 s),
  24 grupos de subtítulo.
* Aviso de producción ejecutado y artefacto `shorts-47372801830` publicado.
* Comprobado en el MP4: H.264, AAC, 1080x1920, 24 fps, 0 s de negro, 0 s de
  silencio, 12,3 MB.
* `publishAt` que eligió Gemini: `2026-12-07T18:00:00Z` y `2026-12-06T19:00:00Z`
  (anotadas en `state/schedule.json`, sin subir nada).
* Frames de control: fondo, personaje y subtítulo con palabra activa resaltada.

Verificado en local (Windows, SwiftShader, Python 3.12):

* `pytest`: 55 pruebas en verde. `ruff check .`: sin avisos.
* Producción de 1 vídeo en modo offline con Remotion: 40,33 s de vídeo, 970
  frames, calidad OK.
* Render de frames: ~0,75 s/frame en local; en el runner, 0,346 s/frame.

## Siguiente paso

* `COMPOSITOR=remotion` ya está fijado en el workflow (sin respaldo automático);
  `COMPOSITOR=auto` y `COMPOSITOR=ffmpeg` siguen disponibles a mano.
* El catálogo de audio son 441 MB de WAV: si el repositorio crece, pasar a Git
  LFS o recomprimir a MP3.
* La publicación en YouTube sigue apagada: faltan los secretos OAuth y poner
  `UPLOAD_TO_YOUTUBE=true`.
