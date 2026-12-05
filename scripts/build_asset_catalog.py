"""Genera el catálogo de assets del proyecto (sin IA, solo disco + ffprobe).

El resultado es ``assets/asset_catalog.json``: el inventario que consume el
pipeline (y el que se resume en el prompt de Gemini para que elija assets por
nombre). También escribe ``assets/ASSET_NAMES.md``, una lista legible solo de
nombres.

Uso:
    python scripts/build_asset_catalog.py
    python scripts/build_asset_catalog.py --no-durations   # sin ffprobe
    python scripts/build_asset_catalog.py --check          # solo verifica

El catálogo es determinista: mismo contenido en disco, mismo JSON.
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parent.parent
ASSETS_DIR: Final[Path] = PROJECT_ROOT / "assets"
CATALOG_PATH: Final[Path] = ASSETS_DIR / "asset_catalog.json"
NAMES_PATH: Final[Path] = ASSETS_DIR / "ASSET_NAMES.md"

#: Carpeta de efectos de sonido (el nombre real lleva un espacio).
SFX_ROOT_NAME: Final[str] = "audio efects"
CHARACTERS_ROOT_NAME: Final[str] = "Personajes"
BACKGROUNDS_ROOT_NAME: Final[str] = "Backgrounds"

IMAGE_SUFFIXES: Final[frozenset[str]] = frozenset(
    {".png", ".jpg", ".jpeg", ".webp"}
)
AUDIO_SUFFIXES: Final[frozenset[str]] = frozenset({".mp3", ".wav", ".m4a", ".ogg"})

#: Poses del personaje que representan una emoción (el resto son movimientos).
EMOTION_POSES: Final[frozenset[str]] = frozenset(
    {"triste", "feliz", "pensativo", "sorprendido", "enfadado"}
)

#: Carpetas de overlays y su identificador corto.
OVERLAY_ROOTS: Final[dict[str, str]] = {
    "IA": "ia",
    "Fianzas": "fianzas",
    "Marcas": "marcas",
}

LOGGER: Final[logging.Logger] = logging.getLogger("asset_catalog")


def slug(text: str) -> str:
    """Normaliza un nombre de archivo o carpeta a un identificador estable.

    Args:
        text: Texto original (puede llevar espacios, acentos o ``&``).

    Returns:
        Identificador en minúsculas, sin acentos y con ``_`` en los huecos.
    """
    import re
    import unicodedata

    decomposed = unicodedata.normalize("NFKD", text)
    ascii_text = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", ascii_text).strip("_").lower()
    return cleaned or "x"


def probe_duration(path: Path) -> float | None:
    """Mide un archivo de audio con ``ffprobe``.

    Args:
        path: Archivo de audio.

    Returns:
        Duración en segundos redondeada a milésimas, o ``None`` si ``ffprobe``
        no está disponible o no puede leer el archivo.
    """
    binary = shutil.which("ffprobe")
    if binary is None:
        return None
    try:
        completed = subprocess.run(
            [
                binary,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    try:
        return round(float(completed.stdout.strip()), 3)
    except ValueError:
        return None


def _relative(path: Path) -> str:
    """Devuelve la ruta relativa al repo en formato POSIX."""
    return path.relative_to(PROJECT_ROOT).as_posix()


def _split_pose(stem: str) -> tuple[str, str]:
    """Separa ``prefijo_pose`` en (prefijo, pose).

    Args:
        stem: Nombre del archivo sin extensión.

    Returns:
        Tupla ``(prefijo, pose)``. Si no hay ``_``, la pose es ``"idle"``.
    """
    if "_" not in stem:
        return stem, "idle"
    prefix, _, pose = stem.rpartition("_")
    return prefix, pose


def build_characters() -> dict[str, Any]:
    """Inventaría ``assets/Personajes``: un rol por carpeta con sus poses."""
    root = ASSETS_DIR / CHARACTERS_ROOT_NAME
    characters: dict[str, Any] = {}
    if not root.is_dir():
        return characters

    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        role_id = slug(folder.name)
        images: dict[str, str] = {}
        for image in sorted(folder.rglob("*")):
            if not image.is_file() or image.suffix.lower() not in IMAGE_SUFFIXES:
                continue
            pose = _split_pose(image.stem)[1]
            images.setdefault(pose, _relative(image))
        if not images:
            continue
        poses = sorted(images)
        characters[role_id] = {
            "id": role_id,
            "display": folder.name,
            "dir": _relative(folder),
            "images": {pose: images[pose] for pose in poses},
            "poses": poses,
            "emotion_poses": [p for p in poses if p in EMOTION_POSES],
            "motion_poses": [p for p in poses if p not in EMOTION_POSES],
            "default_pose": "explicativo" if "explicativo" in images else poses[0],
        }
    return characters


def _hero_image(files: list[Path]) -> str:
    """Elige la imagen principal de un fondo multilámina.

    Prioridad: ``origbig``/``orig`` (naturaleza), ``postapocalypse*``
    (apocalíptico), luego el archivo de mayor tamaño.

    Args:
        files: Imágenes candidatas del fondo.

    Returns:
        Ruta relativa POSIX de la imagen elegida.
    """
    by_stem = {f.stem.lower(): f for f in files}
    for preferred in ("origbig", "orig"):
        if preferred in by_stem:
            return _relative(by_stem[preferred])
    for stem in sorted(by_stem):
        if stem.startswith("postapocalypse") and stem.removeprefix("postapocalypse").isdigit():
            return _relative(by_stem[stem])
    biggest = max(files, key=lambda f: (f.stat().st_size, f.name))
    return _relative(biggest)


def build_backgrounds() -> dict[str, Any]:
    """Inventaría ``assets/Backgrounds`` como familias y variantes.

    Returns:
        Diccionario ``{family: {"variants": {...}, "ids": [...]}}``.
    """
    root = ASSETS_DIR / BACKGROUNDS_ROOT_NAME
    families: dict[str, Any] = {}
    if not root.is_dir():
        return families

    for family_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        family = slug(family_dir.name)
        variants: dict[str, Any] = {}

        # Variante simple: la familia contiene imágenes sueltas.
        loose = [
            f
            for f in sorted(family_dir.iterdir())
            if f.is_file() and f.suffix.lower() in IMAGE_SUFFIXES
        ]
        if loose:
            variants[family] = {
                "id": family,
                "family": family,
                "label": family_dir.name,
                "hero": _hero_image(loose),
                "layers": [_relative(f) for f in loose],
            }

        # Variante compuesta: subcarpetas; puede haber un nivel extra de tono.
        for sub in sorted(p for p in family_dir.iterdir() if p.is_dir()):
            sub_images = [
                f
                for f in sorted(sub.iterdir())
                if f.is_file() and f.suffix.lower() in IMAGE_SUFFIXES
            ]
            tone_dirs = sorted(p for p in sub.iterdir() if p.is_dir())
            if sub_images:
                variant_id = f"{family}/{slug(sub.name)}"
                variants[variant_id] = {
                    "id": variant_id,
                    "family": family,
                    "label": f"{family_dir.name} / {sub.name}",
                    "hero": _hero_image(sub_images),
                    "layers": [_relative(f) for f in sub_images],
                }
            for tone_dir in tone_dirs:
                tone_images = [
                    f
                    for f in sorted(tone_dir.iterdir())
                    if f.is_file() and f.suffix.lower() in IMAGE_SUFFIXES
                ]
                if not tone_images:
                    continue
                variant_id = f"{family}/{slug(sub.name)}/{slug(tone_dir.name)}"
                variants[variant_id] = {
                    "id": variant_id,
                    "family": family,
                    "label": f"{family_dir.name} / {sub.name} / {tone_dir.name}",
                    "hero": _hero_image(tone_images),
                    "layers": [_relative(f) for f in tone_images],
                }

        if variants:
            families[family] = {
                "id": family,
                "display": family_dir.name,
                "ids": sorted(variants),
                "variants": variants,
            }
    return families


def build_sfx(with_durations: bool = True) -> dict[str, Any]:
    """Inventaría ``assets/audio efects`` con la duración de cada efecto."""
    root = ASSETS_DIR / SFX_ROOT_NAME
    cues: dict[str, Any] = {}
    if not root.is_dir():
        return cues

    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        group = slug(folder.name)
        for audio in sorted(folder.iterdir()):
            if not audio.is_file() or audio.suffix.lower() not in AUDIO_SUFFIXES:
                continue
            cue_id = f"{group}/{slug(audio.stem)}"
            cues[cue_id] = {
                "id": cue_id,
                "group": group,
                "file": _relative(audio),
                "duration_sec": probe_duration(audio) if with_durations else None,
            }
    return cues


def build_overlays() -> dict[str, Any]:
    """Inventaría los overlays estáticos (IA, marcas, finanzas)."""
    overlays: dict[str, Any] = {}
    for folder_name, prefix in OVERLAY_ROOTS.items():
        folder = ASSETS_DIR / folder_name
        if not folder.is_dir():
            continue
        for image in sorted(folder.rglob("*")):
            if not image.is_file() or image.suffix.lower() not in IMAGE_SUFFIXES:
                continue
            group = prefix
            parts = image.relative_to(folder).parts
            if len(parts) > 1:
                group = f"{prefix}_{slug(parts[0])}"
            overlay_id = f"{group}/{slug(image.stem)}"
            overlays.setdefault(
                overlay_id,
                {"id": overlay_id, "group": group, "file": _relative(image)},
            )
    return overlays


def build_music() -> dict[str, Any]:
    """Describe el generador de música local y su configuración por defecto."""
    root = ASSETS_DIR / "music" / "lambda_adaptive_music_test"
    generator = root / "music_generator.py"
    config_path = root / "music_config.json"
    if not generator.is_file():
        return {}
    default_config: dict[str, Any] = {}
    if config_path.is_file():
        try:
            default_config = json.loads(config_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            default_config = {}
    return {
        "generator": _relative(generator),
        "default_config": _relative(config_path) if config_path.is_file() else None,
        "sample_output": _relative(root / "lambda_music.wav")
        if (root / "lambda_music.wav").is_file()
        else None,
        "defaults": default_config,
    }


def build_catalog(with_durations: bool = True) -> dict[str, Any]:
    """Construye el catálogo completo.

    Args:
        with_durations: Si es ``False`` no se llama a ``ffprobe``.

    Returns:
        Diccionario serializable con todo el inventario.
    """
    characters = build_characters()
    backgrounds = build_backgrounds()
    sfx = build_sfx(with_durations=with_durations)
    overlays = build_overlays()

    background_ids = sorted(
        variant_id
        for family in backgrounds.values()
        for variant_id in family["variants"]
    )

    return {
        "version": 2,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "counts": {
            "characters": len(characters),
            "backgrounds": len(background_ids),
            "sfx": len(sfx),
            "overlays": len(overlays),
        },
        "characters": characters,
        "backgrounds": backgrounds,
        "background_ids": background_ids,
        "sfx": sfx,
        "overlays": overlays,
        "music": build_music(),
    }


def write_names(catalog: dict[str, Any]) -> None:
    """Escribe ``assets/ASSET_NAMES.md`` con los nombres y duraciones."""
    lines: list[str] = [
        "# Nombres de assets",
        "",
        "Generado por `scripts/build_asset_catalog.py`. No editar a mano.",
        "",
        f"- Personajes: {catalog['counts']['characters']}",
        f"- Fondos: {catalog['counts']['backgrounds']}",
        f"- Efectos de audio: {catalog['counts']['sfx']}",
        f"- Overlays: {catalog['counts']['overlays']}",
        "",
        "## Personajes",
        "",
    ]
    for role_id, character in catalog["characters"].items():
        poses = ", ".join(character["poses"])
        lines.append(f"- `{role_id}` ({character['display']}): {poses}")
    lines += ["", "## Fondos", ""]
    for family_id, family in catalog["backgrounds"].items():
        lines.append(f"### {family_id}")
        lines.append("")
        for variant_id in family["ids"]:
            lines.append(f"- `{variant_id}`")
        lines.append("")
    lines += ["## Efectos de audio", ""]
    for group in sorted({cue["group"] for cue in catalog["sfx"].values()}):
        lines.append(f"### {group}")
        lines.append("")
        for cue_id, cue in catalog["sfx"].items():
            if cue["group"] != group:
                continue
            duration = cue["duration_sec"]
            suffix = f" — {duration:.2f} s" if isinstance(duration, (int, float)) else ""
            lines.append(f"- `{cue_id}`{suffix}")
        lines.append("")
    lines += ["## Overlays", ""]
    for group in sorted({overlay["group"] for overlay in catalog["overlays"].values()}):
        lines.append(f"### {group}")
        lines.append("")
        for overlay_id, overlay in catalog["overlays"].items():
            if overlay["group"] == group:
                lines.append(f"- `{overlay_id}`")
        lines.append("")
    NAMES_PATH.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada del script.

    Args:
        argv: Argumentos de línea de comandos.

    Returns:
        ``0`` si el catálogo se generó (o existe, con ``--check``).
    """
    parser = argparse.ArgumentParser(description="Genera assets/asset_catalog.json")
    parser.add_argument(
        "--no-durations",
        action="store_true",
        help="No mide audios con ffprobe (catálogo sin duration_sec).",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="No escribe nada; falla si el catálogo no existe.",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.check:
        if not CATALOG_PATH.is_file():
            LOGGER.error("Falta %s; ejecuta el script sin --check", CATALOG_PATH)
            return 1
        LOGGER.info("Catálogo presente: %s", CATALOG_PATH)
        return 0

    catalog = build_catalog(with_durations=not args.no_durations)
    CATALOG_PATH.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    write_names(catalog)
    LOGGER.info(
        "Catálogo escrito: %d personajes, %d fondos, %d sfx, %d overlays",
        catalog["counts"]["characters"],
        catalog["counts"]["backgrounds"],
        catalog["counts"]["sfx"],
        catalog["counts"]["overlays"],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
