/**
 * Cámara cinematográfica: movimientos largos y suaves más un pulso de cámara en
 * mano muy leve. Nada de física ni de relojes propios: `update(t)` recibe el
 * tiempo que inyecta Python, así el render es determinista.
 */

const TAU = Math.PI * 2;

/**
 * Suavizado coseno (arranque y frenada suaves).
 *
 * @param {number} value Progreso 0..1.
 * @returns {number} Progreso suavizado.
 */
function ease(value) {
  const clamped = Math.min(Math.max(value, 0), 1);
  return 0.5 - Math.cos(Math.PI * clamped) / 2;
}

/**
 * Ruido determinista y barato (suma de senos) para el pulso de cámara.
 *
 * @param {number} t Tiempo en segundos.
 * @param {number} seed Semilla de la escena.
 * @returns {number} Valor en [-1, 1].
 */
function handheld(t, seed) {
  return (
    Math.sin(t * 0.83 + seed) * 0.6 +
    Math.sin(t * 1.61 + seed * 2.3) * 0.3 +
    Math.sin(t * 2.77 + seed * 0.7) * 0.1
  );
}

/**
 * Coloca la cámara según el movimiento y el perfil.
 *
 * @param {any} camera Cámara de Three.js.
 * @param {object} options
 * @param {string} options.move dolly_in | dolly_out | pan_left | pan_right | shake | static.
 * @param {number} options.time Tiempo desde el inicio de la escena.
 * @param {number} options.duration Duración de la escena.
 * @param {number} [options.noise] Amplitud del pulso (0 = sin pulso).
 * @param {number} [options.seed] Semilla para variar el pulso por escena.
 * @param {number} [options.baseZ] Distancia base.
 * @returns {void}
 */
export function updateCamera(camera, options) {
  const {
    move = 'static',
    time = 0,
    duration = 1,
    noise = 0.5,
    seed = 0,
    baseZ = 11,
    baseY = 0.35,
  } = options;

  const progress = ease(duration > 0 ? time / duration : 0);
  let x = 0;
  let y = baseY;
  let z = baseZ;

  switch (move) {
    case 'dolly_in':
      z = baseZ - 2.6 * progress;
      break;
    case 'dolly_out':
      z = baseZ - 2.6 + 2.6 * progress;
      break;
    case 'pan_left':
      x = -1.6 + 3.2 * progress;
      break;
    case 'pan_right':
      x = 1.6 - 3.2 * progress;
      break;
    case 'shake': {
      const decay = 1 - 0.5 * progress;
      x = Math.sin(time * 33) * 0.06 * decay;
      y = baseY + Math.sin(time * 41) * 0.05 * decay;
      break;
    }
    case 'static':
    default:
      break;
  }

  const wobble = noise * 0.012;
  x += handheld(time * TAU, seed) * wobble;
  y += handheld(time * TAU + 1.7, seed + 3) * wobble;

  camera.position.set(x, y, z);
  camera.lookAt(0, baseY, 0);
}
