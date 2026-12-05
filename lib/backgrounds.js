/**
 * Fondos del Short: imagen del catálogo si existe, si no procedural.
 *
 * El camino con imagen usa un plano texturizado con parallax suave y un velo
 * oscuro para que el subtítulo se lea. El camino procedural mantiene las cuatro
 * variantes históricas (`grid`, `gradient`, `particles`, `cityscape`).
 * Cada fondo devuelve `{ group, update(t) }`; `update` recibe el tiempo absoluto
 * en segundos y solo desplaza capas, nunca recrea geometría.
 */
import { getTexture, makeImagePlane } from './asset_stage.js';

/**
 * Crea el fondo pedido.
 *
 * @param {any} THREE Módulo de Three.js.
 * @param {string} variant grid | gradient | particles | cityscape.
 * @param {{width?: number, height?: number, textureUrl?: string}} [options]
 * @returns {{group: any, update: (t: number) => void, variant: string}}
 */
export function createBackground(THREE, variant, options = {}) {
  const group = new THREE.Group();
  group.position.z = -6;
  const width = options.width ?? 12;
  const height = options.height ?? 22;

  const assetTexture = getTexture(options.textureUrl ?? '');
  if (assetTexture) {
    // Encaje "cover": el fondo llena el marco vertical completo; el sobrante se
    // recorta a los lados. La cámara ve ~10,9 x 5,8 unidades en ese plano.
    const plane = makeImagePlane(THREE, assetTexture, 11.0);
    plane.position.set(0, 0.4, 3.0);
    group.add(plane);

    const scrim = new THREE.Mesh(
      new THREE.PlaneGeometry(12, 22),
      new THREE.MeshBasicMaterial({
        color: 0x05060c,
        transparent: true,
        opacity: 0.22,
        depthWrite: false,
      })
    );
    scrim.position.set(0, 0, 4.4);
    group.add(scrim);

    return {
      group,
      /**
       * Parallax lento del fondo (muy leve: el personaje manda en la escena).
       *
       * @param {number} t Tiempo absoluto en segundos.
       * @returns {void}
       */
      update(t) {
        plane.position.x = Math.sin(t * 0.12) * 0.14;
        plane.position.y = 0.4 + Math.sin(t * 0.09) * 0.06;
      },
      variant: options.textureUrl ? 'asset' : variant,
    };
  }

  let update = () => {};

  if (variant === 'gradient') {
    ({ update } = buildGradient(THREE, group, width, height));
  } else if (variant === 'particles') {
    ({ update } = buildParticles(THREE, group, width, height));
  } else if (variant === 'cityscape') {
    ({ update } = buildCityscape(THREE, group, width, height));
  } else {
    ({ update } = buildGrid(THREE, group, width, height));
  }

  return { group, update, variant };
}

/**
 * Degradado vertical animado con un shader mínimo.
 *
 * @param {any} THREE Módulo de Three.js.
 * @param {any} group Grupo contenedor.
 * @param {number} width Ancho del plano.
 * @param {number} height Alto del plano.
 * @returns {{update: (t: number) => void}}
 */
function buildGradient(THREE, group, width, height) {
  const uniforms = {
    uTime: { value: 0 },
    uTop: { value: new THREE.Color(0x14214f) },
    uBottom: { value: new THREE.Color(0x3a1550) },
  };

  const material = new THREE.ShaderMaterial({
    uniforms,
    vertexShader: `
      varying vec2 vUv;
      void main() {
        vUv = uv;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }
    `,
    fragmentShader: `
      uniform float uTime;
      uniform vec3 uTop;
      uniform vec3 uBottom;
      varying vec2 vUv;
      void main() {
        float wave = sin(vUv.y * 6.0 + uTime * 0.6) * 0.04;
        vec3 color = mix(uBottom, uTop, clamp(vUv.y + wave, 0.0, 1.0));
        gl_FragColor = vec4(color, 1.0);
        #include <colorspace_fragment>
      }
    `,
  });

  const plane = new THREE.Mesh(new THREE.PlaneGeometry(width, height), material);
  group.add(plane);

  return {
    update: (t) => {
      uniforms.uTime.value = t;
    },
  };
}

