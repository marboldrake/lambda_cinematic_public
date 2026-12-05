/**
 * Plantilla de la escena `close`: cierre del Short.
 *
 * Fundido a negro progresivo sobre el último 20 % de la escena. El texto de
 * cierre no se dibuja aquí: va quemado en los subtítulos (.ass) del compositor,
 * para que se vea nítido a 1080x1920.
 */
import { applyCameraMove } from '../lib/camera_moves.js';

/**
 * Construye la escena de cierre.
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
  const duration = Number(params.duration_sec) || 3;

  const fadeMaterial = new THREE.MeshBasicMaterial({
    color: 0x000000,
    transparent: true,
    opacity: 0,
    depthWrite: false,
  });
  const fadePlane = new THREE.Mesh(new THREE.PlaneGeometry(24, 40), fadeMaterial);
  fadePlane.position.set(0, 0, 5);
  scene.add(fadePlane);

  return {
    /**
     * Actualiza cámara, personaje, fondo y el fundido final.
     *
     * @param {number} t Tiempo absoluto de la escena en segundos.
     * @returns {void}
     */
    update(t) {
      applyCameraMove(camera, params.camera_move, t, duration);
      character.update(t);
      background.update(t);

      const progress = Math.min(t / Math.max(duration, 0.001), 1);
      const fadeStart = 0.8;
      fadeMaterial.opacity =
        progress <= fadeStart ? 0 : Math.min((progress - fadeStart) / (1 - fadeStart), 1);

      character.group.scale.setScalar(1 - progress * 0.04);
    },
  };
}
