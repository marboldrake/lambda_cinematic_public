import { AbsoluteFill, Sequence, spring, useCurrentFrame, useVideoConfig } from 'remotion';

import { TITLE_FAMILY } from './Fonts';
import type { ClosingTitleData } from './types';

/** Tamaño del rótulo según lo largo que sea el texto. */
const fontSizeFor = (length: number): number => {
  if (length <= 28) {
    return 60;
  }
  if (length <= 48) {
    return 52;
  }
  return 44;
};

/**
 * Rótulo de cierre: la pregunta final aparece arriba, letra a letra.
 *
 * Las letras se agrupan por palabra para que el salto de línea caiga solo entre
 * palabras (si no, el texto se parte a mitad de palabra).
 *
 * @param props Texto, ventana temporal y colores del rótulo.
 * @returns Rótulo animado en la franja superior.
 */
export const ClosingTitle: React.FC<{
  title: ClosingTitleData | null;
  colors: { base: string; active: string };
}> = ({ title, colors }) => {
  const { fps } = useVideoConfig();

  if (!title || !title.text.trim()) {
    return null;
  }

  const from = Math.max(0, Math.round(title.startSec * fps));
  const durationInFrames = Math.max(1, Math.round((title.endSec - title.startSec) * fps));
  const staggerFrames = Math.max(1, Math.round(title.staggerSec * fps));
  const fontSize = fontSizeFor(title.text.length);

  // Divide en palabras conservando los huecos, para que cada palabra sea un
  // bloque indivisible y el hueco una pausa.
  const tokens = title.text.split(/(\s+)/).filter((token) => token.length > 0);
  let charIndex = 0;

  return (
    <Sequence from={from} durationInFrames={durationInFrames} layout="none">
      <AbsoluteFill
        style={{ alignItems: 'center', justifyContent: 'flex-start', paddingTop: 130 }}
      >
        <div
          style={{
            maxWidth: '90%',
            padding: '20px 26px',
            borderRadius: 26,
            background: 'rgba(8, 10, 22, 0.62)',
            border: `3px solid ${colors.active}`,
            boxShadow: '0 18px 50px rgba(0, 0, 0, 0.55)',
            display: 'flex',
            flexWrap: 'wrap',
            justifyContent: 'center',
            alignItems: 'baseline',
            columnGap: 12,
            rowGap: 4,
          }}
        >
          {tokens.map((token, tokenIndex) => {
            if (/^\s+$/.test(token)) {
              charIndex += token.length;
              return null;
            }
            const startIndex = charIndex;
            charIndex += token.length;

            return (
              <span
                key={`word-${tokenIndex}`}
                style={{
                  display: 'inline-block',
                  whiteSpace: 'nowrap',
                  fontFamily: TITLE_FAMILY,
                  fontWeight: 900,
                  fontSize,
                  letterSpacing: 1,
                  color: '#FFFFFF',
                  textTransform: 'uppercase',
                  textShadow: `0 4px 0 rgba(0,0,0,0.55), 0 0 22px ${colors.active}55`,
                }}
              >
                {Array.from(token).map((character, letterIndex) => (
                  <Character
                    key={`${character}-${startIndex + letterIndex}`}
                    character={character}
                    index={startIndex + letterIndex}
                    staggerFrames={staggerFrames}
                  />
                ))}
              </span>
            );
          })}
        </div>
      </AbsoluteFill>
    </Sequence>
  );
};

/**
 * Una letra del rótulo, con su propia animación de entrada.
 *
 * @param props Letra, índice global y cadencia entre letras.
 * @returns Letra animada.
 */
const Character: React.FC<{
  character: string;
  index: number;
  staggerFrames: number;
}> = ({ character, index, staggerFrames }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const delay = index * staggerFrames;

  const appear = spring({
    frame: Math.max(0, frame - delay),
    fps,
    config: { damping: 12, mass: 0.35, stiffness: 170 },
  });
  const visible = frame >= delay;
  const scale = 0.4 + 0.6 * Math.min(appear, 1);
  const translateY = (1 - Math.min(appear, 1)) * 24;

  return (
    <span
      style={{
        display: 'inline-block',
        opacity: visible ? Math.min(1, appear * 1.4) : 0,
        transform: `translateY(${translateY}px) scale(${scale})`,
      }}
    >
      {character}
    </span>
  );
};
