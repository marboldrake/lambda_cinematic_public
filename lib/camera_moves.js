/**
 * Movimientos de cámara compartidos por las cuatro plantillas de escena.
 *
 * Todas las funciones reciben un tiempo absoluto `t` en segundos (lo controla
 * Playwright desde Python) y la duración de la escena para normalizar el
 * recorrido. No usan `requestAnimationFrame` ni relojes propios.
 */

/** @typedef {import('three')} THREE */

const SHAKE_FREQ_X = 37.0;
const SHAKE_FREQ_Y = 43.0;
const SHAKE_FREQ_Z = 29.0;

/**
 * Desplaza la cámara según el movimiento pedido.
 *
 * @param {any} camera Cámara de Three.js ya creada.
 * @param {string} move Uno de: dolly_in, pan_left, pan_right, shake, static, zoom_out.
 * @param {number} t Tiempo en segundos desde el inicio de la escena.
 * @param {number} durationSeconds Duración total de la escena.
 * @param {{baseZ?: number, baseY?: number}} [options] Posición base de la cámara.
 * @returns {void}
 */
export function applyCameraMove(camera, move, t, durationSeconds, options = {}) {
  const baseZ = options.baseZ ?? 9.5;
  const baseY = options.baseY ?? 0.4;
  const progress = durationSeconds > 0 ? Math.min(Math.max(t / durationSeconds, 0), 1) : 0;

  camera.position.set(0, baseY, baseZ);
  camera.rotation.set(0, 0, 0);
  camera.lookAt(0, baseY, 0);

  switch (move) {
    case 'dolly_in': {
      camera.position.z = baseZ - 3.6 * easeInOut(progress);
      break;
    }
    case 'zoom_out': {
      camera.position.z = baseZ - 3.6 + 4.2 * easeInOut(progress);
      break;
    }
    case 'pan_left': {
      camera.position.x = -2.2 + 4.4 * easeInOut(progress);
      break;
    }
    case 'pan_right': {
      camera.position.x = 2.2 - 4.4 * easeInOut(progress);
      break;
    }
    case 'shake': {
      const decay = 1 - 0.45 * progress;
      camera.position.x = Math.sin(t * SHAKE_FREQ_X) * 0.11 * decay;
      camera.position.y = baseY + Math.sin(t * SHAKE_FREQ_Y) * 0.08 * decay;
      camera.position.z = baseZ + Math.sin(t * SHAKE_FREQ_Z) * 0.05 * decay;
      break;
    }
    case 'static':
    default: {
      break;
    }
  }

  camera.lookAt(0, baseY, 0);
}

/**
 * Suavizado coseno para que los desplazamientos no arranquen a golpe.
 *
 * @param {number} value Progreso entre 0 y 1.
 * @returns {number} Progreso suavizado.
 */
function easeInOut(value) {
  return 0.5 - Math.cos(Math.PI * value) / 2;
}
