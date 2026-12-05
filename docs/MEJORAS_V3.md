# Mejoras v3 (calidad visual, subtítulos, animación y música)

Implementado en fases sobre la arquitectura existente, sin reescribir el
proyecto. La auditoría previa está en [`AUDITORIA_V3.md`](AUDITORIA_V3.md).

## 1. Qué se ha tocado

### Archivos nuevos

| Archivo | Qué hace |
|---|---|
| `src/music_engine.py` | Motor de composición: armonía, melodía, ritmo, instrumentos, secciones e impactos con `numpy`. |
| `src/audio_features.py` | Rasgos de audio (centroide, bandas, ataques, perfil de clases de altura) para demostrar que dos músicas son distintas. |
| `docs/AUDITORIA_V3.md` | Clasificación KEEP/IMPROVE/ADD/REPLACE/REMOVE y causa de cada problema. |
| `docs/MEJORAS_V3.md` | Este informe. |
| `tests/test_music_engine.py`, `tests/test_music_delivery.py` | Pruebas del motor y de la diferenciación entre los dos vídeos de la tanda. |

### Archivos modificados

`src/models.py` (MusicSpec v2 + regla de coherencia de fondos), `src/music_generator.py`
(adaptador + respaldo), `src/gemini_agent.py` (dirección musical en el prompt),
`src/captions.py` (acento único, reparto equilibrado), `src/composer.py`
(impacto automático en clímax), `src/renderer.py` (secuencia de poses),
`src/main.py`, `src/metadata_builder.py`, `lib/character.js` (fundido entre
poses), `templates/index.html`, `remotion/src/Captions.tsx`,
`remotion/src/Short.tsx` (grade, Ken Burns, destello), `remotion/src/types.ts`,
`remotion/src/Root.tsx`, `.github/workflows/daily-short.yml` (cron comentado),
fixtures y pruebas.

Sin dependencias nuevas: numpy ya estaba en `requirements.txt`.

## 2. Sistema musical nuevo

### Gemini como director musical

`VideoScript.music` (`MusicSpec`) ahora describe una pieza, no una mezcla:
género, emoción, atmósfera, BPM, tonalidad, escala, progresión de grados,
voicing, percusión, bajo, instrumento principal, pad, densidad melódica, ritmo
armónico, energía/tensión/brillo, posiciones de impacto, energía por fase
(`hook`/`context`/`development`/`climax`/`close`), final y semilla.

### Motor de Python

`render_music(config)` construye:

- **armonía**: acordes sobre grados de la escala elegida (tríada, séptima o
  power), con la fundamental en el bajo;
- **melodía**: caminata por grados con saltos según `tension`, condicionada por
  `melody_density` y la densidad de la sección, con silencios y reajuste al
  acorde;
- **ritmo**: patrón por estilo (cinematic, electronic, sparse, four-on-floor,
  none);
- **timbre**: bell/flute/synth/piano y sub/pluck/saw y pads warm/dark/bright se
  sintetizan con parciales y envolventes distintas;
- **estructura**: las secciones salen de la **línea temporal real** (una por
  escena, con la energía de su fase), así que la música respira con el guion;
- **impactos** en las posiciones indicadas y final `resolve`/`cut`/`riser`.

Si el motor falla, se usa el generador histórico con una configuración
compatible y se registra el motivo: la música nunca invalida un vídeo.

### Integración con Composer

El compositor sigue mezclando con FFmpeg/Remotion: música al 22 % con
*ducking* por *sidechain* contra la voz, SFX por encima y limitador suave en el
motor para no saturar. La voz sigue mandando.

## 3. Diferencias entre las dos composiciones

Dos direcciones de los fixtures (catástrofe vs tecnología espacial), medidas con
`src/audio_features.py`:

| Métrica | Antes (generador viejo) | Ahora (motor nuevo) |
|---|---|---|
| Distancia de centroide | 0,42 | 0,56 |
| Distancia de bandas | 0,18 | 0,03 |
| Distancia de ataques | 0,36 | 0,39 |
| **Distancia armónica (croma)** | **0,011** | **0,228** |
| Distancia de RMS | 0,31 | 0,33 |

