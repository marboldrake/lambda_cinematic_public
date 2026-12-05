# Auditoría técnica

Fecha: 2026-12-02. Alcance: repositorio `lambda_automatizacion_yt` (7 módulos Python,
7 módulos JavaScript, 1 plantilla HTML, 1 workflow).

## 1. Punto de partida

El proyecto ya generaba **un** vídeo de principio a fin: guion con Gemini, narración
con edge-tts, render de frames con Playwright + Three.js sobre SwiftShader, montaje
con FFmpeg y subida opcional a YouTube. Lo que faltaba era producción múltiple,
control de calidad, timeline único y verificación del resultado.

### Qué funcionaba

| Componente | Estado |
|---|---|
| `src/utils.py` | Correcto: logging, entorno, `ffprobe`, directorios. |
| `src/models.py` | Esquema Pydantic v2 con las reglas narrativas exigidas. |
| `src/gemini_agent.py` | Cliente `google-genai` 2.x, JSON forzado, 3 reintentos con backoff. |
| `src/tts_generator.py` | edge-tts con reintento y voz de respaldo; mide con `ffprobe`. |
| `src/renderer.py` | Un Chromium por pasada, frame determinista, reinicio por memoria. |
| `src/composer.py` | Pasos A/B/C/D: escena, concatenación, mezcla con ducking, subtítulos. |
| `templates/`, `lib/` | Escenas, personaje y fondos funcionales. |
| Workflow | Instalación, Chromium, artefactos y commit del historial. |

### Qué estaba defectuoso o incompleto

| Hallazgo | Impacto | Acción |
|---|---|---|
| Un solo vídeo por ejecución | No cumplía el objetivo de 2 Shorts/día | **IMPROVE** orquestador |
| Tiempos calculados en 3 sitios (renderer, composer, ASS) | Riesgo de desincronización | **ADD** `timeline.py` como fuente única |
| Sin validación del MP4 final | Un fichero corrupto pasaba por bueno | **ADD** `quality_control.py` |
| `tenacity==9.2.1` incompatible con `google-genai 2.34.0` | `pip install` fallaba entero | **FIX** pin a 9.1.4 |
| Gradiente del fondo en espacio lineal | Salía casi negro (media 46 → 70 tras el arreglo) | **FIX** `#include <colorspace_fragment>` |
| Aro del hook sobredimensionado | Se salía del encuadre | **FIX** escala máxima 1.7 |
| Cron diario activo + subida automática | Publicaba sin revisión | **DISABLE** hasta validar |
| Sin tests ni linter | Regresiones silenciosas | **ADD** pytest + ruff |
| Diagnóstico de WebGL inexistente | No se sabía si SwiftShader funcionaba | **ADD** `render_diag.json` (confirmado: ANGLE/SwiftShader) |
| Three.js cargado desde unpkg en cada render | Un fallo de CDN tumbaba la producción (visto en local) | **ADD** vendorizado `lib/vendor/three.module.js` (r160, MIT, 1,27 MB) |

## 2. Mapa de dependencias

```
main.py
├── script_provider.py ──> gemini_agent.py ──> models.py
│                     └──> models.py (validación offline)
├── tts_generator.py ──> models.py, utils.py (ffprobe)
├── timeline.py ───────> models.py
├── renderer.py ───────> timeline.py, models.py
│                   └──> Playwright/Chromium (SwiftShader)
│                        └── templates/index.html
│                            ├── lib/camera_moves.js
│                            ├── lib/character.js
│                            ├── lib/backgrounds.js
│                            └── templates/scene_*.js
├── composer.py ───────> timeline.py, models.py  (FFmpeg)
├── quality_control.py ─> FFprobe/FFmpeg
├── metadata_builder.py ─> models.py, utils.py
└── youtube_uploader.py ─> models.py (inactivo por defecto)
```

Regla de dependencia: `models` y `timeline` no importan nada del proyecto salvo
`models`; ningún módulo de render importa FFmpeg y viceversa.

## 3. Clasificación

- **KEEP**: `utils.py`, `models.py`, `gemini_agent.py`, `tts_generator.py`,
  personaje, fondos, movimientos de cámara, plantillas de escena.
- **IMPROVE**: `main.py` (N vídeos, aislamiento de fallos), `renderer.py`
  (diagnóstico y métricas), `composer.py` (timeline), workflow (sin cron,
  artefactos por vídeo).
- **ADD**: `timeline.py`, `quality_control.py`, `script_provider.py`, tests,
  `pyproject.toml`, `requirements-dev.txt`, `lib/vendor/three.module.js`,
  documentación.
- **REMOVE**: cron diario del workflow y subida automática como comportamiento
  por defecto. El módulo de YouTube se conserva, desactivado.
- **REPLACE**: nada. No había componente fundamentalmente roto que exigiera
  reescritura; el motor Three.js se mantiene.

## 4. Decisiones de tecnología

| Candidato | Decisión | Motivo |
|---|---|---|
| Pillow | **Rechazado en producción** | Solo se usaría para previsualizar frames; FFmpeg ya entrega PNG válidos. Añadía peso sin beneficio medible. |
| Ruff | **Adoptado (dev)** | Sustituye a flake8/isort y corre en segundos; solo en `requirements-dev.txt`. |
| OpenTimelineIO | **Rechazado** | La timeline es un JSON de spans contiguos; OTIO añade dependencia y serialización sin ventaja aquí. |
| Remotion | **Rechazado** | Migrar el motor Three.js exigiría reescribir escenas y añadir Node + Chromium extra; no hay benchmark que lo justifique. |
| MoviePy | **Rechazado** | Envoltorio de FFmpeg: duplicaría la capa de vídeo y añadiría fallos, sin operaciones nuevas. |
| psutil | **Adoptado (ya estaba)** | Único modo de medir la RAM del navegador y decidir el reinicio. |

## 5. Arquitectura resultante

```
main.py (N vídeos, aislamiento)
  └── por vídeo: output/video_XX/
        audio/        mp3 por escena
        frames/       PNG + render_diag.json
        work/         intermedios FFmpeg + subtitles.ass
        short.mp4
        metadata.txt
        quality_report.json
```

La timeline se construye una vez por vídeo y se pasa a renderer, composer, ASS y
control de calidad. Python manda: el navegador solo dibuja el instante `t`.

## 6. Riesgos conocidos

- SwiftShader renderiza por CPU: el render es el cuello de botella (medido en
  `PRODUCTION_CHECKLIST.md`).
- edge-tts y Gemini dependen de red; sin red no hay producción.
- El CDN de Three.js (unpkg) se carga en tiempo de render.
- La música y los SFX son opcionales: si faltan, el vídeo se produce sin ellos.
