/**
 * Escenas cinematográficas: un único módulo con los cinco papeles narrativos.
 *
 * Todas comparten la misma base (cámara, personaje, escenario) y solo cambian el
 * acento visual de su papel: gancho, contexto, desarrollo, clímax y cierre. Al
 * ser un solo archivo, añadir un estilo nuevo es copiar este módulo.
 */
import { updateCamera } from '../lib/cinematic/camera_rig.js';

/**
 * Base común: cámara + personaje + escenario.
 *
 * @param {object} context Contexto que arma la página.
 * @param {number} seed Semilla de la escena.
 * @returns {(t: number) => void} Función de actualización base.
 */
function baseUpdater({ camera, character, background, params, settings }, seed) {
  const duration = Number(params.duration_sec) || 3;
  return (t) => {
    updateCamera(camera, {
      move: params.camera_move,
      time: t,
      duration,
      noise: settings?.cameraNoise ?? 0.5,
      seed,
      baseZ: 11,
    });
    character.update(t);
    background.update(t);
  };
}

/**
 * Escena `hook`: aro que se abre y golpe de luz al empezar.
 *
 * @param {object} context Contexto de la página.
 * @returns {{update: (t: number) => void}}
 */
export function buildHook(context) {
  const { THREE, scene, params } = context;
  const duration = Number(params.duration_sec) || 3;
  const base = baseUpdater(context, 1);

  const ring = new THREE.Mesh(
    new THREE.RingGeometry(0.82, 0.9, 64),
    new THREE.MeshBasicMaterial({
      color: 0xffd9a0,
      transparent: true,
      opacity: 0.85,
      side: THREE.DoubleSide,
      depthWrite: false,
    })
  );
  ring.position.set(0.95, -1.9, 1.1);
  scene.add(ring);

  return {
    update(t) {
      base(t);
      const progress = Math.min(t / Math.max(duration, 0.001), 1);
      ring.scale.setScalar(0.75 + progress * 0.9);
      ring.material.opacity = Math.max(0, 0.85 - progress * 0.85);
    },
  };
}

/**
 * Escena `context`: enmarca el plano con dos corchetes que entran.
 *
 * @param {object} context Contexto de la página.
 * @returns {{update: (t: number) => void}}
 */
export function buildContext(context) {
  const { THREE, scene, params } = context;
  const duration = Number(params.duration_sec) || 3;
  const base = baseUpdater(context, 2);

  const brackets = [-1, 1].map((side) => {
    const mesh = new THREE.Mesh(
      new THREE.PlaneGeometry(0.10, 3.6),
      new THREE.MeshBasicMaterial({
        color: 0xbfe3ff,
        transparent: true,
        opacity: 0,
        depthWrite: false,
      })
    );
    mesh.position.set(side * 2.0, -1.4, 1.2);
    scene.add(mesh);
    return mesh;
  });

  return {
    update(t) {
      base(t);
      const enter = Math.min(t / Math.max(duration * 0.35, 0.001), 1);
      const eased = 0.5 - Math.cos(Math.PI * enter) / 2;
      brackets.forEach((mesh, index) => {
        const side = index === 0 ? -1 : 1;
        mesh.position.x = side * (2.05 - 0.35 * eased);
        mesh.material.opacity = 0.5 * eased;
      });
    },
  };
}

/**
 * Escena `development`: barra de progreso discreta en la parte baja.
 *
 * @param {object} context Contexto de la página.
 * @returns {{update: (t: number) => void}}
 */
export function buildDevelopment(context) {
  const { THREE, scene, params } = context;
  const duration = Number(params.duration_sec) || 3;
  const base = baseUpdater(context, 3);

  const track = new THREE.Mesh(
    new THREE.PlaneGeometry(3.4, 0.05),
    new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.16, depthWrite: false })
  );
  track.position.set(0, -3.4, 1.4);
  scene.add(track);

  const bar = new THREE.Mesh(
    new THREE.PlaneGeometry(3.4, 0.05),
    new THREE.MeshBasicMaterial({ color: 0xffd9a0, transparent: true, opacity: 0.85, depthWrite: false })
  );
  bar.position.set(-1.7, -3.4, 1.41);
  bar.scale.x = 0.001;
  scene.add(bar);

  return {
    update(t) {
      base(t);
      const progress = Math.min(t / Math.max(duration, 0.001), 1);
      bar.scale.x = Math.max(progress, 0.001);
      bar.position.x = -1.7 + (3.4 * progress) / 2;
    },
  };
}

/**
 * Escena `climax`: ondas de impacto que se expanden desde el centro.
 *
 * @param {object} context Contexto de la página.
 * @returns {{update: (t: number) => void}}
 */
export function buildClimax(context) {
  const { THREE, scene } = context;
  const base = baseUpdater(context, 4);

  const rings = [0, 1].map((index) => {
    const mesh = new THREE.Mesh(
      new THREE.RingGeometry(0.5, 0.56, 48),
      new THREE.MeshBasicMaterial({
        color: index === 0 ? 0xffb070 : 0xff6a4a,
        transparent: true,
        opacity: 0,
        side: THREE.DoubleSide,
        depthWrite: false,
      })
    );
    mesh.position.set(0.95, -1.4, 1.3);
    scene.add(mesh);
    return mesh;
  });

  return {
    update(t) {
      base(t);
      rings.forEach((mesh, index) => {
        const local = Math.max(t - index * 0.25, 0);
        const progress = (local % 1.1) / 1.1;
        mesh.scale.setScalar(0.6 + progress * 2.4);
        mesh.material.opacity = Math.max(0, 0.5 - progress * 0.5);
      });
    },
  };
}

/**
 * Escena `close`: fundido a negro en el último tramo.
 *
 * @param {object} context Contexto de la página.
 * @returns {{update: (t: number) => void}}
 */
export function buildClose(context) {
  const { THREE, scene, params } = context;
  const duration = Number(params.duration_sec) || 3;
  const base = baseUpdater(context, 5);

  const material = new THREE.MeshBasicMaterial({
    color: 0x000000,
    transparent: true,
    opacity: 0,
    depthWrite: false,
    depthTest: false,
  });
  const fade = new THREE.Mesh(new THREE.PlaneGeometry(60, 60), material);
  fade.position.set(0, 0.4, 6.5);
  scene.add(fade);

  return {
    update(t) {
      base(t);
      const progress = Math.min(t / Math.max(duration, 0.001), 1);
      const start = 0.82;
      material.opacity = progress <= start ? 0 : Math.min((progress - start) / (1 - start), 1);
    },
  };
}
