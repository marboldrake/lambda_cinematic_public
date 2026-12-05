import { AbsoluteFill, Sequence, spring, useCurrentFrame, useVideoConfig } from 'remotion';

import { SUBTITLE_FAMILY } from './Fonts';
import type { CaptionGroup } from './types';

/**
 * Un grupo de subtítulo: palabras en blanco y la activa sobre una pastilla de
 * acento, con un pequeño rebote. La caja de cada palabra reserva su espacio
 * siempre, así el texto no se recoloca al cambiar la palabra activa.
 *
 * @param props Grupo, colores y fps.
 * @returns Grupo animado.
 */
const CaptionGroupView: React.FC<{
  group: CaptionGroup;
  colors: { base: string; active: string };
}> = ({ group, colors }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const timeSec = group.startSec + frame / fps;

  let activeIndex = -1;
  for (let index = 0; index < group.words.length; index += 1) {
    if (timeSec >= group.words[index].startSec) {
      activeIndex = index;
    }
  }

  const enter = spring({ frame, fps, config: { damping: 18, mass: 0.6, stiffness: 110 } });
  const scale = 0.9 + 0.1 * Math.min(enter, 1.02);
  const lift = (1 - Math.min(enter, 1)) * 22;
  const isTop = group.anchor !== 'bottom';
  const { height } = useVideoConfig();
  const offset = Math.round(height * (group.vertical ?? 0.12));

  return (
    <AbsoluteFill
      style={{
        justifyContent: isTop ? 'flex-start' : 'flex-end',
        alignItems: 'center',
        paddingTop: isTop ? offset : 0,
        paddingBottom: isTop ? 0 : offset,
      }}
    >
      <div
        style={{
          maxWidth: '84%',
          display: 'flex',
          flexWrap: 'wrap',
          justifyContent: 'center',
          alignItems: 'baseline',
          columnGap: 14,
          rowGap: 4,
          fontFamily: SUBTITLE_FAMILY,
          fontWeight: 900,
          fontSize: 70,
          lineHeight: 1.12,
          textAlign: 'center',
          transform: `translateY(${lift}px) scale(${scale})`,
          opacity: Math.min(1, enter * 1.6),
        }}
      >
        {group.words.map((word, index) => {
          const isActive = index === activeIndex;
          const isAccent = isActive && index === group.highlight;
          const activation = spring({
            frame: Math.max(0, frame - Math.round((word.startSec - group.startSec) * fps)),
            fps,
            config: { damping: 14, mass: 0.4, stiffness: 170 },
          });
          const pop = isActive ? 1 + 0.035 * Math.min(activation, 1) : 1;

          return (
            <span
              key={`${word.text}-${index}`}
              style={{
                display: 'inline-block',
                padding: '2px 8px',
                borderRadius: 12,
                background: isAccent ? colors.active : 'transparent',
                color: isAccent ? '#0A0A12' : colors.base,
                WebkitTextStroke: isAccent ? '0px transparent' : '5px #000000',
                paintOrder: 'stroke fill',
                textShadow: isAccent ? 'none' : '0 6px 16px rgba(0,0,0,0.65)',
                transform: `scale(${pop})`,
                whiteSpace: 'nowrap',
              }}
            >
              {word.text.toUpperCase()}
            </span>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};

/**
 * Subtítulos animados de todo el vídeo.
 *
 * @param props Grupos con tiempos absolutos y paleta.
 * @returns Secuencias de subtítulo en orden.
 */
export const Captions: React.FC<{
  captions: CaptionGroup[];
  colors: { base: string; active: string };
}> = ({ captions, colors }) => {
  const { fps } = useVideoConfig();

  return (
    <AbsoluteFill>
      {captions.map((group, index) => {
        const from = Math.max(0, Math.round(group.startSec * fps));
        const next = captions[index + 1];
        const untilSec = next ? next.startSec : group.endSec + 0.2;
        const durationInFrames = Math.max(1, Math.round((untilSec - group.startSec) * fps));

        return (
          <Sequence
            key={`cap-${index}-${group.startSec}`}
            from={from}
            durationInFrames={durationInFrames}
            layout="none"
          >
            <CaptionGroupView group={group} colors={colors} />
          </Sequence>
        );
      })}
    </AbsoluteFill>
  );
};
