import { AbsoluteFill, OffthreadVideo, interpolate, staticFile, useCurrentFrame, useVideoConfig } from 'remotion';

/**
 * Clip de apoyo (b-roll) en la zona derecha de la escena.
 *
 * Se muestra en una tarjeta con marco y ligero zoom para que no parezca un
 * vídeo pegado: entra a los 0,25 s de la escena, se queda unos segundos y se
 * va antes del cierre. Va silenciado: la voz manda.
 *
 * @param props Clip relativo a ``public`` y duración visible.
 * @returns La tarjeta o ``null`` si la escena no trae clip.
 */
export const SpotlightClip: React.FC<{ clip?: string | null; durationSec: number }> = ({
  clip,
  durationSec,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  if (!clip) {
    return null;
  }

  const start = 0.25 * fps;
  const visible = Math.min(durationSec - 0.6, 3.6) * fps;
  const end = start + Math.max(visible, fps);

  if (frame < start || frame > end) {
    return null;
  }

  const enter = interpolate(frame, [start, start + 12], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const exit = interpolate(frame, [end - 10, end], [1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const opacity = Math.min(enter, exit);
  const zoom = 1 + 0.04 * ((frame - start) / Math.max(end - start, 1));

  return (
    <AbsoluteFill style={{ pointerEvents: 'none' }}>
      <div
        style={{
          position: 'absolute',
          right: 60,
          top: '34%',
          width: 400,
          height: 400,
          borderRadius: 28,
          overflow: 'hidden',
          border: '6px solid rgba(255,255,255,0.9)',
          boxShadow: '0 24px 60px rgba(0,0,0,0.55)',
          opacity,
          transform: `scale(${0.94 + 0.06 * enter})`,
        }}
      >
        <OffthreadVideo
          src={staticFile(clip)}
          muted
          style={{ width: '100%', height: '100%', objectFit: 'cover', transform: `scale(${zoom})` }}
        />
      </div>
    </AbsoluteFill>
  );
};
