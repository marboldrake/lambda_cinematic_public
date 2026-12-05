# Lambda Cinematic

Segundo proyecto independiente, creado a partir de **Lambda Shorts** sin tocar
ese repositorio. Conserva todo el pipeline funcional (Gemini, validación
narrativa, edge-tts, timeline, catálogo de assets, música procedural, efectos,
subtítulos animados, metadatos, control de calidad y GitHub Actions) y cambia el
motor visual por uno cinematográfico pensado para CPU.

## Motor visual

`templates/index.html` monta un escenario 3D por capas y un personaje 2D con
contorno de tinta:

| Módulo | Responsabilidad |
|---|---|
| `lib/cinematic/stage.js` | Fondo en capas (lejos difuminado, medio nítido, cerca fuera de foco), niebla y grade. |
| `lib/cinematic/dof.js` | Desenfoque precalculado por textura (sin pases por frame). |
| `lib/cinematic/lighting.js` | Haces de luz aditivos, halo cálido y motas de atmósfera. |
| `lib/cinematic/ink.js` | Personaje con contorno de tinta, borde cálido y fundido entre poses. |
| `lib/cinematic/camera_rig.js` | Dolly, pan, zoom, pulso de cámara en mano. |
| `lib/cinematic/profiles.js` | Perfiles LOW / MEDIUM / HIGH. |
| `templates/cinematic_scene.js` | Los cinco papeles narrativos (hook, context, development, climax, close). |

Los módulos del proyecto anterior (`lib/character.js`, `lib/backgrounds.js`,
`templates/scene_*.js`) se conservan intactos como referencia y respaldo.

## Perfiles visuales

Se eligen con `VISUAL_PROFILE` (env) o con el input `profile` del workflow.
**MEDIUM es el predeterminado.**

| | depthLayers | blurLayers | partículas | haces | contorno | borde | pulso cámara |
|---|---|---|---|---|---|---|---|
| low | 1 | 0 | 0 | 0 | sí | no | 0,25 |
| medium | 2 | 1 | 140 | 2 | sí | sí | 0,5 |
| high | 3 | 2 | 280 | 3 | sí | sí | 0,8 |

No hay `BokehPass` ni sombras dinámicas: el desenfoque se calcula una vez por
textura (canvas reducido con `blur()`) y la luz son planos aditivos.

## Uso

```powershell
# Vídeo de prueba sin Gemini
$env:SCRIPT_JSON_DIR="tests/fixtures"; $env:VIDEOS="1"; python src/main.py

# Probar perfiles
$env:VISUAL_PROFILE="low"; $env:COMPOSITOR="ffmpeg"; python src/main.py

# Elegir perfil y compositor
$env:VISUAL_PROFILE="high"; $env:COMPOSITOR="remotion"; python src/main.py
```

Workflow: `.github/workflows/cinematic.yml` (`workflow_dispatch` con `videos`,
`topic`, `offline`, `profile`, `channel`). Sin cron y sin publicación en
YouTube. El workflow copiado del proyecto original (`daily-short.yml`) queda como
segunda entrada manual de respaldo.

## Requisitos

- Python 3.11, FFmpeg/ffprobe y Node 22 (Remotion).
- Secret `GEMINI_API_KEY` para producción; el modo offline no lo necesita.
- Los assets viven en `assets/` (personajes, fondos, efectos, overlays, música).

## Secretos y biblioteca privada

| Secret | Para qué | Cómo se configura |
|---|---|---|
| `GEMINI_API_KEY` | guiones, plan de assets y dirección musical | Settings → Secrets and variables → Actions, o `python scripts/set_github_secret.py --repo <owner>/<repo> --name GEMINI_API_KEY` con el valor en la variable de entorno del mismo nombre |
| `ASSETS_REPO_TOKEN` | montar y sincronizar `lambda-assets-library` | PAT fine-grained con *Contents: read/write* **solo** en ese repositorio |

El script de secretos cifra el valor con la clave pública del repositorio
(sealed box) y nunca lo imprime ni lo escribe en disco. El script de sincronización
inyecta el token en la URL del remoto solo en memoria y restaura el remoto al
terminar.

Sin `ASSETS_REPO_TOKEN`, el workflow se salta el montaje y usa los assets del
propio repositorio.

## Pruebas

```powershell
python -m pytest -q            # 85 pruebas
python scripts/check_js.py     # sintaxis de los módulos ES (requiere node)
python scripts/build_asset_catalog.py --check
```

## Diferencias con Lambda Shorts

- Escenario 3D por capas con parallax real y profundidad de campo barata.
- Personaje con contorno de tinta, rim light y fundido entre poses.
- Perfiles LOW/MEDIUM/HIGH con efectos desactivables.
- Grade común (viñeta + tinte frío/cálido) para unificar todos los fondos.
- `render_diag.json` y `run_summary.json` registran el perfil usado.

Todo lo demás (guion, narración, música, SFX, subtítulos, metadatos y control de
calidad) se apoya en los mismos módulos ya probados.
