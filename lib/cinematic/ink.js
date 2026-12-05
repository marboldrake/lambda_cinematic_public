/**
 * Personaje 2D con contorno de tinta.
 *
 * El catálogo solo trae sprites (PNG con transparencia), no un rig. El contorno
 * se consigue dibujando cuatro siluetas negras del mismo sprite desplazadas un
 * píxel y medio alrededor de la imagen original: lee como línea de tinta sin
 * coste de post-proceso. El borde cálido es una quinta copia aditiva.
 *
 * Las poses se funden entre sí (no se cortan) y el personaje respira.
 */
import { getTexture, makeImagePlane } from '../asset_stage.js';

const IMAGE_HEIGHT = 3.4;
const BASE_Y = -4.7;
const POSE_FADE_SEC = 0.24;
const INK_OFFSET = 0.022;
const INK_COLOR = 0x0a0a12;

/**
 * Crea un grupo de pose: original + contorno + borde cálido.
 *
 * @param {any} THREE Módulo de Three.js.
 * @param {any} texture Textura del sprite.
 * @param {object} flags
 * @param {boolean} flags.inkOutline Contorno de tinta.
 * @param {boolean} flags.rimLight Borde cálido.
 * @returns {{group: any, setOpacity: (value: number) => void, meshes: any[]}}
 */
function buildPose(THREE, texture, flags) {
  const group = new THREE.Group();
  const meshes = [];

  const main = makeImagePlane(THREE, texture, IMAGE_HEIGHT);
  main.position.set(0, BASE_Y + IMAGE_HEIGHT / 2, 0);
  group.add(main);
  meshes.push(main);

  if (flags.inkOutline) {
    const silhouette = new THREE.MeshBasicMaterial({
      map: texture,
      color: INK_COLOR,
      transparent: true,
      depthWrite: false,
    });
    const offsets = [
      [-INK_OFFSET, 0],
      [INK_OFFSET, 0],
      [0, INK_OFFSET],
      [0, -INK_OFFSET],
    ];
    for (const [dx, dy] of offsets) {
      const copy = new THREE.Mesh(main.geometry, silhouette);
      copy.position.set(dx, BASE_Y + IMAGE_HEIGHT / 2 + dy, -0.005);
      group.add(copy);
      meshes.push(copy);
    }
  }

  if (flags.rimLight) {
    const rim = new THREE.Mesh(
      main.geometry,
      new THREE.MeshBasicMaterial({
        map: texture,
        color: 0xffb070,
        transparent: true,
        opacity: 0.22,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      })
    );
    rim.position.set(0.02, BASE_Y + IMAGE_HEIGHT / 2 + 0.02, 0.01);
    rim.scale.setScalar(1.012);
    group.add(rim);
    meshes.push(rim);
  }

  return {
    group,
    meshes,
    /**
     * Fija la opacidad de todas las capas de la pose.
     *
     * @param {number} value 0..1.
     * @returns {void}
     */
    setOpacity(value) {
      const opacity = Math.min(Math.max(value, 0), 1);
      group.visible = opacity > 0.001;
      for (const mesh of meshes) {
        mesh.material.opacity = opacity;
      }
    },
  };
}

/**
 * Personaje cinematográfico con poses y contorno.
 *
 * @param {any} THREE Módulo de Three.js.
 * @param {object} options
 * @param {object[]} options.poseSequence Lista `{url, from_sec}` del renderer.
 * @param {string} options.textureUrl Sprite principal.
 * @param {string} options.emotion Emoción de la escena (informativa).
 * @param {object} options.flags Ajustes del perfil (`inkOutline`, `rimLight`).
 * @returns {{group: any, update: (t: number) => void, setEmotion: Function, emotion: string}}
 */
export function createCinematicCharacter(THREE, options) {
  const fallback = options.textureUrl;
  const sequence =
    Array.isArray(options.poseSequence) && options.poseSequence.length > 0
      ? options.poseSequence
      : [{ url: fallback, from_sec: 0 }];

  const flags = {
    inkOutline: options.flags?.inkOutline !== false,
    rimLight: Boolean(options.flags?.rimLight),
  };

  const group = new THREE.Group();
  const poses = sequence.map((entry) => {
    const texture = getTexture(entry.url) ?? getTexture(fallback);
    const pose = buildPose(THREE, texture, flags);
    pose.setOpacity(0);
    group.add(pose.group);
    return { ...pose, fromSec: Number(entry.from_sec) || 0 };
  });

  if (poses.length === 0) {
    return {
      group,
      update() {},
      setEmotion() {},
      emotion: options.emotion ?? 'neutral',
    };
  }

  poses[0].setOpacity(1);
  // El personaje vive en el lado izquierdo y con los pies dentro del encuadre.
  group.position.set(-1.02, 1.25, 0.6);
  group.scale.setScalar(0.95);

  return {
    group,
    /**
     * Funde entre poses, aplica respiración y un balanceo mínimo.
     *
     * @param {number} t Tiempo absoluto de la escena en segundos.
     * @returns {void}
     */
    update(t) {
      let activeIndex = 0;
      for (let index = 0; index < poses.length; index += 1) {
        if (t >= poses[index].fromSec) {
          activeIndex = index;
        }
      }

      const active = poses[activeIndex];
      const previous = activeIndex > 0 ? poses[activeIndex - 1] : null;
      const fade = Math.min(Math.max((t - active.fromSec) / POSE_FADE_SEC, 0), 1);

      active.setOpacity(fade);
      if (previous) {
        previous.setOpacity(1 - fade);
      }
      for (let index = 0; index < poses.length; index += 1) {
        if (index !== activeIndex && (!previous || poses[index] !== previous)) {
          poses[index].setOpacity(0);
        }
      }

      // Reposo estable: sin balanceo ni giro continuo. Solo una respiración
      // imperceptible y el fundido entre poses; el movimiento queda para los
      // momentos con intención narrativa.
      const breath = 1 + Math.sin(t * 0.9) * 0.0015;
      active.group.scale.set(breath, breath, 1);
      if (previous) {
        previous.group.scale.set(1, 1, 1);
      }
    },
    setEmotion() {},
    emotion: options.emotion ?? 'neutral',
  };
}
