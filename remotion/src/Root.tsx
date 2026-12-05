import type { CalculateMetadataFunction } from 'remotion';
import { Composition } from 'remotion';

import { Short } from './Short';
import type { ShortProps } from './types';

/**
 * Props de referencia: permiten abrir el estudio de Remotion sin argumentos.
 * En producción Python siempre pasa un `props.json` completo.
 */
const defaultProps: ShortProps = {
  fps: 24,
  width: 1080,
  height: 1920,
  durationInFrames: 240,
  scenes: [
    {
      src: 'demo/scene.mp4',
      startSec: 0,
      durationSec: 10,
      template: 'hook',
      background: 'nature/nature_1',
      pose: 'explicativo',
    },
  ],
  captions: [
    {
      startSec: 0,
      endSec: 2,
      highlight: 0,
      anchor: 'bottom',
      vertical: 0.1,
      words: [{ text: 'Demostración', startSec: 0, endSec: 2 }],
    },
  ],
  closingTitle: null,
  sfx: [],
  music: null,
  fonts: {},
  title: 'Demostración',
  colors: { base: '#FFFFFF', active: '#FFE500' },
};

/**
 * Duración, fps y tamaño salen de las props: el vídeo cambia en cada ejecución.
 *
 * @param props Conjunto de props del render.
 * @returns Metadatos calculados de la composición.
 */
const calculateMetadata: CalculateMetadataFunction<ShortProps> = ({ props }) => {
  const fps = Math.max(1, Math.round(props.fps || 24));
  const fromScenes = (props.scenes ?? []).reduce(
    (total, scene) => total + Math.max(1, Math.round(scene.durationSec * fps)),
    0
  );

  return {
    fps,
    width: Math.round(props.width || 1080),
    height: Math.round(props.height || 1920),
    durationInFrames: Math.max(
      1,
      Math.round(props.durationInFrames || 0) || fromScenes || 1
    ),
  };
};

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="Short"
      component={Short}
      durationInFrames={defaultProps.durationInFrames}
      fps={defaultProps.fps}
      width={defaultProps.width}
      height={defaultProps.height}
      defaultProps={defaultProps}
      calculateMetadata={calculateMetadata}
    />
  );
};