La armonía es la que importa: 0,011 significaba "misma canción con otra mezcla";
0,228 es otra tonalidad, otra escala (Re menor vs La lidio), otra progresión
(`[0,5,3,4]` vs `[0,4,5,3]`), otro BPM (92 vs 124) y otros instrumentos
(campana vs synth).

## 4. Vídeo: qué cambia visualmente

- **Fondos**: el validador exige una sola familia por vídeo (todas las escenas
  `nature/…`, o todas `apocaliptic/…`), variando la variante.
- **Grade común**: viñeta y tintes fríos en Remotion; los fondos dejan de parecer
  de vídeos distintos.
- **Personaje**: 2-3 poses por escena (la del guion, la de la emoción y vuelta)
  con fundido de 0,22 s, respiración y balanceo; se acaban los 8 segundos
  congelado.
- **Cámara**: Ken Burns alterno por escena (acerca o aleja) sobre el movimiento
  que ya calculaba Three.js.
- **Transiciones**: destello breve en cada cambio de escena, sin romper la
  sincronía del audio.
- **Subtítulos**: una sola palabra acentuada por grupo y solo si es importante
  (aparece en el título/gancho, es larga o es numérica); reparto equilibrado en
  dos líneas y más margen inferior.
- **SFX**: si el guion no coloca ningún efecto en el clímax, se añade un impacto
  del catálogo.

## 5. Pruebas

- `pytest`: 76 pruebas en verde (motor musical, diferenciación entre las dos
  músicas, acento único de subtítulos, coherencia de fondos y poses por escena).
- `ruff check .`: sin avisos.
- `tsc --noEmit` del proyecto Remotion: sin errores.
- Producción local completa con `COMPOSITOR=ffmpeg`: vídeo de 42,37 s, calidad
  OK, 104 eventos de subtítulo.
- Dos ejecuciones en GitHub Actions con Gemini real:
  - `47414299443`: solo salió el vídeo 1 (el 2 falló por `music_style`, corregido).
  - `47417112539`: **2/2 vídeos válidos**, Remotion en ambos, calidad OK.

### Resultados del run `47417112539`

| | Vídeo 1 | Vídeo 2 |
|---|---|---|
| Título | ¿Y si el NÚCLEO de la Tierra se CONGELARA por completo? | ¿Y si TODOS los volcanes del planeta erupcionaran a la vez? |
| Personaje | ingeniero | ingeniero |
| Duración | 41,23 s | 41,99 s |
| Compositor | remotion | remotion |
| Música | cinematic, Re menor, `[0,5,3,4]`, 115 bpm | mystery, Fa# frigio, `[0,1,3,1]`, 115 bpm |
| Semilla | 482 | 934 |

Distancias medidas entre las dos músicas de ese run (mismas fórmulas que la
tabla anterior): croma **0,39**, centroide 0,085, ataques 0,14, RMS 0,12. Son dos
piezas distintas, no la misma con otro volumen: cambia la tónica, la escala y la
progresión.

Comparación con el vídeo anterior (`47396509017`, antes de estos cambios):

- el anterior mezclaba `nature/…` y `apocaliptic/…` en el mismo Short; ahora el
  validador lo impide y cada vídeo usa una sola familia;
- el anterior resaltaba todas las palabras en amarillo; ahora se acenta una sola
  por grupo y solo si es importante;
- el anterior mantenía una pose fija por escena; ahora hay cambio de pose con
  fundido (y se nota en los frames: el personaje pasa de explicar a señalar);
- el anterior no tenía grade ni movimiento dentro del plano; ahora hay viñeta,
  tinte y Ken Burns;
- la música del anterior era la misma canción con otra mezcla (armonía idéntica:
  croma 0,011); ahora son composiciones distintas.

## 6. Pendiente

- Escuchar la música en el móvil y ajustar el gusto (más percusión, menos pad…)
  es cuestión de cambiar `music_config.json` o el prompt, no de código.
- Gemini repitió BPM y `lead` en los dos vídeos (115 bpm y synth). Conviene
  pedirle explícitamente que varíe también esos dos campos cuando haya varios
  vídeos en la tanda.
- Las poses son imágenes fijas: la animación es por cambio de pose y fundido.
  Para movimiento real de brazos harían falta sprites adicionales o un rig.
- Queda desactivado el cron y la publicación en YouTube, como pediste.
