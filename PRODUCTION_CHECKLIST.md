# Checklist de producción

## Antes de la primera ejecución

- [ ] Secret `GEMINI_API_KEY` creado en GitHub (Settings → Secrets and variables → Actions).
- [ ] El repo tiene Actions habilitado y `contents: write` permitido para el token.
- [ ] `assets/music/bed.mp3` subido si se quiere música de fondo (opcional).
- [ ] `assets/sfx/*.mp3` subidos si el guion nombra efectos (opcional).
- [ ] El workflow `daily-short.yml` no tiene cron: solo `workflow_dispatch`.

## Comprobaciones locales

```powershell
# 1. Dependencias
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
python -m playwright install chromium

# 2. FFmpeg en PATH (Windows: build estático de FFmpeg-Builds)

# 3. Tests y linter
pip install -r requirements-dev.txt
python -m pytest -q
ruff check src tests

# 4. Producción sin API (guiones de prueba)
$env:SCRIPT_JSON_DIR = "tests/fixtures"
python src/main.py
```

## Verificación de un vídeo

| Check | Umbral | Dónde |
|---|---|---|
| Existe el MP4 | — | `output/video_XX/short.mp4` |
| Tamaño | ≥ 150 000 bytes | `quality_report.json` |
| Códec vídeo | h264 | idem |
| Códec audio | aac | idem |
| Resolución | 1080×1920 | idem |
| FPS | 24 ± 0,5 | idem |
| Duración | timeline ± 3 s | idem |
| Pista de audio | presente | idem |
| Decodificación | sin errores | idem |
| Negros | ≤ 50 % de la duración | idem |
| Silencio | ≤ 85 % de la duración | idem |
| Metadatos | `metadata.txt` presente | idem |
| Subtítulos | `work/subtitles.ass` presente | idem |

Un vídeo con cualquier check **crítico** en rojo se marca como fallido; la tanda
continúa con el resto.

## Ejecución en GitHub Actions

1. Actions → **Produccion Shorts** → Run workflow.
2. Entradas: `videos` (por defecto `2`), `topic` (opcional).
3. Los vídeos quedan como artefacto `shorts-<run_id>`; `run_summary.json` sale en
   el resumen del job.
4. El paso de historial hace commit de `state/history.json` si cambió.

## Después de la ejecución

- [ ] Revisar `run_summary.json`: `videos_ok` debe ser 2.
- [ ] Descargar el artefacto y reproducir ambos MP4.
- [ ] Revisar `quality_report.json` de cada vídeo.
- [ ] Comprobar que `state/history.json` tiene dos entradas nuevas.

## Lo que aún no está activo (por diseño)

- Cron diario.
- Subida automática a YouTube (`UPLOAD_TO_YOUTUBE=false`; el módulo existe).
- Música/SFX por defecto: dependen de que existan los assets.

## Rendimiento medido

Los números reales de la primera tanda local están en la sección *Benchmark* del
`README.md`; se actualizan tras cada tanda de referencia.