/**
 * Rejilla en perspectiva que se desplaza hacia abajo (efecto de avance).
 *
 * @param {any} THREE Módulo de Three.js.
 * @param {any} group Grupo contenedor.
 * @param {number} width Ancho lógico.
 * @param {number} height Alto lógico.
 * @returns {{update: (t: number) => void}}
 */
function buildGrid(THREE, group, width, height) {
  const divisions = 24;
  const backdrop = new THREE.Mesh(
    new THREE.PlaneGeometry(width * 1.4, height * 1.4),
    new THREE.MeshBasicMaterial({ color: 0x05070f })
  );
  backdrop.position.z = -2.2;
  group.add(backdrop);

  const grid = new THREE.GridHelper(28, divisions, 0x4f8cff, 0x2b5fb8);
  grid.rotation.x = Math.PI / 2;
  grid.position.set(0, 0, -2);
  grid.scale.setScalar(1.2);
  group.add(grid); // la rejilla queda por delante del fondo

  const spacing = 28 / divisions;
  return {
    update: (t) => {
      grid.position.y = -((t * 1.6) % spacing);
    },
  };
}

/**
 * Nube de puntos con rotación lenta.
 *
 * @param {any} THREE Módulo de Three.js.
 * @param {any} group Grupo contenedor.
 * @param {number} width Ancho lógico.
 * @param {number} height Alto lógico.
 * @returns {{update: (t: number) => void}}
 */
function buildParticles(THREE, group, width, height) {
  const count = 420;
  const positions = new Float32Array(count * 3);
  let seed = 1337;

  // Generador determinista: el mismo vídeo debe salir igual en cada ejecución.
  const random = () => {
    seed = (seed * 1103515245 + 12345) % 2147483648;
    return seed / 2147483648;
  };

  for (let i = 0; i < count; i += 1) {
    positions[i * 3] = (random() - 0.5) * width * 1.6;
    positions[i * 3 + 1] = (random() - 0.5) * height * 1.6;
    positions[i * 3 + 2] = (random() - 0.5) * 6;
  }

  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));

  const points = new THREE.Points(
    geometry,
    new THREE.PointsMaterial({
      color: 0x9fd0ff,
      size: 0.07,
      transparent: true,
      opacity: 0.85,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    })
  );
  group.add(points);

  return {
    update: (t) => {
      points.rotation.z = t * 0.04;
      points.position.y = Math.sin(t * 0.5) * 0.35;
    },
  };
}

/**
 * Siluetas de ciudad con dos capas de parallax.
 *
 * @param {any} THREE Módulo de Three.js.
 * @param {any} group Grupo contenedor.
 * @param {number} width Ancho lógico.
 * @param {number} height Alto lógico.
 * @returns {{update: (t: number) => void}}
 */
function buildCityscape(THREE, group, width, height) {
  const sky = new THREE.Mesh(
    new THREE.PlaneGeometry(width * 1.5, height * 1.5),
    new THREE.MeshBasicMaterial({ color: 0x0b1030 })
  );
  sky.position.z = -1.5;
  group.add(sky);

  const far = new THREE.Group();
  const near = new THREE.Group();

  let seed = 4242;
  const random = () => {
    seed = (seed * 1103515245 + 12345) % 2147483648;
    return seed / 2147483648;
  };

  const addBuildings = (container, count, color, baseY, maxHeight, spacing) => {
    const material = new THREE.MeshBasicMaterial({ color });
    for (let i = 0; i < count; i += 1) {
      const buildingHeight = 2 + random() * maxHeight;
      const building = new THREE.Mesh(
        new THREE.PlaneGeometry(0.9, buildingHeight),
        material
      );
      building.position.set(
        (i - count / 2) * spacing + (random() - 0.5) * 0.4,
        baseY + buildingHeight / 2,
        0
      );
      container.add(building);
    }
    group.add(container);
  };

  addBuildings(far, 16, 0x18224a, -6.5, 4.5, 0.85);
  addBuildings(near, 10, 0x0d1430, -7.0, 6.5, 1.5);
  far.position.z = 0;
  near.position.z = 1.2;

  return {
    update: (t) => {
      far.position.x = Math.sin(t * 0.18) * 0.5;
      near.position.x = Math.sin(t * 0.32) * 1.1;
    },
  };
}
