/**
 * Escenario cinematográfico: fondo por capas con profundidad, niebla y grade.
 *
 * Tres planos del mismo arte a distintas distancias (lejos difuminado, medio
 * nítido y cerca difuminado como "fuera de foco") generan parallax real cuando
 * la cámara se mueve. El número de capas lo decide el perfil visual; el blur se
 * precalcula una vez por textura, así que no hay pases por frame.
 */
import { getTexture, makeImagePlane } from '../asset_stage.js';
import { blurredTexture } from './dof.js';
import { addLightShafts, createAtmosphere } from './lighting.js';

/** Configuración de las capas: distancia, alto, altura en el cuadro y difuminado. */
const LAYER_PRESETS = {
  far: { z: -9, y: 0.6, height: 19, blur: true, opacity: 1.0, drift: 0.04 },
  mid: { z: -3, y: 0.4, height: 12, blur: false, opacity: 1.0, drift: 0.10 },
  // El primer plano solo cubre la franja baja (hierba/rocas fuera de foco) y va
  // por delante del personaje a la altura de las piernas, no de la cara.
  near: { z: 1.2, y: -3.3, height: 6, blur: true, opacity: 0.3, drift: 0.18 },
};

/**
 * Viñeta y tinte comunes a todas las escenas.
 *
 * @param {any} THREE Módulo de Three.js.
 * @param {{shadow: number, highlight: number}} colors Colores del grade.
 * @returns {any} Mesh a pantalla completa.
 */
function createGrade(THREE, colors) {
  const uniforms = {
    uShadow: { value: new THREE.Color(colors.shadow) },
    uHighlight: { value: new THREE.Color(colors.highlight) },
    uStrength: { value: colors.strength },
  };

  const material = new THREE.ShaderMaterial({
    uniforms,
    transparent: true,
    depthWrite: false,
    depthTest: false,
    vertexShader: `
      varying vec2 vUv;
      void main() {
        vUv = uv;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }
    `,
    fragmentShader: `
      uniform vec3 uShadow;
      uniform vec3 uHighlight;
      uniform float uStrength;
      varying vec2 vUv;
      void main() {
        // Viñeta: oscurece las esquinas sin tocar el centro.
        vec2 centered = vUv - 0.5;
        float vignette = smoothstep(0.30, 0.78, length(centered) * 1.35);
        // Tinte: sombras hacia el color frío y altas luces hacia el cálido.
        float luma = dot(texture2D(uShadow, vec2(0.0)).rgb, vec3(1.0)) * 0.0;
        vec3 tint = mix(uShadow, uHighlight, vUv.y);
        float alpha = (vignette * 0.55 + 0.10) * uStrength + luma;
        gl_FragColor = vec4(tint, clamp(alpha, 0.0, 0.85));
      }
    `,
  });

  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(60, 60), material);
  mesh.position.set(0, 0.4, 7);
  return mesh;
}

/**
 * Crea el escenario completo de una escena.
 *
 * @param {any} THREE Módulo de Three.js.
 * @param {object} options
 * @param {object} options.settings Ajustes del perfil (`PROFILE_SETTINGS[perfil]`).
 * @param {string} options.textureUrl URL del fondo principal.
 * @param {number} [options.seed] Semilla de la escena.
 * @param {{shadow: number, highlight: number, strength: number}} [options.grade]
 * @returns {{group: any, update: (t: number) => void, variant: string}}
 */
export function createCinematicStage(THREE, options) {
  const { settings, textureUrl, seed = 0 } = options;
  const gradeColors = options.grade ?? {
    shadow: 0x0a1630,
    highlight: 0xffc38a,
    strength: 0.85,
  };

  const group = new THREE.Group();
  const texture = getTexture(textureUrl ?? '');

  let layers = [];
  if (texture) {
    const wanted = ['far', 'mid', 'near'].slice(0, Math.max(1, settings.depthLayers));
    let index = 0;
    for (const name of wanted) {
      const preset = LAYER_PRESETS[name];
      const useBlur = preset.blur && settings.blurLayers > 0 && index < settings.blurLayers + 1;
      const layerTexture = useBlur
        ? blurredTexture(THREE, textureUrl, settings.blurRadius) ?? texture
        : texture;
      const plane = makeImagePlane(THREE, layerTexture, preset.height);
      plane.position.set(0, preset.y, preset.z);
      if (preset.opacity < 1) {
        plane.material.opacity = preset.opacity;
      }
      group.add(plane);
      layers.push({ mesh: plane, drift: preset.drift, baseY: preset.y, baseZ: preset.z });
      index += 1;
    }
  }

  const shafts = addLightShafts(THREE, group, settings.lightShafts, seed % 3);
  const atmosphere = settings.particles > 0 ? createAtmosphere(THREE, settings.particles, seed + 1) : null;
  if (atmosphere) {
    group.add(atmosphere.points);
  }

  const grade = settings.grade ? createGrade(THREE, gradeColors) : null;
  if (grade) {
    group.add(grade);
  }

  return {
    group,
    variant: texture ? 'asset-cinematic' : 'empty',
    /**
     * Mueve cada capa a distinta velocidad (parallax) y anima luz y polvo.
     *
     * @param {number} t Tiempo absoluto de la escena en segundos.
     * @returns {void}
     */
    update(t) {
      for (const layer of layers) {
        layer.mesh.position.x = Math.sin(t * 0.11 + seed) * layer.drift;
        layer.mesh.position.y = layer.baseY + Math.sin(t * 0.08 + seed * 0.5) * layer.drift * 0.4;
      }
      for (const [index, shaft] of shafts.entries()) {
        shaft.material.uniforms.uOpacity.value =
          (0.10 + 0.05 * Math.sin(t * 0.6 + index)) * (1 + 0.2 * Math.sin(t * 0.21));
      }
      if (atmosphere) {
        atmosphere.update(t);
      }
    },
  };
}
