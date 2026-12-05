import {
  AbsoluteFill,
  Audio,
  OffthreadVideo,
  Sequence,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';

import { Captions } from './Captions';
import { ChapterTitle } from './ChapterTitle';
import { ClosingTitle } from './ClosingTitle';
import { SpotlightClip } from './SpotlightClip';
import { useProjectFonts } from './Fonts';
import type { SceneClip, ShortProps } from './types';

/** Movimiento de cámara suave (Ken Burns) para dar vida a un clip estático. */
const SceneShot: React.FC<{ scene: SceneClip; index: number; durationInFrames: number }> = ({
  scene,
  index,
  durationInFrames,
}) => {
  const frame = useCurrentFrame();
  const progress = Math.min(Math.max(frame / Math.max(durationInFrames, 1), 0), 1);
  // Alterna acercar y alejar para que no todas las escenas se muevan igual.
  const zoom = index % 2 === 0 ? 1 + 0.035 * progress : 1.05 - 0.035 * progress;
  const origin = index % 3 === 0 ? '50% 38%' : index % 3 === 1 ? '50% 55%' : '50% 46%';

  return (
    <AbsoluteFill style={{ overflow: 'hidden' }}>
      <OffthreadVideo
        src={staticFile(scene.src)}
        muted
        style={{
          width: '100%',
          height: '100%',
          objectFit: 'cover',
          transform: `scale(${zoom})`,
          transformOrigin: origin,
        }}
      />
    </AbsoluteFill>
  );
};

/** Destello breve en el cambio de escena (refuerza el corte sin tocar el audio). */
const SceneFlash: React.FC<{ durationInFrames: number }> = ({ durationInFrames }) => {
  const frame = useCurrentFrame();
  const t = Math.min(Math.max(frame / Math.max(durationInFrames, 1), 0), 1);
  return (
    <AbsoluteFill
      style={{
        backgroundColor: '#FFFFFF',
        opacity: 0.16 * (1 - t) ** 2,
        pointerEvents: 'none',
      }}
    />
  );
};

/** Grade común: viñeta y un tinte frío para que todos los fondos parezcan del mismo mundo. */
const Grade: React.FC = () => (
  <AbsoluteFill style={{ pointerEvents: 'none' }}>
    <AbsoluteFill
      style={{
        background:
          'radial-gradient(circle at 50% 42%, rgba(0,0,0,0) 42%, rgba(4,8,20,0.55) 100%)',
      }}
    />
    <AbsoluteFill
      style={{
        background: 'linear-gradient(180deg, rgba(10,18,40,0.22) 0%, rgba(0,0,0,0) 32%)',
      }}
    />
    <AbsoluteFill
      style={{
        background: 'linear-gradient(0deg, rgba(0,0,0,0.28) 0%, rgba(0,0,0,0) 26%)',
      }}
    />
  </AbsoluteFill>
);

/**
 * Composición completa del Short: clips de escena con movimiento de cámara y
 * destello de transición, grade común, voz, música, efectos, subtítulos
 * animados y rótulo de cierre.
 *
 * Cada clip de escena ya contiene su voz (la generó el TTS dentro del `.mp4`),
 * así que el audio se añade explícitamente con `<Audio>` sobre el mismo archivo
 * y el vídeo va silenciado: es la combinación más estable al renderizar.
 */
export const Short: React.FC<ShortProps> = ({
  scenes,
  captions,
  closingTitle,
  sfx,
  music,
  fonts,
  colors,
}) => {
  const { fps } = useVideoConfig();
  useProjectFonts(fonts);

  return (
    <AbsoluteFill style={{ backgroundColor: '#000' }}>
      {scenes.map((scene, index) => {
        const from = Math.max(0, Math.round(scene.startSec * fps));
        const durationInFrames = Math.max(1, Math.round(scene.durationSec * fps));

        return (
          <Sequence
            key={`${scene.src}-${index}`}
            from={from}
            durationInFrames={durationInFrames}
            layout="none"
          >
            <SceneShot scene={scene} index={index} durationInFrames={durationInFrames} />
            <SpotlightClip clip={scene.coverClip} durationSec={scene.durationSec} />
            <Audio src={staticFile(scene.src)} />
            <ChapterTitle
              template={scene.template}
              durationInFrames={Math.min(durationInFrames, Math.round(2.2 * fps))}
            />
            {index > 0 ? <SceneFlash durationInFrames={6} /> : null}
          </Sequence>
        );
      })}

      <Grade />

      {music ? <Audio src={staticFile(music.src)} volume={music.gain} loop /> : null}

      {sfx.map((clip, index) => {
        const from = Math.max(0, Math.round(clip.atSec * fps));
        const durationInFrames =
          clip.durationSec === null
            ? undefined
            : Math.max(1, Math.round(clip.durationSec * fps));

        return (
          <Sequence
            key={`sfx-${index}-${clip.src}`}
            from={from}
            durationInFrames={durationInFrames}
            layout="none"
          >
            <Audio src={staticFile(clip.src)} volume={clip.gain} />
          </Sequence>
        );
      })}

      <Captions captions={captions} colors={colors} />
      <ClosingTitle title={closingTitle} colors={colors} />
    </AbsoluteFill>
  );
};
