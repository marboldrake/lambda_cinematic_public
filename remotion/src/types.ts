/** Tipos de las props que Python pasa a la composición. */

export type SceneClip = {
  /** Ruta relativa dentro de `remotion/public` (resuelta con staticFile). */
  src: string;
  startSec: number;
  durationSec: number;
  template: string;
  background: string;
  pose: string;
  /** Clip de apoyo (b-roll) en la zona derecha; relativo a `public`. */
  coverClip?: string | null;
};

export type CaptionWord = {
  text: string;
  startSec: number;
  endSec: number;
};

export type CaptionGroup = {
  startSec: number;
  endSec: number;
  highlight: number | null;
  anchor: 'top' | 'bottom';
  vertical: number;
  words: CaptionWord[];
};

export type SfxClip = {
  src: string;
  atSec: number;
  durationSec: number | null;
  gain: number;
};

export type MusicClip = {
  src: string;
  gain: number;
};

export type ClosingTitleData = {
  text: string;
  startSec: number;
  endSec: number;
  staggerSec: number;
};

export type FontFiles = {
  black?: string;
  extrabold?: string;
  bold?: string;
};

export type ShortProps = {
  fps: number;
  width: number;
  height: number;
  durationInFrames: number;
  scenes: SceneClip[];
  captions: CaptionGroup[];
  closingTitle: ClosingTitleData | null;
  sfx: SfxClip[];
  music: MusicClip | null;
  fonts: FontFiles;
  title: string;
  colors: { base: string; active: string };
};
