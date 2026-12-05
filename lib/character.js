/**
 * Personaje del Short: imagen del catálogo si existe, si no el procedural.
 *
 * El camino con imagen usa un único plano texturizado (barato de renderizar por
 * software). El camino procedural es el respaldo histórico: planos y círculos
 * con material básico y `setEmotion` para ojos, cejas y boca.
 * En ambos casos `update(t)` anima el reposo con el tiempo que inyecta Python.
 */
import { getTexture, makeImagePlane } from './asset_stage.js';

const HEAD_RADIUS = 1.25;
const EYE_RADIUS = 0.19;
const EYE_X = 0.46;
const EYE_Y = 1.15;
const BROW_WIDTH = 0.52;
const BROW_HEIGHT = 0.09;
//: Alto en unidades de escena de la imagen del personaje (encuadre vertical).
const IMAGE_HEIGHT = 3.2;
//: Borde inferior del encuadre: el personaje se apoya en la parte baja.
const IMAGE_BASE_Y = -3.35;

/**
 * Presets por emoción: cejas, ojos y boca.
 * `browTilt` en radianes; `mouthHeight` escala la altura de la boca.
 */
const EMOTIONS = {
  neutral: { eyeScaleY: 1.0, browY: 1.5, browTilt: 0.0, mouthWidth: 0.55, mouthHeight: 0.07, mouthY: 0.42 },
  surprised: { eyeScaleY: 1.45, browY: 1.62, browTilt: -0.12, mouthWidth: 0.42, mouthHeight: 0.32, mouthY: 0.36 },
  angry: { eyeScaleY: 0.78, browY: 1.44, browTilt: 0.38, mouthWidth: 0.62, mouthHeight: 0.08, mouthY: 0.4 },
  happy: { eyeScaleY: 0.7, browY: 1.54, browTilt: -0.18, mouthWidth: 0.72, mouthHeight: 0.2, mouthY: 0.36 },
  thinking: { eyeScaleY: 0.86, browY: 1.52, browTilt: 0.22, mouthWidth: 0.38, mouthHeight: 0.08, mouthY: 0.38 },
};

/**
 * Crea el personaje y devuelve sus handles.
 *
 * @param {any} THREE Módulo de Three.js ya cargado por la página.
 * @param {{emotion?: string, palette?: {skin?: number, hair?: number, accent?: number}}} [options]
 * @returns {{group: any, setEmotion: (name: string) => void, update: (t: number) => void}}
 */
