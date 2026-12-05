/**
 * Plantilla de la escena `hook`: el gancho del Short.
 *
 * Añade un aro que se expande al arrancar para reforzar el "golpe" inicial y un
 * pulso leve del personaje. El movimiento de cámara viene del guion.
 */
import { applyCameraMove } from '../lib/camera_moves.js';

/**
 * Construye la escena del gancho.
 *
 * @param {object} context
 * @param {any} context.THREE Módulo de Three.js.
 * @param {any} context.camera Cámara de la escena.
 * @param {any} context.character Personaje devuelto por createCharacter.
 * @param {any} context.background Fondo devuelto por createBackground.
 * @param {any} context.params Payload de la escena (template, camera_move, ...).
 * @returns {{update: (t: number) => void}}
 */
export function buildScene({ THREE, scene, camera, character, background, params }) {
  const duration = Number(params.duration_sec) || 3;

  const ring = new THREE.Mesh(
    new THREE.RingGeometry(0.78, 0.88, 64),
    new THREE.MeshBasicMaterial({
      color: 0x62e0ff,
      transparent: true,
      opacity: 0.9,
      side: THREE.DoubleSide,
    })
  );
  ring.position.set(0, -0.75, 0.8);
  scene.add(ring);

  return {
    /**
     * Actualiza cámara, personaje, fondo y el aro del gancho.
     *
     * @param {number} t Tiempo absoluto de la escena en segundos.
     * @returns {void}
     */
    update(t) {
      applyCameraMove(camera, params.camera_move, t, duration);
      character.update(t);
      background.update(t);

      const progress = Math.min(t / Math.max(duration, 0.001), 1);
      ring.scale.setScalar(0.6 + progress * 1.1);
      ring.material.opacity = Math.max(0, 0.9 - progress * 0.9);

      const pulse = 1 + Math.sin(t * 9) * 0.02;
      character.group.scale.setScalar(pulse);
    },
  };
}
