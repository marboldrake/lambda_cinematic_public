"""Configura un GitHub Actions Secret desde una variable de entorno.

El valor **nunca** se imprime ni se escribe en disco: se lee del entorno, se
cifra con la clave pública del repositorio (sealed box de libsodium, igual que la
interfaz web) y se envía por la API. La verificación posterior solo lista los
nombres de los secretos.

Uso:
    $env:GEMINI_API_KEY = "<valor>"
    $env:GITHUB_TOKEN = "<token con permiso admin del repo>"
    python scripts/set_github_secret.py --repo marboldrake/lambda_cinematic --name GEMINI_API_KEY

El token de GitHub también se puede obtener del gestor de credenciales del
sistema en lugar de la variable de entorno.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Final

API: Final[str] = "https://api.github.com"
SECRET_VALUE_ENV: Final[str] = "SECRET_VALUE"
CREDENTIAL_MANAGER: Final[Path] = Path(r"C:\Program Files\Git\ucrt64\bin\git-credential-manager.exe")


class SecretError(RuntimeError):
    """No se pudo configurar el secreto."""


def _github_token() -> str:
    """Obtiene un token de GitHub para la API.

    Returns:
        El token, tomado de ``GITHUB_TOKEN`` o del gestor de credenciales.

    Raises:
        SecretError: Si no hay token disponible.
    """
    token = (os.environ.get("GITHUB_TOKEN") or "").strip()
    if token:
        return token

    if CREDENTIAL_MANAGER.is_file():
        try:
            completed = subprocess.run(
                [str(CREDENTIAL_MANAGER), "get"],
                input="protocol=https\nhost=github.com\n\n",
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise SecretError(f"No se pudo consultar el gestor de credenciales: {exc}") from exc
        for line in (completed.stdout or "").splitlines():
            if line.startswith("password="):
                return line.split("=", 1)[1].strip()
    raise SecretError("Falta GITHUB_TOKEN y no hay credenciales de GitHub en el sistema")


def _request(url: str, token: str, *, method: str = "GET", body: dict | None = None) -> dict:
    """Llama a la API de GitHub.

    Args:
        url: URL absoluta.
        token: Token de autorización.
        method: Verbo HTTP.
        body: Cuerpo JSON opcional.

    Returns:
        Respuesta decodificada (o diccionario vacío si no hay cuerpo).

    Raises:
        SecretError: Si la API responde con error.
    """
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Authorization", f"Bearer {token}")
    request.add_header("Accept", "application/vnd.github+json")
    request.add_header("X-GitHub-Api-Version", "2022-11-28")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise SecretError(f"API {method} {url} → {exc.code}: {detail}") from exc
    return json.loads(payload) if payload.strip() else {}


def set_secret(repo: str, name: str, value: str) -> None:
    """Cifra el valor y lo guarda como secreto del repositorio.

    Args:
        repo: ``propietario/nombre``.
        name: Nombre del secreto.
        value: Valor en claro (no se imprime).

    Raises:
        SecretError: Si falta el valor o la API falla.
    """
    if not value:
        raise SecretError(f"El valor del secreto {name} está vacío")

    from nacl.public import PublicKey, SealedBox  # noqa: PLC0415

    token = _github_token()
    key_info = _request(f"{API}/repos/{repo}/actions/secrets/public-key", token)
    key_id = str(key_info.get("key_id") or "")
    key_b64 = str(key_info.get("key") or "")
    if not key_id or not key_b64:
        raise SecretError("La API no devolvió la clave pública del repositorio")

    public_key = PublicKey(base64.b64decode(key_b64))
    sealed = SealedBox(public_key).encrypt(value.encode("utf-8"))
    encrypted_value = base64.b64encode(sealed).decode("ascii")

    _request(
        f"{API}/repos/{repo}/actions/secrets/{name}",
        token,
        method="PUT",
        body={"encrypted_value": encrypted_value, "key_id": key_id},
    )


def list_secrets(repo: str) -> list[str]:
    """Lista los nombres de los secretos del repositorio.

    Args:
        repo: ``propietario/nombre``.

    Returns:
        Nombres de los secretos (nunca sus valores).
    """
    token = _github_token()
    payload = _request(f"{API}/repos/{repo}/actions/secrets", token)
    return sorted(str(item.get("name")) for item in payload.get("secrets", []))


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada.

    Args:
        argv: Argumentos de línea de comandos.

    Returns:
        ``0`` si el secreto queda configurado y visible en la lista.
    """
    parser = argparse.ArgumentParser(description="Configura un secret de GitHub")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument(
        "--value-env",
        default=None,
        help=f"Variable de entorno con el valor (por defecto {SECRET_VALUE_ENV} o el propio nombre)",
    )
    parser.add_argument("--list", action="store_true", help="Solo listar los secretos existentes")
    args = parser.parse_args(argv)

    try:
        if args.list:
            print(", ".join(list_secrets(args.repo)) or "(sin secretos)")
            return 0

        env_name = args.value_env or (
            SECRET_VALUE_ENV if os.environ.get(SECRET_VALUE_ENV) else args.name
        )
        value = (os.environ.get(env_name) or "").strip()
        set_secret(args.repo, args.name, value)
        names = list_secrets(args.repo)
        print(f"secreto {args.name} configurado; secretos del repo: {', '.join(names)}")
        return 0
    except SecretError as exc:
        print(f"ERROR: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
