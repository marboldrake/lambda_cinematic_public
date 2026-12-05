/**
 * Plantilla `context`: sitúa la historia justo después del gancho.
 *
 * A diferencia del hook, aquí no hay golpe visual: se enmarca el plano con dos
 * corchetes laterales que entran desde fuera y un velo de color suave, para que
 * el espectador entienda "esto va de algo concreto". El movimiento de cámara y
 * los assets vienen del guion.
 */
import { applyCameraMove } from '../lib/camera_moves.js';

/**
 * Construye la escena de contexto.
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

  /** @type {any[]} */
  const brackets = [];
  for (const side of [-1, 1]) {
    const bracket = new THREE.Mesh(
      new THREE.PlaneGeometry(0.12, 3.4),
      new THREE.MeshBasicMaterial({
        color: 0x8fd8ff,
        transparent: true,
        opacity: 0.0,
        depthWrite: false,
      })
    );
    bracket.position.set(side * 1.55, 0.5, 1.2);
    scene.add(bracket);
    brackets.push(bracket);
  }

  const veil = new THREE.Mesh(
    new THREE.PlaneGeometry(9, 16),
    new THREE.MeshBasicMaterial({
      color: 0x0a1630,
      transparent: true,
      opacity: 0.0,
      depthWrite: false,
    })
  );
  veil.position.set(0, 0, 0.4);
  scene.add(veil);

  return {
    /**
     * Actualiza cámara, personaje, fondo y el enmarcado de contexto.
     *
     * @param {number} t Tiempo absoluto de la escena en segundos.
     * @returns {void}
     */
    update(t) {
      applyCameraMove(camera, params.camera_move, t, duration);
      character.update(t);
      background.update(t);

      const progress = Math.min(t / Math.max(duration, 0.001), 1);
      const enter = Math.min(progress / 0.35, 1);
      const eased = 0.5 - Math.cos(Math.PI * enter) / 2;

      brackets.forEach((bracket, index) => {
        const side = index === 0 ? -1 : 1;
        bracket.position.x = side * (1.9 - 0.35 * eased);
        bracket.material.opacity = 0.55 * eased;
      });

      veil.material.opacity = 0.18 * (1 - progress * 0.4);
    },
  };
}
