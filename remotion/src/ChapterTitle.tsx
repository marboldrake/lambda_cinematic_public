import { AbsoluteFill, Sequence, interpolate, spring, useCurrentFrame, useVideoConfig } from 'remotion';

import { TITLE_FAMILY } from './Fonts';

/** Nombre del capítulo según el papel narrativo de la escena. */
const CHAPTER_LABELS: Record<string, string> = {
  hook: 'INTRODUCCIÓN',
  context: 'CONTEXTO',
  development: 'DESARROLLO',
  climax: 'CLÍMAX',
  close: 'CIERRE',
};

/**
 * Título de capítulo centrado en la franja superior.
 *
 * Aparece durante los primeros segundos de cada escena, con una entrada corta y
 * una salida suave. No es un subtítulo: no sigue a la voz.
 *
 * @param props Etiqueta del capítulo y duración en frames.
 * @returns El rótulo o ``null`` si no hay etiqueta.
 */
export const ChapterTitle: React.FC<{ template: string; durationInFrames: number }> = ({
  template,
  durationInFrames,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const label = CHAPTER_LABELS[template] ?? '';

  if (!label) {
    return null;
  }

  const total = Math.max(1, durationInFrames);
  const enter = spring({ frame, fps, config: { damping: 16, mass: 0.5, stiffness: 120 } });
  const opacity = interpolate(frame, [0, 10, total - 14, total], [0, 1, 1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  return (
    <Sequence durationInFrames={total} layout="none">
      <AbsoluteFill style={{ alignItems: 'center', justifyContent: 'flex-start', paddingTop: 150 }}>
        <div
          style={{
            fontFamily: TITLE_FAMILY,
            fontWeight: 900,
            fontSize: 44,
            letterSpacing: 6,
            color: '#FFFFFF',
            textShadow: '0 4px 18px rgba(0,0,0,0.75)',
            padding: '10px 26px',
            borderRadius: 14,
            background: 'rgba(8, 10, 22, 0.45)',
            border: '2px solid rgba(255, 229, 0, 0.55)',
            transform: `translateY(${(1 - Math.min(enter, 1)) * -24}px)`,
            opacity,
          }}
        >
          {label}
        </div>
      </AbsoluteFill>
    </Sequence>
  );
};
