/**
 * Carga y caché de texturas de assets.
 *
 * Los PNG del catálogo (personajes, fondos, overlays) se cargan **una sola vez
 * por proceso del navegador**: el renderizador crea una página y la reutiliza
 * para todas las escenas del vídeo, así que la caché evita descargas y
 * decodificaciones repetidas.
 *
 * Las texturas se reescalan a un máximo de 1600 px de lado: los originales
 * pueden pasar de 4000 px y con SwiftShader (render por CPU) eso multiplica el
 * coste por frame sin ganar nitidez a 1080x1920.
 */

/** Lado máximo de textura, en píxeles. */
const MAX_TEXTURE_PX = 1600;

/** @type {Map<string, any | null>} */
const TEXTURE_CACHE = new Map();

/**
 * Descarga una imagen como elemento HTML.
 *
 * @param {string} url URL de la imagen.
 * @returns {Promise<HTMLImageElement>} Imagen cargada.
 */
function loadImage(url) {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error(`no se pudo cargar ${url}`));
    image.src = url;
  });
}

/**
 * Crea la textura de Three.js, redimensionando si la imagen es enorme.
 *
 * @param {any} THREE Módulo de Three.js.
 * @param {HTMLImageElement} image Imagen cargada.
 * @returns {any} Textura lista para usar.
 */
function toTexture(THREE, image) {
  const longest = Math.max(image.width, image.height);
  let texture;

  if (longest <= MAX_TEXTURE_PX) {
    texture = new THREE.Texture(image);
  } else {
    const scale = MAX_TEXTURE_PX / longest;
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(image.width * scale));
    canvas.height = Math.max(1, Math.round(image.height * scale));
    const context = canvas.getContext('2d');
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    texture = new THREE.CanvasTexture(canvas);
  }

  texture.colorSpace = THREE.SRGBColorSpace;
  texture.minFilter = THREE.LinearFilter;
  texture.magFilter = THREE.LinearFilter;
  texture.generateMipmaps = false;
  texture.needsUpdate = true;
  return texture;
}

/**
 * Precarga un conjunto de URLs y guarda las texturas en la caché.
 *
 * @param {any} THREE Módulo de Three.js.
 * @param {string[]} urls URLs relativas servidas por el servidor local.
 * @returns {Promise<Map<string, any | null>>} Caché con todas las URLs pedidas.
 */
export async function preloadTextures(THREE, urls) {
  const unique = [...new Set((urls ?? []).filter(Boolean))];
  const pending = [];

  for (const url of unique) {
    if (TEXTURE_CACHE.has(url)) {
      continue;
    }
    pending.push(
      loadImage(url)
        .then((image) => {
          TEXTURE_CACHE.set(url, toTexture(THREE, image));
        })
        .catch(() => {
          // Un asset que no carga no debe tumbar el render: se cae al procedural.
          TEXTURE_CACHE.set(url, null);
        })
    );
  }

  await Promise.all(pending);
  return TEXTURE_CACHE;
}

/**
 * Devuelve una textura ya cargada.
 *
 * @param {string} url URL pedida.
 * @returns {any | null} Textura o null si no se pudo cargar.
 */
export function getTexture(url) {
  return url ? TEXTURE_CACHE.get(url) ?? null : null;
}

/**
 * Crea un plano con una textura, ajustado a un alto lógico.
 *
 * @param {any} THREE Módulo de Three.js.
 * @param {any} texture Textura ya cargada.
 * @param {number} height Alto del plano en unidades de escena.
 * @returns {any} Mesh listo para añadir a un grupo.
 */
export function makeImagePlane(THREE, texture, height) {
  const image = texture.image ?? {};
  const pixelWidth = Number(image.width) || 1;
  const pixelHeight = Number(image.height) || 1;
  const width = height * (pixelWidth / pixelHeight);

  const material = new THREE.MeshBasicMaterial({
    map: texture,
    transparent: true,
    depthWrite: false,
    toneMapped: false,
  });
  return new THREE.Mesh(new THREE.PlaneGeometry(width, height), material);
}

/**
 * Overlay estático (logo, gráfico, icono) en la esquina inferior derecha.
 *
 * @param {any} THREE Módulo de Three.js.
 * @param {string} url URL de la imagen del overlay.
 * @returns {{group: any, update: (t: number) => void} | null}
 */
export function createOverlay(THREE, url) {
  const texture = getTexture(url);
  if (!texture) {
    return null;
  }
  const group = new THREE.Group();
  const plane = makeImagePlane(THREE, texture, 1.6);
  plane.position.set(0, 0, 0);
  group.add(plane);
  group.position.set(1.05, -2.35, 2.2);

  return {
    group,
    /**
     * Aparición suave y flotación mínima.
     *
     * @param {number} t Tiempo en segundos.
     * @returns {void}
     */
    update(t) {
      const appear = Math.min(Math.max(t / 0.6, 0), 1);
      group.scale.setScalar(0.85 + 0.15 * appear);
      group.position.y = -2.35 + Math.sin(t * 1.1) * 0.05;
      group.children[0].material.opacity = appear;
    },
  };
}
