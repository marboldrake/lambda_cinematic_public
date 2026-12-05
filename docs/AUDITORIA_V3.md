# Auditoría v3: por qué el vídeo se ve como se ve

Revisión hecha antes de tocar código: `src/renderer.py`, `src/composer.py`,
`src/timeline.py`, `src/tts_generator.py`, `src/script_provider.py`,
`src/gemini_agent.py`, `src/metadata_builder.py`, `src/captions.py`,
`src/music_generator.py`, `assets/music/lambda_adaptive_music_test/music_generator.py`,
`templates/*`, `lib/*` y los MP4 producidos en los runs `47396509017` y
`47392180707`.

## Clasificación de componentes

| Componente | Clase | Motivo |
|---|---|---|
| `src/timeline.py` | KEEP | Es la fuente única de tiempos; los cálculos cuadran con los frames de los MP4. |
| `src/quality_control.py` | KEEP | Detectó correctamente códec, resolución, fps, negros y silencios en todos los runs. |
| `src/asset_catalog.py`, `scripts/build_asset_catalog.py` | KEEP | Catálogo determinista; no hay que recorrer disco en cada vídeo. |
| `src/renderer.py` (playwright + Three.js) | IMPROVE | Funciona, pero cada escena usa una sola imagen de personaje y una sola pose. |
| `lib/character.js` | IMPROVE | Un plano estático; sin cambios de pose, sin entrada/salida. |
| `lib/backgrounds.js` | KEEP | El encaje *cover* y el parallax funcionan. |
| `templates/scene_*.js` | IMPROVE | Los movimientos de cámara existen, pero no hay transición entre escenas ni trabajo de encuadre. |
| `src/captions.py` + `remotion/src/Captions.tsx` | IMPROVE | Los tiempos son buenos; el resaltado cae en cada palabra (parpadeo amarillo) y el reparto de líneas no está equilibrado. |
| `src/composer.py` | IMPROVE | Montaje correcto; los SFX dependen solo del LLM y no refuerza el clímax. |
| `src/music_generator.py` + `music_generator.py` del repo | **REPLACE** | Problema de raíz: la armonía y el motivo melódico están fijos en el archivo. Ver abajo. |
| `src/tts_generator.py` | KEEP | Ya devuelve tiempos por palabra y deja elegir voz, ritmo y tono. |
| `src/gemini_agent.py` | IMPROVE | El prompt no pedía dirección musical real (solo mezcla) ni coherencia de familia de fondos. |
| `src/models.py` | IMPROVE | `MusicSpec` era una mezcla de volúmenes, no una dirección musical. |
| `remotion/` | IMPROVE | Composición correcta; faltaba grade común, movimiento por escena y transición. |
| `config/channels/*` | KEEP | Los perfiles de canal no causan los problemas actuales. |
| `src/metadata_builder.py` | KEEP | Solo se adapta el campo de música. |
| `src/script_provider.py` | KEEP | Similitud y assets compartidos funcionan. |

Componentes nuevos (ADD): `src/audio_features.py` (medida objetiva de las
pistas), `src/music_engine.py` (motor de composición), `docs/AUDITORIA_V3.md` y
`docs/MEJORAS_V3.md`.

## Problemas encontrados y causa

### 1. La música es la misma canción en todos los vídeos

El generador del repositorio tiene la progresión y el motivo melódico escritos a
mano:

- acordes: `Dm – Bb – F – C` (líneas 58-59 del archivo);
- motivo: `[62, 65, 69, 67, 65, 62, 60, 62]` (línea 98).

Solo cambian el BPM, la intensidad y la semilla, que afecta a decisiones
menores. Medición con `src/audio_features.py` sobre dos direcciones musicales
opuestas (catástrofe a 90 BPM, oscura y con percusión; tecnología a 128 BPM,
brillante y electrónica):

| Distancia | Valor |
|---|---|
| Centroide espectral | 0,42 |
| Bandas (graves/medios/agudos) | 0,18 |
| Densidad de ataques | 0,36 |
| **Perfil de clases de altura (armonía)** | **0,011** |

Es decir: mismo esqueleto armónico; solo cambia la mezcla. Eso explica la queja.

### 2. Fondos que parecen de vídeos distintos

El validador pedía "al menos 2 fondos distintos" pero no exigía nada sobre la
familia, así que un mismo Short mezclaba `nature/…`, `city/…` y
`apocaliptic/…`. Tres estilos de pixel art diferentes en 40 segundos.

### 3. Personaje estático

`createCharacter` recibe **una** imagen y la mantiene toda la escena. Hay 12
poses por personaje en el catálogo (6 de movimiento y 6 de emoción) sin usar.

### 4. Subtítulos con demasiado amarillo

El compositor genera un evento por palabra con la palabra activa en color de
acento. Resultado: *todas* las palabras se ponen amarillas al sonar. Además el
reparto en dos líneas cortaba por la mitad (22 caracteres fijos) sin buscar
equilibrio.

### 5. Sin transiciones

Cada escena es un clip concatenado; el corte es seco en todas. No hay
movimiento dentro del plano ni grade común entre fondos.

### 6. SFX dependientes del LLM

Si el guion no coloca un efecto en el clímax, el clímax no suena. No había
ningún refuerzo automático.

## Lo que se conserva

Se mantiene toda la arquitectura: Gemini planifica, Python sintetiza, Three.js
dibuja, Remotion compone, FFmpeg codifica y valida, y el control de calidad
decide. No se toca el catálogo ni los assets originales.
