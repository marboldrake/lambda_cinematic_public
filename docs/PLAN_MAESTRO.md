# Plan maestro: evolución de Lambda Cinematic

Documento de trabajo basado en `PROMPT MAESTRO — LAMBDA CINEMATIC`. Recoge la
auditoría de partida, el plan por fases, los archivos que se tocarán en cada una y
los puntos que requieren tu autorización o intervención.

## Auditoría de partida (2026-12-05)

| Comprobación | Lambda Shorts (`lambda_automatizacion_yt`) | Lambda Cinematic (`lambda_cinematic`) |
|---|---|---|
| Visibilidad | **pública** | **privada** |
| Secreto `GEMINI_API_KEY` | sí (1) | no |
| Claves en archivos de texto | no se encontraron | no se encontraron |
| `.env` locales | no hay | no hay |
| Rama por defecto | `main` | `main` (commit `2adcb26`, 1156 archivos) |
| Workflows | `daily-short.yml` (manual) | `cinematic.yml` + `daily-short.yml` heredado |
| Tamaño | ~397 MB | mismo árbol de assets (~485 MB en disco) |
| Historial con claves | no (revisado en esta sesión) | no (2 commits) |

El valor de `GEMINI_API_KEY` **no es legible por la API de GitHub**. Sin un `.env`
local, solo tú puedes trasladarlo al repositorio nuevo.

### Riesgos antes de publicar Lambda Cinematic

1. **Imágenes de Pngtree** en `assets/Backgrounds/hospital/` (nombres
   `—Pngtree—…`): son de un banco de imágenes con licencia y posible marca de
   agua. Publicarlas no está autorizado por defecto.
2. **Avatar personal** `assets/Personajes/Yo/`: es tu propio avatar; publicarlo lo
   expone en un repositorio público.
3. **Logos de marcas** (`assets/Marcas/`): marcas registradas de terceros; su
   presencia en un repo público es discutible aunque el uso sea editorial.
4. **Assets de audio** de Mixkit y similares: su licencia permite uso en vídeos,
   no necesariamente redistribución de los archivos originales.

Antes de cambiar la visibilidad hay que decidir qué se excluye.

### Consecuencia de hacer privado Lambda Shorts

Los minutos de GitHub Actions de repositorios privados **consumen la cuota
gratuita** (2 000 min/mes en cuentas gratuitas). Cada tanda de Shorts son ~17 min
en el runner. Si dejas de usarlo, no hay consumo; si lo relanzas, sí.

## Fase 1 — Repositorios, secretos y biblioteca (bloqueantes)

Archivos que se tocarán: ninguno de código; solo ajustes de repositorio.

Pasos:
1. Traslado de `GEMINI_API_KEY` a Lambda Cinematic (lo haces tú o me lo facilitas
   por un canal seguro; nunca se imprime).
2. Ejecución de verificación en Lambda Cinematic con Gemini real.
3. Solo entonces: borrado del secret en Lambda Shorts (paso 4 del documento).
4. Cambio de visibilidad: Shorts → privado; Cinematic → público **cuando** esté
   decidido el punto de licencias/privacidad.
5. Creación del repositorio privado `lambda-assets-library` (puedo crearlo por
   API) y `ASSETS_REPO_TOKEN` (fine-grained, solo ese repo, permisos Contents:
   read/write; lo añades tú como secret).

## Fase 2 — Biblioteca privada de assets

Archivos nuevos:
- `lib/asset_library_manager.py` (`load_asset_index`, `search_asset`, `save_asset`,
  `update_metadata`, `check_duplicate`, `sync_private_library`, `get_asset_by_id`).
- `scripts/sync_asset_library.py` (pull/push por git con token, sin imprimirlo).
- `metadata/assets_index.json`, `metadata/licenses.json`,
  `metadata/generation_history.json` (esquema y validación Pydantic).
- `tests/test_asset_library.py`.

