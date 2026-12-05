/**
 * Plantilla de la escena `climax`: el pico de tensión.
 *
 * Personaje con vibración corta y un halo que pulsa con el ritmo. La cámara
 * suele venir en `shake` o `zoom_out` desde el guion.
 */
import { applyCameraMove } from '../lib/camera_moves.js';

/**
 * Construye la escena del clímax.
 *
 * @param {object} context
 * @param {any} context.THREE Módulo de Three.js.
 * @param {any} context.scene Escena de Three.js.
 * @param {any} context.camera Cámara de la escena.
 * @param {any} context.character Personaje devuelto por createCharacter.
 * @param {any} context.background Fondo devuelto por createBackground.
 * @param {any} context.params Payload de la escena.
 * @returns {{update: (t: number) => void}}
 */
export function buildScene({ THREE, scene, camera, character, background, params }) {
  const duration = Number(params.duration_sec) || 4;

  const halo = new THREE.Mesh(
    new THREE.CircleGeometry(1.9, 64),
    new THREE.MeshBasicMaterial({
      color: 0xff5a3c,
      transparent: true,
      opacity: 0.18,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    })
  );
  halo.position.set(0, -0.2, -0.4);
  scene.add(halo);

  return {
    /**
     * Actualiza cámara, personaje, fondo y halo.
     *
     * @param {number} t Tiempo absoluto de la escena en segundos.
     * @returns {void}
     */
    update(t) {
      applyCameraMove(camera, params.camera_move, t, duration);
      character.update(t);
      background.update(t);

      const beat = Math.sin(t * Math.PI * 2 * 1.6);
      halo.scale.setScalar(1 + beat * 0.08);
      halo.material.opacity = 0.16 + Math.max(beat, 0) * 0.12;

      character.group.rotation.z = Math.sin(t * 26) * 0.018;
    },
  };
}
