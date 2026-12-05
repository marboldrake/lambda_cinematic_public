# Propuesta de integración: Coverr + composición nueva

Estado: **Fase 1 (auditoría) y Fase 2 (proveedor) en curso.** Este documento fija
la arquitectura antes de seguir con las fases 3 a 7.

## 1. Qué se ha verificado (2026-12-05)

Documentación oficial leída en `https://api.coverr.co/docs`:

| Punto | Resultado |
|---|---|
| Base | `https://api.coverr.co` |
| Listado/búsqueda | `GET /videos` con `page`, `page_size`, `query`, `filter`, `sort`, `urls` |
| Detalle | `GET /videos/:id` (siempre devuelve `urls`) |
| Descarga | `urls.mp4_download` |
| Autenticación | cabecera `x-api-key` (recomendada), `api_key` por query o `Authorization: Bearer`; una sola por petición |
| Límite | plan demo **50 llamadas/hora**, sin acceso premium (los premium salen con marca de agua) |
| Atribución | obligatorio mostrar el logotipo de Coverr enlazado donde aparezcan los vídeos |
| Contenido | **vídeo de stock** (mp4), audios y colecciones; **no hay ilustraciones 2D ni elementos gráficos** |

Consecuencia importante: Coverr no puede cubrir por sí solo el apartado «2D,
iconos, ilustraciones» del encargo. Para eso se mantiene el generador 2.5D y la
biblioteca local; Coverr aporta **b-roll en vídeo** para la zona derecha.

## 2. Arquitectura propuesta

```
guion ──► Gemini (solicitudes de assets, Pydantic)
             │
             ▼
      Resolvedor de assets  (lib/asset_resolver.py)
             │  1. biblioteca privada (lambda-assets-library)
             │  2. Coverr (lib/cover_asset_provider.py)
             │  3. alternativa: asset local / 2.5D procedural / simplificar
             ▼
      Renderizador (Remotion para overlay y texto; Three.js por escena)
             │
             ▼
      FFmpeg (una sola codificación final) + QC
```

Reglas duras:

- Una sola ruta de escritura por capa: el proveedor escribe en
  `output/cover_assets/`; la biblioteca en `assets/` (repo privado); el
  renderizador no descarga nada.
- El contador de 50/h se persiste en `state/cover_rate.json` y se consulta antes
  de cada petición; sin cuota se sigue con la biblioteca y lo procedural.
- La clave solo existe como `COVER_API_KEY` en GitHub Secrets; nunca en logs,
  ficheros, commits ni en la biblioteca.

## 3. Ficheros que se tocan

### Nuevos

| Fichero | Función |
|---|---|
| `lib/cover_asset_provider.py` | Cliente real de Coverr: búsqueda, detalle, descarga, validación, caché, contador 50/h, reintentos y 429 |
| `lib/asset_resolver.py` | Orquesta biblioteca → Coverr → alternativa y escribe el registro de uso |
| `lib/asset_request.py` | Modelos Pydantic de las solicitudes de Gemini |
| `tests/test_cover_provider.py` | Pruebas sin red con sesión simulada |
| `tests/test_asset_resolver.py` | Prioridad de fuentes y degradación |

### Modificados

| Fichero | Cambio |
|---|---|
| `lib/asset_discovery.py` | Pasa a consumir las solicitudes de Gemini y delegar en el resolutor (la heurística queda como respaldo) |
| `lib/asset_library_manager.py` | Registra los campos nuevos (id de origen, licencia, hash, procedencia) y busca por hash/tags |
| `lib/procedural_assets.py` | Sigue como alternativa 2.5D (no se elimina) |
| `lib/cinematic/ink.js` | Personaje a la izquierda, sin caída ni balanceo |
| `lib/cinematic/anim_sprite.js` | Animaciones en la zona derecha |
| `src/renderer.py` | Gestos principales (saludo, pensativo, explicativo, hablando), saludo forzado en el cierre, sin `cayendo` |
| `src/captions.py` | Subtítulos abajo (títulos de capítulo arriba) |
| `remotion/src/ChapterTitle.tsx` | Título de capítulo centrado |
| `src/composer.py` | Integra los clips de Coverr como capa de vídeo de la escena |
| `src/quality_control.py` | Chequeos nuevos (personaje a la izquierda, gestos válidos, saludo final, títulos, assets cargados) |
| `.github/workflows/cinematic.yml` | `COVER_API_KEY` como secret; artefactos con los clips usados |

## 4. Fases

1. **Auditoría** — hecha: API verificada, arquitectura actual revisada, límites y
   licencia identificados.
2. **Proveedor** — hecho en código y probado con sesión simulada; falta la clave
   real para una prueba en vivo (consume 1-2 peticiones).
3. **Biblioteca privada** — pendiente: campos nuevos, búsqueda local primero y
   persistencia entre ejecuciones.
4. **Gemini** — pendiente: esquema de solicitudes y validación.
5. **Composición** — en curso: personaje a la izquierda y subtítulos abajo
   hechos; títulos de capítulo hechos en Remotion.
6. **Animaciones** — hecho: cuatro gestos principales, saludo forzado al cierre,
   pose de caída prohibida.
7. **Pruebas** — pendiente: vídeo completo en CI y revisión visual.

## 5. Preguntas abiertas

1. **Licencia**: la documentación dice que la API es gratuita siempre que no se
   revenda ni se use comercialmente y exige el logotipo enlazado. Un canal de
   YouTube monetizado puede entrar en conflicto. ¿Se usa Coverr solo como b-roll
   con atribución visible en la descripción, o se busca un proveedor con licencia
   comercial explícita?
2. **Ilustraciones 2D**: Coverr no las tiene. ¿Se acepta que la zona derecha
   combine b-roll de Coverr con las animaciones 2.5D propias?
