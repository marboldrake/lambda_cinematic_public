/**
 * Desenfoque barato para la profundidad de campo.
 *
 * No se usa un pase de post-proceso (BokehPass) porque en SwiftShader cuesta
 * varios segundos por frame: el desenfoque se calcula **una vez por textura**,
 * reduciendo la imagen a un canvas pequeño con `filter: blur()` y dejando que la
 * GPU de software la estire. El fondo lejano queda suave y el primer plano
 * nítido, que es el efecto que se busca.
 */
import { getTexture } from '../asset_stage.js';

/** @type {Map<string, any | null>} */
const BLUR_CACHE = new Map();

/**
 * Construye (y cachea) la versión difuminada de una textura ya cargada.
 *
 * @param {any} THREE Módulo de Three.js.
 * @param {string} url URL original de la textura.
 * @param {number} radius Radio del desenfoque en píxeles de la imagen reducida.
 * @returns {any | null} Textura difuminada o null si no hay original.
 */
export function blurredTexture(THREE, url, radius = 14) {
  const cacheKey = `${url}|${radius}`;
  if (BLUR_CACHE.has(cacheKey)) {
    return BLUR_CACHE.get(cacheKey);
  }

  const source = getTexture(url);
  const image = source ? source.image : null;
  if (!image) {
    BLUR_CACHE.set(cacheKey, null);
    return null;
  }

  // Se reduce a ~1/5 del tamaño: con un canvas pequeño el blur es gratis y al
  // escalarlo se ve exactamente como un desenfoque gaussiano amplio.
  const ratio = (Number(image.height) || 9) / (Number(image.width) || 16);
  const width = Math.max(48, Math.min(320, Math.round((Number(image.width) || 1080) / 5)));
  const height = Math.max(27, Math.round(width * ratio));

  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext('2d');
  context.filter = `blur(${Math.max(1, Math.round(radius / 2))}px)`;
  context.drawImage(image, 0, 0, width, height);

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.minFilter = THREE.LinearFilter;
  texture.magFilter = THREE.LinearFilter;
  texture.generateMipmaps = false;

  BLUR_CACHE.set(cacheKey, texture);
  return texture;
}
