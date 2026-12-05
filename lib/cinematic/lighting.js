/**
 * Iluminación cinematográfica sin sombras dinámicas.
 *
 * Todo son planos aditivos: haces de luz (light shafts) y un acento cálido que
 * separa al personaje del fondo. En SwiftShader es mucho más barato que luces
 * con sombra y el resultado lee igual de cinematográfico.
 */

/**
 * Haz de luz: un plano alargado en diagonal con degradado aditivo.
 *
 * @param {any} THREE Módulo de Three.js.
 * @param {object} options
 * @param {number} options.color Color del haz.
 * @param {number} [options.width] Ancho del haz.
 * @param {number} [options.height] Largo del haz.
 * @param {number} [options.opacity] Intensidad.
 * @param {number} [options.angle] Inclinación en radianes.
 * @param {[number, number]} [options.position] Posición (x, y).
 * @returns {any} Mesh del haz.
 */
export function createLightShaft(THREE, options) {
  const {
    color = 0xffe6c0,
    width = 0.55,
    height = 16,
    opacity = 0.09,
    angle = -0.32,
    position = [-1.6, 2.2],
  } = options;

  const uniforms = {
    uColor: { value: new THREE.Color(color) },
    uOpacity: { value: opacity },
  };

  const material = new THREE.ShaderMaterial({
    uniforms,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
    vertexShader: `
      varying vec2 vUv;
      void main() {
        vUv = uv;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }
    `,
    fragmentShader: `
      uniform vec3 uColor;
      uniform float uOpacity;
      varying vec2 vUv;
      void main() {
        // Degradado a lo largo del haz y caída en los bordes.
        float along = smoothstep(0.0, 0.35, vUv.y) * (1.0 - smoothstep(0.55, 1.0, vUv.y));
        float across = 1.0 - abs(vUv.x - 0.5) * 2.0;
        across = pow(clamp(across, 0.0, 1.0), 1.6);
        float alpha = along * across * uOpacity;
        if (alpha <= 0.001) discard;
        gl_FragColor = vec4(uColor, alpha);
      }
    `,
  });

  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(width, height), material);
  mesh.position.set(position[0], position[1], 1.2);
  mesh.rotation.z = angle;
  return mesh;
}

/**
 * Monta los haces de luz del perfil activo.
 *
 * @param {any} THREE Módulo de Three.js.
 * @param {any} group Grupo de la escena donde añadirlos.
 * @param {number} count Número de haces (0, 1, 2 o 3).
 * @param {number} seed Semilla para variar la posición por escena.
 * @returns {any[]} Haces creados.
 */
export function addLightShafts(THREE, group, count, seed) {
  const shafts = [];
  const presets = [
    { color: 0xffd9a0, position: [-1.7, 2.0], angle: -0.42, opacity: 0.11 },
    { color: 0x9fc4ff, position: [1.9, 2.4], angle: 0.48, opacity: 0.08 },
    { color: 0xffb9d8, position: [0.2, 2.8], angle: 0.08, opacity: 0.06 },
  ];

  for (let index = 0; index < Math.min(count, presets.length); index += 1) {
    const preset = presets[(index + seed) % presets.length];
    const shaft = createLightShaft(THREE, {
      color: preset.color,
      position: [preset.position[0], preset.position[1] + (seed % 3) * 0.08],
      angle: preset.angle,
      opacity: preset.opacity,
    });
    group.add(shaft);
    shafts.push(shaft);
  }
  return shafts;
}

/**
 * Acento cálido detrás del personaje (separación de plano).
 *
 * @param {any} THREE Módulo de Three.js.
 * @param {number} width Ancho.
 * @param {number} height Alto.
 * @param {number} color Color del halo.
 * @returns {any} Mesh aditivo.
 */
export function createRimGlow(THREE, width, height, color = 0xffb066) {
  const material = new THREE.MeshBasicMaterial({
    color,
    transparent: true,
    opacity: 0.18,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  });
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(width, height), material);
  mesh.position.set(0, -1.8, 0.45);
  return mesh;
}

/**
 * Motas de polvo/atmósfera que flotan y dan profundidad sin ser estáticas.
 *
 * @param {any} THREE Módulo de Three.js.
 * @param {number} count Número de partículas.
 * @param {number} seed Semilla determinista.
 * @returns {{points: any, update: (t: number) => void}}
 */
export function createAtmosphere(THREE, count, seed = 1) {
  const positions = new Float32Array(Math.max(count, 1) * 3);
  let random = seed * 9301 + 49297;

  const next = () => {
    random = (random * 9301 + 49297) % 233280;
    return random / 233280;
  };

  for (let index = 0; index < count; index += 1) {
    positions[index * 3] = (next() - 0.5) * 9;
    positions[index * 3 + 1] = (next() - 0.5) * 14;
    positions[index * 3 + 2] = -1 + next() * 4;
  }

  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));

  const points = new THREE.Points(
    geometry,
    new THREE.PointsMaterial({
      color: 0xfff0d0,
      size: 0.045,
      transparent: true,
      opacity: 0.55,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    })
  );

  return {
    points,
    update(t) {
      points.rotation.y = Math.sin(t * 0.05) * 0.12;
      points.position.y = Math.sin(t * 0.18) * 0.12;
    },
  };
}