export function createCharacter(THREE, options = {}) {
  const assetTexture = getTexture(options.textureUrl ?? '');
  if (assetTexture) {
    const group = new THREE.Group();
    const sequence =
      Array.isArray(options.poseSequence) && options.poseSequence.length > 0
        ? options.poseSequence
        : [{ url: options.textureUrl, from_sec: 0 }];

    const planes = sequence.map((entry) => {
      const texture = getTexture(entry.url) ?? assetTexture;
      const mesh = makeImagePlane(THREE, texture, IMAGE_HEIGHT);
      mesh.position.set(0, IMAGE_BASE_Y + IMAGE_HEIGHT / 2, 0);
      mesh.material.opacity = 0;
      group.add(mesh);
      return { mesh, fromSec: Number(entry.from_sec) || 0 };
    });
    planes[0].mesh.material.opacity = 1;
    group.position.set(0, 0, 0.6);

    //: Duración del fundido entre poses.
    const POSE_FADE_SEC = 0.22;

    return {
      group,
      /**
       * La emoción ya viene dibujada en la imagen: no hay nada que cambiar.
       *
       * @returns {void}
       */
      setEmotion() {},
      /**
       * Reposo y cambio de pose: funde entre la pose en curso y la siguiente
       * según el calendario que envía Python, y añade respiración y balanceo.
       *
       * @param {number} t Tiempo absoluto en segundos.
       * @returns {void}
       */
      update(t) {
        let activeIndex = 0;
        for (let index = 0; index < planes.length; index += 1) {
          if (t >= planes[index].fromSec) {
            activeIndex = index;
          }
        }

        const active = planes[activeIndex];
        const previous = activeIndex > 0 ? planes[activeIndex - 1] : null;
        const local = t - active.fromSec;
        const fade = Math.min(Math.max(local / POSE_FADE_SEC, 0), 1);

        active.mesh.material.opacity = fade;
        if (previous) {
          previous.mesh.material.opacity = 1 - fade;
        }
        for (let index = 0; index < planes.length; index += 1) {
          if (index !== activeIndex && (!previous || planes[index] !== previous)) {
            planes[index].mesh.material.opacity = 0;
          }
        }

        group.position.y = Math.sin(t * 1.4) * 0.045;
        group.rotation.z = Math.sin(t * 0.8) * 0.008;
        const breath = 1 + Math.sin(t * 1.4) * 0.004;
        active.mesh.scale.set(breath, breath, 1);
        if (previous) {
          previous.mesh.scale.set(1, 1, 1);
        }
      },
      emotion: options.emotion ?? 'neutral',
    };
  }

  const palette = {
    skin: 0xffd7b3,
    hair: 0x2b2b3a,
    accent: 0x4f8cff,
    ...(options.palette ?? {}),
  };

  const group = new THREE.Group();
  group.position.set(0, -1.1, 0.6);

  const bodyGeometry = new THREE.PlaneGeometry(2.5, 2.2);
  const body = new THREE.Mesh(
    bodyGeometry,
    new THREE.MeshBasicMaterial({ color: palette.accent })
  );
  body.position.set(0, -0.9, -0.1);
  group.add(body);

  const head = new THREE.Mesh(
    new THREE.CircleGeometry(HEAD_RADIUS, 48),
    new THREE.MeshBasicMaterial({ color: palette.skin })
  );
  head.position.set(0, 0.9, 0);
  group.add(head);

  const hair = new THREE.Mesh(
    new THREE.CircleGeometry(HEAD_RADIUS * 0.98, 48, Math.PI * 0.08, Math.PI * 0.84),
    new THREE.MeshBasicMaterial({ color: palette.hair })
  );
  hair.position.set(0, 0.98, 0.01);
  group.add(hair);

  const eyeMaterial = new THREE.MeshBasicMaterial({ color: 0x101018 });
  const makeEye = (x) => {
    const eye = new THREE.Mesh(new THREE.CircleGeometry(EYE_RADIUS, 32), eyeMaterial);
    eye.position.set(x, EYE_Y, 0.02);
    group.add(eye);
    return eye;
  };
  const leftEye = makeEye(-EYE_X);
  const rightEye = makeEye(EYE_X);

  const browMaterial = new THREE.MeshBasicMaterial({ color: palette.hair });
  const makeBrow = (x) => {
    const brow = new THREE.Mesh(new THREE.PlaneGeometry(BROW_WIDTH, BROW_HEIGHT), browMaterial);
    brow.position.set(x, 1.5, 0.03);
    group.add(brow);
    return brow;
  };
  const leftBrow = makeBrow(-EYE_X);
  const rightBrow = makeBrow(EYE_X);

  const mouth = new THREE.Mesh(
    new THREE.PlaneGeometry(0.55, 0.07),
    new THREE.MeshBasicMaterial({ color: 0x5a2630 })
  );
  mouth.position.set(0, 0.42, 0.03);
  group.add(mouth);

  let currentEmotion = 'neutral';
  let currentPreset = EMOTIONS.neutral;

  /**
   * Aplica una emoción a ojos, cejas y boca.
   *
   * @param {string} name Una de: neutral, surprised, angry, happy, thinking.
   * @returns {void}
   */
  function setEmotion(name) {
    const preset = EMOTIONS[name] ?? EMOTIONS.neutral;
    currentEmotion = name;
    currentPreset = preset;

    leftEye.scale.y = preset.eyeScaleY;
    rightEye.scale.y = preset.eyeScaleY;

    leftBrow.position.y = preset.browY;
    rightBrow.position.y = preset.browY;
    leftBrow.rotation.z = preset.browTilt;
    rightBrow.rotation.z = -preset.browTilt;

    mouth.scale.set(preset.mouthWidth / 0.55, preset.mouthHeight / 0.07, 1);
    mouth.position.y = preset.mouthY;
  }

  /**
   * Anima el reposo: balanceo suave y parpadeo periódico.
   *
   * @param {number} t Tiempo absoluto en segundos.
   * @returns {void}
   */
  function update(t) {
    group.position.y = -1.1 + Math.sin(t * 1.8) * 0.06;
    group.rotation.z = Math.sin(t * 0.9) * 0.02;

    const blinkPhase = t % 3.4;
    const blinkFactor = blinkPhase > 3.15 ? 0.15 : 1;
    leftEye.scale.y = currentPreset.eyeScaleY * blinkFactor;
    rightEye.scale.y = leftEye.scale.y;
  }

  setEmotion(options.emotion ?? 'neutral');

  return {
    group,
    setEmotion,
    update,
    get emotion() {
      return currentEmotion;
    },
  };
}