Pruebas: índice vacío → guardar → buscar por etiqueta/categoría → detectar
duplicado → metadatos completos → sincronización simulada con un repo local
temporal.

## Fase 3 — Subtítulos inteligentes y descubrimiento de assets

Archivos que se modificarán:
- `src/captions.py`: zonas seguras calculadas a partir de la ocupación de la
  escena (personaje, animación, overlays) y no de un margen fijo.
- `src/renderer.py`: publicar la caja ocupada del personaje y de los elementos.
- `remotion/src/Captions.tsx`: posición y ancho según la zona elegida.
- `lib/asset_discovery.py` (nuevo): Gemini propone conceptos por escena; búsqueda
  en biblioteca privada → catálogo local → fuentes autorizadas (Wikimedia
  Commons/Openverse con API pública) → procedural.
- `lib/asset_sources.py` (nuevo): clientes HTTP con verificación de licencia,
  formato y tamaño; caché en `metadata/`.
- `tests/test_captions_safe_area.py`, `tests/test_asset_discovery.py`.

## Fase 4 — Explainer Animation Engine

- `lib/animations/catalog.py`: componentes seguros (`inflate_object`,
  `falling_object`, `particle_flow`, `rotation_3d`, `growth_animation`,
  `explosion_animation`, `diagram_reveal`, `timeline_animation`,
  `map_route_animation`, `molecular_animation`) con parámetros validados.
- `lib/explainer_animation_engine.py`: Gemini elige componentes + parámetros;
  nunca ejecuta JavaScript libre.
- `templates/animations.js`: implementación visual de cada componente.
- `src/models.py`: `ExplainerSpec` (Pydantic) por escena.
- `tests/test_explainer_engine.py`, `tests/test_animation_catalog.py`.

## Fase 5 — SFX Engine

- `lib/sfx_engine.py`: biblioteca local + biblioteca privada, elección por evento
  narrativo, límite de repeticiones, volumen relativo y mezcla.
- `src/composer.py`: recibir los eventos del motor en lugar de solo los cues del
  guion.
- `tests/test_sfx_engine.py` (no repetir el mismo efecto seguido, no tapar la voz,
  sincronía con eventos).

## Fase 6 — Personaje estable y cierre Like/Suscribirse

- `lib/cinematic/ink.js`: reducir balanceo; gestos solo por eventos.
- `remotion/src/CtaClose.tsx` (nuevo): like, suscripción, campana y texto
  "Sígueme para más datos útiles", con tiempos y textos configurables.
- `src/models.py`: `CtaSpec` validado.
- `tests/test_cta_close.py`.

## Fase 7 — Integración, control de calidad y documentación

- `src/quality_control.py`: nuevas comprobaciones (solape subtítulo/personaje,
  assets cargados, SFX sincronizados, CTA presente, clipping, decodificación).
- `README.md`, `docs/` y pruebas end-to-end en Actions.
- Medición de tiempos por perfil y ajuste del presupuesto de ~20 min/vídeo.

## Orden de ejecución

1. Fase 1 (necesita tus decisiones y el token).
2. Fases 2 y 3 (código, sin dependencias externas nuevas).
3. Fase 4 y 5 (animaciones y sonido, requieren assets de la biblioteca).
4. Fase 6 y 7 (pulido, QC y documentación).

Cada fase termina con `pytest` en verde, `scripts/check_js.py` si toca JavaScript
y una generación real antes de pasar a la siguiente.

## Lo que necesito de ti

1. `GEMINI_API_KEY` en Lambda Cinematic (Settings → Secrets → Actions) o el valor
   por un canal seguro.
2. Un PAT fine-grained para `lambda-assets-library` guardado como
   `ASSETS_REPO_TOKEN` (Contents: read/write, solo ese repositorio).
3. Decisión sobre los assets dudosos (Pngtree, avatar `Yo`, logos de marcas)
   antes de hacer público el repositorio.
