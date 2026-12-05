import { continueRender, delayRender, staticFile } from 'remotion';
import { useEffect, useState } from 'react';

/** Familia de los subtítulos. */
export const SUBTITLE_FAMILY = 'ShortsSubtitle';
/** Familia del rótulo de cierre. */
export const TITLE_FAMILY = 'ShortsTitle';

type FontFiles = { black?: string; extrabold?: string; bold?: string } | undefined;

/**
 * Carga las tipografías del proyecto desde `remotion/public/fonts`.
 *
 * Remotion espera a `document.fonts.load` antes de capturar el primer frame: sin
 * esto, el texto saldría con la fuente de respaldo en las primeras escenas.
 *
 * @param fonts Rutas relativas de los .ttf que publica Python.
 * @returns Nada; deja las fuentes registradas cuando el render puede seguir.
 */
export const useProjectFonts = (fonts: FontFiles): void => {
  const [handle] = useState(() => delayRender('Cargando tipografías del proyecto'));
  const black = fonts?.black;
  const extrabold = fonts?.extrabold;
  const bold = fonts?.bold;

  useEffect(() => {
    if (!black && !extrabold && !bold) {
      continueRender(handle);
      return;
    }

    const faces: string[] = [];
    if (black) {
      faces.push(
        `@font-face{font-family:'${SUBTITLE_FAMILY}';src:url('${staticFile(black)}') format('truetype');font-weight:900;font-display:block;}`
      );
      faces.push(
        `@font-face{font-family:'${TITLE_FAMILY}';src:url('${staticFile(black)}') format('truetype');font-weight:900;font-display:block;}`
      );
    }
    if (extrabold) {
      faces.push(
        `@font-face{font-family:'${SUBTITLE_FAMILY}';src:url('${staticFile(extrabold)}') format('truetype');font-weight:800;font-display:block;}`
      );
      faces.push(
        `@font-face{font-family:'${TITLE_FAMILY}';src:url('${staticFile(extrabold)}') format('truetype');font-weight:800;font-display:block;}`
      );
    }
    if (bold) {
      faces.push(
        `@font-face{font-family:'${SUBTITLE_FAMILY}';src:url('${staticFile(bold)}') format('truetype');font-weight:700;font-display:block;}`
      );
      faces.push(
        `@font-face{font-family:'${TITLE_FAMILY}';src:url('${staticFile(bold)}') format('truetype');font-weight:700;font-display:block;}`
      );
    }

    const style = document.createElement('style');
    style.textContent = faces.join('\n');
    document.head.appendChild(style);

    const request = [`900 72px ${SUBTITLE_FAMILY}`, `900 58px ${TITLE_FAMILY}`];
    Promise.all(request.map((font) => document.fonts.load(font)))
      .then(() => document.fonts.ready)
      .then(() => continueRender(handle))
      .catch(() => continueRender(handle));
  }, [handle, black, extrabold, bold]);
};
