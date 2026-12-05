/**
 * Plantilla de la escena `development`: el cuerpo del Short.
 *
 * Se distingue del resto por una barra de progreso fina en la parte inferior,
 * que marca el avance de la escena. El protagonismo lo lleva la narración.
 */
import { applyCameraMove } from '../lib/camera_moves.js';

/**
 * Construye la escena de desarrollo.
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

  const track = new THREE.Mesh(
    new THREE.PlaneGeometry(1.8, 0.035),
    new THREE.MeshBasicMaterial({ color: 0x1d2b4a, transparent: true, opacity: 0.9 })
  );
  track.position.set(0, -2.55, 1.2);
  scene.add(track);

  const bar = new THREE.Mesh(
    new THREE.PlaneGeometry(1.8, 0.035),
    new THREE.MeshBasicMaterial({ color: 0x62e0ff })
  );
  bar.position.set(0, -2.55, 1.21);
  bar.scale.x = 0.001;
  scene.add(bar);

  return {
    /**
     * Actualiza cámara, personaje, fondo y la barra de progreso.
     *
     * @param {number} t Tiempo absoluto de la escena en segundos.
     * @returns {void}
     */
    update(t) {
      applyCameraMove(camera, params.camera_move, t, duration);
      character.update(t);
      background.update(t);

      const progress = Math.min(Math.max(t / Math.max(duration, 0.001), 0), 1);
      bar.scale.x = Math.max(progress, 0.001);
      bar.position.x = -0.9 + 0.9 * progress;

      // Respiración: escala muy leve para que el personaje no quede congelado.
      const breath = 1 + Math.sin(t * 2.2) * 0.008;
      character.group.scale.setScalar(breath);
    },
  };
}
