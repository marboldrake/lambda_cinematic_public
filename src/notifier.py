"""Aviso de fin de producción por correo y por el resumen del job.

El workflow diario se lanza solo a las 08:00 UTC (medianoche en Pacífico, 08:00
en Canarias en invierno). Al terminar, este módulo deja el resultado en tres
sitios, en este orden:

1. **Resumen del job** (``$GITHUB_STEP_SUMMARY``): siempre, sin credenciales.
2. **Correo** por SMTP de Gmail: si existen ``NOTIFY_EMAIL`` y
   ``GMAIL_APP_PASSWORD`` (y ``GMAIL_USER``). Si faltan, se registra el aviso y
   se sigue: la notificación nunca tumba la producción.
3. **Marcador local** ``state/last_notification.txt`` para auditar qué se envió.

Para las notificaciones push en el móvil, GitHub las manda con la app oficial
cuando el workflow termina o falla; no hace falta token adicional: se configuran
en la app (Settings > Notifications > Actions).
"""

from __future__ import annotations

import logging
import os
import smtplib
import ssl
from datetime import UTC, datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Final

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parent.parent
SUMMARY_PATH: Final[Path] = PROJECT_ROOT / "output" / "run_summary.json"
MARKER_PATH: Final[Path] = PROJECT_ROOT / "state" / "last_notification.txt"

SMTP_HOST: Final[str] = "smtp.gmail.com"
SMTP_PORT: Final[int] = 465
SUBJECT_PREFIX: Final[str] = "[Shorts]"


def _env(name: str) -> str:
    """Lee una variable de entorno y la devuelve sin espacios."""
    return (os.environ.get(name) or "").strip()


def build_message() -> str:
    """Compone el texto del aviso a partir del resumen de la tanda.

    Returns:
        Texto plano con fecha, canal, número de vídeos, títulos y errores.
    """
    from json import loads

    lines: list[str] = [
        f"Producción de Shorts terminada: {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}",
        "",
    ]

    if not SUMMARY_PATH.is_file():
        lines.append("No hay output/run_summary.json: la producción no llegó a correr.")
        return "\n".join(lines)

    try:
        summary = loads(SUMMARY_PATH.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - el aviso no debe fallar por el JSON
        lines.append(f"Resumen ilegible: {exc}")
        return "\n".join(lines)

    ok = summary.get("videos_ok", 0)
    requested = summary.get("videos_requested", 0)
    lines.append(f"Vídeos válidos: {ok}/{requested}")
    lines.append(f"Canal: {summary.get('channel', '?')}")
    lines.append(f"Compositor: {summary.get('compositor', '?')}")
    lines.append(f"Duración de la tanda: {summary.get('elapsed_sec', '?')} s")
    lines.append("")

    for result in summary.get("results", []) or []:
        if not isinstance(result, dict):
            continue
        state = "OK" if result.get("ok") else "FALLIDO"
        lines.append(f"- vídeo {int(result.get('index', 0)) + 1}: {state}")
        lines.append(f"  título: {result.get('title') or '(sin título)'}")
        lines.append(f"  personaje: {result.get('character') or '?'}")
        lines.append(f"  duración: {result.get('duration_sec')} s")
        if result.get("publish_at_utc"):
            lines.append(f"  publicación programada: {result['publish_at_utc']}")
        if result.get("error"):
            lines.append(f"  error: {result['error']}")
        failures = result.get("quality_failures") or []
        if failures:
            lines.append(f"  calidad: {', '.join(str(item) for item in failures)}")

    return "\n".join(lines)


def write_step_summary(body: str) -> None:
    """Añade el aviso al resumen del job de GitHub.

    Args:
        body: Texto a añadir.
    """
    path = _env("GITHUB_STEP_SUMMARY")
    if not path:
        LOGGER.debug("Sin GITHUB_STEP_SUMMARY: no se escribe resumen de job")
        return
    with Path(path).open("a", encoding="utf-8") as handle:
        handle.write("## Aviso de producción\n\n```\n" + body.strip() + "\n```\n")


def send_email(body: str) -> bool:
    """Envía el aviso por Gmail.

    Args:
        body: Cuerpo del mensaje.

    Returns:
        ``True`` si se envió; ``False`` si faltan credenciales o el envío falló.
    """
    user = _env("GMAIL_USER") or _env("NOTIFY_EMAIL")
    password = _env("GMAIL_APP_PASSWORD")
    recipient = _env("NOTIFY_EMAIL")

    if not user or not password or not recipient:
        LOGGER.warning(
            "Aviso por correo omitido: faltan GMAIL_USER/GMAIL_APP_PASSWORD/NOTIFY_EMAIL"
        )
        return False

    message = EmailMessage()
    message["From"] = user
    message["To"] = recipient
    message["Subject"] = f"{SUBJECT_PREFIX} producción terminada"
    message.set_content(body)

    try:
        context = ssl.create_default_context()
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=context, timeout=45) as server:
            server.login(user, password)
            server.send_message(message)
    except Exception as exc:  # noqa: BLE001 - nunca tumbar la producción
        LOGGER.error("No se pudo enviar el aviso por correo: %s", exc)
        return False

    LOGGER.info("Aviso enviado a %s", recipient)
    return True


def notify() -> None:
    """Deja el aviso en el resumen del job, por correo y en un marcador local."""
    body = build_message()
    write_step_summary(body)
    sent = send_email(body)

    MARKER_PATH.parent.mkdir(parents=True, exist_ok=True)
    MARKER_PATH.write_text(
        f"{datetime.now(UTC).isoformat(timespec='seconds')} email={'si' if sent else 'no'}\n"
        + body
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(body)


def main() -> int:
    """Punto de entrada: `python -m src.notifier`."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    notify()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
