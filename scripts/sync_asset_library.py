"""Sincroniza la biblioteca privada de assets con el runner.

Se ejecuta antes de producir (``pull``) y después de guardar recursos nuevos
(``push``). El token llega por ``ASSETS_REPO_TOKEN`` y **nunca** se escribe en
disco ni se imprime: se inyecta en la URL del remoto solo en memoria y se
restaura el remoto al terminar.

Uso:
    python scripts/sync_asset_library.py pull --root .
    python scripts/sync_asset_library.py push --root . --message "assets: nuevos"
    python scripts/sync_asset_library.py status --root .
"""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Final

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parent.parent

REPO_ENV: Final[str] = "ASSETS_REPO"
TOKEN_ENV: Final[str] = "ASSETS_REPO_TOKEN"
#: Ruta por defecto donde se monta la biblioteca dentro del proyecto.
DEFAULT_MOUNT: Final[str] = "assets"
DEFAULT_REPO: Final[str] = "https://github.com/marboldrake/lambda-assets-library.git"

LOGGER: Final[logging.Logger] = logging.getLogger("sync_asset_library")


class SyncError(RuntimeError):
    """La sincronización no se pudo completar."""


def _token() -> str:
    """Lee el token del entorno.

    Returns:
        El token.

    Raises:
        SyncError: Si no está definido.
    """
    token = (os.environ.get(TOKEN_ENV) or "").strip()
    if not token:
        raise SyncError(
            f"Falta {TOKEN_ENV}. Añádelo como secret del repositorio "
            "(fine-grained, Contents: read/write, solo lambda-assets-library)."
        )
    return token


def _repo_url_with_token(url: str, token: str) -> str:
    """Inyecta el token en una URL HTTPS de GitHub.

    Args:
        url: URL sin credenciales.
        token: Token de acceso.

    Returns:
        URL con credenciales para esa invocación de git.

    Raises:
        SyncError: Si la URL no es HTTPS de GitHub.
    """
    if not url.startswith("https://github.com/"):
        raise SyncError(f"URL de biblioteca no soportada: {url}")
    return url.replace("https://", f"https://x-access-token:{token}@", 1)


def _run(command: list[str], *, cwd: Path, env: dict[str, str] | None = None) -> None:
    """Ejecuta git sin volcar el token en los logs.

    Args:
        command: Argumentos del comando.
        cwd: Directorio de trabajo.
        env: Entorno adicional.

    Raises:
        SyncError: Si el comando falla.
    """
    safe = " ".join(part if "x-access-token" not in part else "<url-con-token>" for part in command)
    LOGGER.info("git %s", safe)
    completed = subprocess.run(
        command,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, **(env or {})},
    )
    if completed.returncode != 0:
        tail = (completed.stderr or completed.stdout or "").strip().splitlines()[-6:]
        raise SyncError(f"git falló ({completed.returncode}): {' | '.join(tail)}")


def pull(root: Path, *, repo: str, branch: str, mount: str) -> Path:
    """Clona o actualiza la biblioteca en ``root/mount``.

    Args:
        root: Raíz del proyecto.
        repo: URL del repositorio privado.
        branch: Rama a usar.
        mount: Carpeta destino dentro del proyecto.

    Returns:
        La ruta montada.

    Raises:
        SyncError: Si el token falta o git falla.
    """
    token = _token()
    target = (root / mount).resolve()
    url = _repo_url_with_token(repo, token)

    if (target / ".git").is_dir():
        _run(["git", "remote", "set-url", "origin", url], cwd=target)
        _run(["git", "fetch", "origin", branch, "--depth", "1"], cwd=target)
        _run(["git", "reset", "--hard", f"origin/{branch}"], cwd=target)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        _run(
            ["git", "clone", "--depth", "1", "--branch", branch, url, str(target)],
            cwd=root,
        )

    _run(["git", "remote", "set-url", "origin", repo], cwd=target)
    LOGGER.info("Biblioteca montada en %s", target)
    return target


def push(root: Path, *, repo: str, branch: str, mount: str, message: str) -> bool:
    """Sube los cambios de la biblioteca.

    Args:
        root: Raíz del proyecto.
        repo: URL del repositorio privado.
        branch: Rama a usar.
        mount: Carpeta de la biblioteca.
        message: Mensaje de commit.

    Returns:
        ``True`` si hubo algo que subir; ``False`` si no había cambios.

    Raises:
        SyncError: Si el token falta o git falla.
    """
    token = _token()
    target = (root / mount).resolve()
    if not (target / ".git").is_dir():
        raise SyncError(f"La biblioteca no está montada en {target}")

    _run(["git", "add", "-A"], cwd=target)
    status = subprocess.run(
        ["git", "diff", "--cached", "--quiet"], cwd=str(target), check=False
    )
    if status.returncode == 0:
        LOGGER.info("Sin cambios en la biblioteca")
        return False

    _run(
        [
            "git",
            "-c",
            "user.name=lambda-cinematic-bot",
            "-c",
            "user.email=lambda-cinematic@users.noreply.github.com",
            "commit",
            "-m",
            message,
        ],
        cwd=target,
    )
    url = _repo_url_with_token(repo, token)
    _run(["git", "remote", "set-url", "origin", url], cwd=target)
    try:
        _run(["git", "push", "origin", f"HEAD:{branch}"], cwd=target)
    finally:
        _run(["git", "remote", "set-url", "origin", repo], cwd=target)
    LOGGER.info("Biblioteca sincronizada")
    return True


def status(root: Path, *, mount: str) -> dict[str, object]:
    """Resume el estado de la biblioteca montada.

    Args:
        root: Raíz del proyecto.
        mount: Carpeta de la biblioteca.

    Returns:
        Diccionario con existencia, número de archivos y tamaño.
    """
    target = (root / mount).resolve()
    if not target.is_dir():
        return {"mounted": False, "files": 0, "bytes": 0}
    files = [p for p in target.rglob("*") if p.is_file() and ".git" not in p.parts]
    total = sum(p.stat().st_size for p in files)
    return {"mounted": True, "files": len(files), "bytes": total}


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada.

    Args:
        argv: Argumentos de línea de comandos.

    Returns:
        ``0`` si la operación termina bien.
    """
    parser = argparse.ArgumentParser(description="Sincroniza la biblioteca privada")
    parser.add_argument("action", choices=["pull", "push", "status"])
    parser.add_argument("--root", default=".", help="Raíz del proyecto")
    parser.add_argument("--mount", default=DEFAULT_MOUNT, help="Carpeta destino")
    parser.add_argument(
        "--repo", default=os.environ.get(REPO_ENV) or DEFAULT_REPO, help="URL del repo privado"
    )
    parser.add_argument("--branch", default="main")
    parser.add_argument("--message", default="assets: actualizar biblioteca")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    root = Path(args.root).resolve()

    try:
        if args.action == "pull":
            pull(root, repo=args.repo, branch=args.branch, mount=args.mount)
        elif args.action == "push":
            push(root, repo=args.repo, branch=args.branch, mount=args.mount, message=args.message)
        else:
            print(status(root, mount=args.mount))
    except SyncError as exc:
        LOGGER.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
