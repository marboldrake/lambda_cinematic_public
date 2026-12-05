"""Herramienta de línea de comandos para generar assets 2.5D.

Uso:
    python scripts/generate_assets.py                      # las cuatro primitivas
    python scripts/generate_assets.py --kind pulse --kind fall
    python scripts/generate_assets.py --frames 32 --size 320 --out output/animations
    python scripts/generate_assets.py --register           # además las guarda en la biblioteca

``--register`` copia las hojas a la biblioteca privada montada en ``assets/``
(``_library/taxonomy/sprites/effects``) y actualiza su índice.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from lib.procedural_assets import (  # noqa: E402
    DEFAULT_FPS,
    DEFAULT_FRAMES,
    DEFAULT_SIZE,
    SUPPORTED_KINDS,
    generate_asset,
)


def main(argv: list[str] | None = None) -> int:
    """Genera los assets pedidos.

    Args:
        argv: Argumentos de línea de comandos.

    Returns:
        ``0`` si todo se generó.
    """
    parser = argparse.ArgumentParser(description="Genera assets 2.5D procedurales")
    parser.add_argument("--kind", action="append", choices=list(SUPPORTED_KINDS), default=None)
    parser.add_argument("--frames", type=int, default=DEFAULT_FRAMES)
    parser.add_argument("--size", type=int, default=DEFAULT_SIZE)
    parser.add_argument("--fps", type=int, default=DEFAULT_FPS)
    parser.add_argument("--out", default="output/animations")
    parser.add_argument("--force", action="store_true")
    parser.add_argument(
        "--register",
        action="store_true",
        help="Copia el resultado a la biblioteca privada (assets/_library/...)",
    )
    args = parser.parse_args(argv)

    kinds = args.kind or list(SUPPORTED_KINDS)
    output_dir = (PROJECT_ROOT / args.out).resolve()

    registered = 0
    for kind in kinds:
        record = generate_asset(
            kind,
            output_dir,
            frames=args.frames,
            size=args.size,
            fps=args.fps,
            force=args.force,
        )
        print(f"{kind:8s} {record.frames} frames -> {record.sheet_path}")
        if args.register:
            library_root = PROJECT_ROOT / "assets"
            if not (library_root / "_library").is_dir():
                print("  aviso: la biblioteca no está montada; no se registra")
                continue
            from lib.asset_library_manager import AssetLibrary  # noqa: PLC0415

            library = AssetLibrary(library_root)
            library.save_asset(
                Path(record.sheet_path),
                category="_library/taxonomy/sprites/effects",
                name=f"{kind}_sprite",
                description=record.description,
                origin="generado",
                license_name="propietario",
                tags=list(record.tags),
            )
            registered += 1

    if registered:
        print(f"registrados en la biblioteca: {registered}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
