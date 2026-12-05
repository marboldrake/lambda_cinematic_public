# Lambda Cinematic: auditoría, diseño y validación

Proyecto independiente creado a partir de Lambda Shorts (copia congelada en el
commit `5837813`). El repositorio original no se ha modificado.

## 1. Auditoría de partida

| Componente | Clase | Decisión |
|---|---|---|
| `src/script_provider.py`, `src/gemini_agent.py`, `src/models.py` | KEEP | Se reutilizan tal cual: guion, validación de estructura, assets y música. |
| `src/tts_generator.py` | KEEP | Narración y tiempos por palabra sin cambios. |
| `src/timeline.py` | KEEP | Fuente única de tiempos. |
| `src/renderer.py` | IMPROVE | Añadido `visual_profile` al payload y al diagnóstico. |
| `src/composer.py`, `remotion/` | KEEP | Mismo montaje, mezcla, subtítulos y grade de vídeo. |
| `src/quality_control.py` | KEEP | Mismos criterios (1080x1920 mínimo, 24 fps, códec, negros, silencio). |
| `lib/character.js`, `lib/backgrounds.js`, `templates/scene_*.js` | KEEP | Se conservan como referencia y respaldo; la página usa el motor nuevo. |
| Motor visual (`lib/cinematic/*`) | ADD | Escenario por capas, DoF barato, luces, tinta y cámara. |
| `templates/cinematic_scene.js` | ADD | Las cinco escenas narrativas sobre el motor nuevo. |
| `scripts/check_js.py`, `scripts/probe_stage.py` | ADD | Sintaxis JS y sonda rápida por perfil. |
| `.github/workflows/cinematic.yml` | ADD | Workflow propio, manual, con perfil. |
| `state/`, `config/channels`, `assets/` | KEEP | Historial, canales y catálogo intactos. |

Nada se sustituye por una versión simplificada: el pipeline narrativo, de audio,
de música y de control de calidad es el mismo código ya probado.

## 2. Motor visual

- **Escenario por capas** (`stage.js`): lejos difuminado, medio nítido y primer
  plano desenfocado solo en la franja baja. Al mover la cámara cada capa
  parallaxea por su distancia real.
- **Profundidad de campo barata** (`dof.js`): el desenfoque se calcula **una vez
  por textura** sobre un canvas reducido; no hay pase por frame ni `BokehPass`.
- **Luz** (`lighting.js`): haces aditivos, halo cálido y motas de polvo. Sin
  sombras dinámicas.
- **Personaje** (`ink.js`): sprite del catálogo + cuatro siluetas negras
  desplazadas (contorno de tinta) + copia aditiva cálida (rim light); las poses
  se funden en 0,24 s.
- **Cámara** (`camera_rig.js`): dolly, pan, zoom, sacudida y pulso tipo cámara en
  mano, todo con el tiempo que inyecta Python (determinista).
- **Perfiles** (`profiles.js`): LOW / MEDIUM / HIGH con efectos desactivables;
  MEDIUM por defecto.

## 3. Validación ejecutada

Entorno: Windows, SwiftShader, Python 3.12, perfil `medium`, compositor FFmpeg.

- `pytest`: **85 pruebas en verde** (76 heredadas + 9 del motor cinematográfico).
- `python scripts/check_js.py`: **16/16 módulos** con sintaxis válida.
- `python scripts/build_asset_catalog.py --check`: catálogo presente.
- Generación completa offline de 1 vídeo:
  - duración de vídeo **42,37 s**, 7 escenas, 25 grupos de subtítulo, 3 efectos;
  - **1020 frames** renderizados en 511,3 s → **0,501 s/frame**;
  - tanda completa **592,4 s** (incluye TTS, música, render, montaje y QC).
- Control de calidad: **passed**, H.264, AAC, **1080x1920**, **24 fps**,
  **0,0 s en negro**, **0,0 s de silencio**, 25 subtítulos, 11,05 MB.
- Sondas por perfil (`probe_stage.py`): LOW/MEDIUM/HIGH arrancan la escena en
  **0,02-0,39 s** y solo cambian capas, partículas y haces.

## 4. Comparación con Lambda Shorts

| | Lambda Shorts (v3, CI) | Lambda Cinematic (local, medium) |
|---|---|---|
| Fondo | 1 imagen con parallax leve y viñeta | 2-3 capas con parallax real y DoF precalculado |
| Personaje | sprite + poses con fundido | sprite + contorno de tinta + rim light + poses |
| Luz | sin haces | haces aditivos y motas |
| Cámara | Ken Burns en Remotion | rig propio (dolly/pan/zoom/sacudida) en el render |
| Render | 0,35 s/frame (CI) | 0,50 s/frame (local, CPU compartida) |
| Resto del pipeline | idéntico | idéntico |

El coste por frame sube por las capas extra y los haces; sigue dentro del
presupuesto de ~20 min por vídeo con el perfil MEDIUM.

## 5. Problemas conocidos

- `nature_2/origbig.png` mide 576x324: al usarlo a pantalla completa se ve
  blando. Es una limitación del asset, no del motor.
- Los dos fondos de `hospital` no se resuelven por el nombre con guiones largos
  (`—Pngtree—…`): el renderer avisa y cae al fondo procedural. Ya pasaba en el
  proyecto original.
- El perfil HIGH no se ha medido en el runner; por eso MEDIUM es el predeterminado.
- Los assets con pixel art a 576x324 se amplían; el aspecto es el del material
  original.
