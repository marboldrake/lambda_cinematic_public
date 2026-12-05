/**
 * Animación 2.5D en pantalla a partir de una hoja de sprites.
 *
 * El generador de Python (``lib/procedural_assets.py``) produce una tira
 * horizontal de N celdas. Aquí se dibuja un plano con la textura completa y se
 * desplazan las UVs en `update(t)`: una sola malla y ninguna carga por frame.
 *
 * Se coloca en el lateral más alejado del personaje y por encima de la franja de
 * subtítulos para no tapar ni al uno ni a los otros.
 */
import { getTexture } from '../asset_stage.js';

/** Lado lógico del plano en unidades de escena. */
const SIZE = 2.4;
/** Altura a la que flota. */
const BASE_Y = -1.1;
/** Desplazamiento lateral respecto al personaje (zona derecha). */
const SIDE_X = 1.35;

/**
 * Crea el plano animado.
 *
 * @param {any} THREE Módulo de Three.js.
 * @param {object} spec Especificación `{url, frames, fps, start_sec, anchor}`.
 * @param {any} group Grupo de la escena.
 * @returns {{update: (t: number) => void, visible: boolean}}
 */
export function createSpriteAnimation(THREE, spec, group) {
  const texture = getTexture(spec?.url ?? '');
  if (!texture || !spec) {
    return { update() {}, visible: false };
  }

  const frames = Math.max(1, Number(spec.frames) || 1);
  const fps = Math.max(1, Number(spec.fps) || 12);
  const startSec = Math.max(0, Number(spec.start_sec) || 0);
  const side = spec.anchor === 'right' ? -1 : 1;

  // La textura se trocea en N celdas con `repeat` y `offset`.
  const material = new THREE.MeshBasicMaterial({
    map: texture,
    transparent: true,
    depthWrite: false,
    toneMapped: false,
  });
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(SIZE, SIZE), material);
  mesh.position.set(side * SIDE_X, BASE_Y, 0.9);
  mesh.scale.setScalar(0.9);
  mesh.visible = false;
  group.add(mesh);

  const original = texture.repeat.clone();
  texture.repeat.set(1 / frames, 1);
  texture.offset.set(0, 0);
  texture.needsUpdate = true;

  return {
    visible: true,
    /**
     * Cambia de celda y hace entrar el plano con un rebote corto.
     *
     * @param {number} t Tiempo absoluto de la escena en segundos.
     * @returns {void}
     */
    update(t) {
      if (t < startSec) {
        mesh.visible = false;
        return;
      }
      mesh.visible = true;
      const local = t - startSec;
      const index = Math.floor(local * fps) % frames;
      texture.offset.x = index / frames;
      texture.needsUpdate = true;

      const enter = Math.min(local / 0.35, 1);
      const pop = 0.9 + 0.1 * enter + Math.sin(local * 3.2) * 0.012;
      mesh.scale.setScalar(pop);
      mesh.position.y = BASE_Y + Math.sin(local * 1.6) * 0.05;
      material.opacity = enter;

      // Restaura el repeat al terminar por si la textura se comparte.
      if (t < startSec - 0.001) {
        texture.repeat.copy(original);
      }
    },
  };
}
