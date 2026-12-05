"""Comprueba la sintaxis de los módulos JavaScript del motor visual.

Los archivos del proyecto son módulos ES (``import``/``export``). ``node --check``
solo parsea como módulo si la extensión es ``.mjs`` o el paquete lo declara, así
que cada archivo se copia a un temporal ``.mjs`` antes de validarlo.

Uso:
    python scripts/check_js.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Final

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parent.parent
#: Carpetas con módulos ES que no compila ningún bundler.
TARGETS: Final[tuple[Path, ...]] = (
    PROJECT_ROOT / "lib" / "cinematic",
    PROJECT_ROOT / "lib",
    PROJECT_ROOT / "templates",
)


def node_binary() -> str | None:
    """Localiza Node.js.

    Returns:
        Ruta del ejecutable o ``None`` si no está en ``PATH``.
    """
    return shutil.which("node")


def check_file(node: str, path: Path) -> str | None:
    """Valida un módulo ES.

    Args:
        node: Ruta del ejecutable de Node.
        path: Archivo ``.js`` a validar.

    Returns:
        Mensaje de error, o ``None`` si la sintaxis es correcta.
    """
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "module.mjs"
        shutil.copyfile(path, copy)
        completed = subprocess.run(
            [node, "--check", str(copy)],
            capture_output=True,
            text=True,
            check=False,
        )
    if completed.returncode == 0:
        return None
    detail = (completed.stderr or completed.stdout or "").strip().splitlines()
    return "\n".join(detail[-4:]) or f"código {completed.returncode}"


def main() -> int:
    """Valida todos los módulos de las carpetas objetivo.

    Returns:
        ``0`` si todo parsea; ``1`` si hay errores o falta Node.
    """
    node = node_binary()
    if node is None:
        print("ERROR: node no está en PATH; no se puede validar el JavaScript")
        return 1

    files: list[Path] = []
    for target in TARGETS:
        if target.is_dir():
            files.extend(sorted(p for p in target.glob("*.js") if p.is_file()))

    if not files:
        print("ERROR: no se encontraron módulos .js")
        return 1

    failures = 0
    for path in files:
        error = check_file(node, path)
        relative = path.relative_to(PROJECT_ROOT)
        if error is None:
            print(f"ok   {relative}")
        else:
            failures += 1
            print(f"FALLO {relative}\n{error}")

    print(f"\n{len(files) - failures}/{len(files)} módulos con sintaxis válida")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
