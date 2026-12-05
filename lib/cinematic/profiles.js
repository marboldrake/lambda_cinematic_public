/**
 * Perfiles visuales de Lambda Cinematic.
 *
 * El render corre sobre SwiftShader (CPU), así que cada efecto tiene un coste
 * medido y se puede apagar. MEDIUM es el predeterminado: da profundidad y luz
 * sin llegar al coste de HIGH.
 */

/** Perfiles disponibles, de más barato a más caro. */
export const PROFILES = ['low', 'medium', 'high'];

/**
 * Ajustes por perfil.
 *
 * - `depthLayers`: capas de fondo con parallax (1 = solo la escena).
 * - `blurLayers`: capas que se pre-difuminan (se calcula una vez por textura).
 * - `blurRadius`: radio del pre-difuminado en píxeles.
 * - `particles`: motas de polvo/atmósfera.
 * - `lightShafts`: haces de luz simulados con planos aditivos.
 * - `inkOutline`: contorno de tinta del personaje (4 copias + original).
 * - `rimLight`: copia aditiva del personaje para el borde cálido.
 * - `grade`: viñeta y tinte comunes.
 * - `cameraNoise`: amplitud del pulso de cámara tipo cámara en mano.
 */
export const PROFILE_SETTINGS = {
  low: {
    depthLayers: 1,
    blurLayers: 0,
    blurRadius: 10,
    particles: 0,
    lightShafts: 0,
    inkOutline: true,
    rimLight: false,
    grade: true,
    cameraNoise: 0.25,
  },
  medium: {
    depthLayers: 2,
    blurLayers: 1,
    blurRadius: 14,
    particles: 140,
    lightShafts: 2,
    inkOutline: true,
    rimLight: true,
    grade: true,
    cameraNoise: 0.5,
  },
  high: {
    depthLayers: 3,
    blurLayers: 2,
    blurRadius: 20,
    particles: 280,
    lightShafts: 3,
    inkOutline: true,
    rimLight: true,
    grade: true,
    cameraNoise: 0.8,
  },
};

/**
 * Normaliza el perfil pedido.
 *
 * @param {string} name Nombre del perfil (low/medium/high, sin distinguir mayúsculas).
 * @returns {{name: string, settings: object}} Perfil válido y su configuración.
 */
export function resolveProfile(name) {
  const normalized = String(name ?? '').toLowerCase().trim();
  const profile = PROFILES.includes(normalized) ? normalized : 'medium';
  return { name: profile, settings: PROFILE_SETTINGS[profile] };
}
