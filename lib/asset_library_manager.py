"""Gestor de la biblioteca privada de assets de Lambda Cinematic.

La biblioteca vive en un repositorio **privado** independiente
(``lambda-assets-library``) y se monta en el runner con
``scripts/sync_asset_library.py`` usando el token ``ASSETS_REPO_TOKEN``.

Responsabilidades:

* mantener un índice (``metadata/assets_index.json``) con identificador único,
  nombre, categoría, licencia, resolución, etiquetas y uso;
* buscar, evitar duplicados y reutilizar antes de generar de nuevo;
* registrar la procedencia y la licencia de cada recurso
  (``metadata/licenses.json``) y el historial de generaciones;
* no escribir nunca el token en disco: lo recibe por entorno y solo se usa en
  el script de sincronización.

Todo lo que se guarda es local al directorio de la biblioteca; la subida al
repositorio privado la hace el script de sincronización.
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

#: Estructura de la biblioteca (carpetas de primer y segundo nivel).
LIBRARY_STRUCTURE: Final[dict[str, tuple[str, ...]]] = {
    "backgrounds": ("space", "science", "history", "technology", "nature", "medicine", "economics", "engineering"),
    "characters": ("main_character", "expressions", "poses", "animations"),
    "illustrations": ("anatomy", "physics", "chemistry", "biology", "technology", "history"),
    "sprites": ("objects", "emojis", "effects", "particles"),
    "animations": ("explainer", "transitions", "educational", "interactive"),
    "audio": ("sound_effects", "ambience", "music"),
    "metadata": (),
}

INDEX_NAME: Final[str] = "metadata/assets_index.json"
LICENSES_NAME: Final[str] = "metadata/licenses.json"
HISTORY_NAME: Final[str] = "metadata/generation_history.json"
INDEX_VERSION: Final[int] = 1


@dataclass
class AssetRecord:
    """Ficha de un recurso de la biblioteca."""

    id: str
    name: str
    category: str
    relative_path: str
    description: str = ""
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds"))
    origin: str = "propio"
    license: str = "propietario"
    width: int = 0
    height: int = 0
    format: str = ""
    tags: list[str] = field(default_factory=list)
    used_in: list[str] = field(default_factory=list)
    variants: list[str] = field(default_factory=list)
    checksum: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Devuelve la ficha como diccionario serializable."""
        return asdict(self)


class AssetLibrary:
    """Índice y ficheros de la biblioteca privada."""

    def __init__(self, root: Path) -> None:
        """Inicializa el gestor.

        Args:
            root: Directorio raíz de la biblioteca (puede no existir todavía).
        """
        self.root = Path(root).resolve()

    # ------------------------------------------------------------------ paths
    def ensure_structure(self) -> None:
        """Crea la estructura de carpetas de la biblioteca."""
        for parent, children in LIBRARY_STRUCTURE.items():
            base = self.root / parent
            base.mkdir(parents=True, exist_ok=True)
            for child in children:
                (base / child).mkdir(parents=True, exist_ok=True)
                keep = base / child / ".gitkeep"
                if not keep.exists():
                    keep.write_text("", encoding="utf-8")
        (self.root / "metadata").mkdir(parents=True, exist_ok=True)

    def path(self, relative_path: str) -> Path:
        """Resuelve una ruta relativa dentro de la biblioteca.

        Args:
            relative_path: Ruta relativa (``illustrations/anatomy/x.png``).

        Returns:
            Ruta absoluta dentro de la biblioteca.
        """
        return (self.root / relative_path).resolve()

    # ------------------------------------------------------------------ index
    def load_asset_index(self) -> dict[str, Any]:
        """Carga el índice completo.

        Returns:
            Diccionario con ``version`` y ``assets`` (lista de fichas).
        """
        index_path = self.root / INDEX_NAME
        if not index_path.is_file():
            return {"version": INDEX_VERSION, "assets": []}
        try:
            payload = json.loads(index_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            LOGGER.warning("Índice ilegible (%s): se empieza uno nuevo", exc)
            return {"version": INDEX_VERSION, "assets": []}
        if not isinstance(payload, dict) or not isinstance(payload.get("assets"), list):
            return {"version": INDEX_VERSION, "assets": []}
        return payload

    def save_index(self, index: dict[str, Any]) -> None:
        """Escribe el índice en disco.

        Args:
            index: Diccionario del índice.
        """
        self.ensure_structure()
        path = self.root / INDEX_NAME
        path.write_text(
            json.dumps(index, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )

    def get_asset_by_id(self, asset_id: str) -> AssetRecord | None:
        """Busca un recurso por identificador.

        Args:
            asset_id: Identificador único.

        Returns:
            La ficha o ``None``.
        """
        for item in self.load_asset_index().get("assets", []):
            if str(item.get("id")) == asset_id:
                return AssetRecord(**item)
        return None

    def search_asset(
        self,
        *,
        tags: list[str] | None = None,
        category: str | None = None,
        name_contains: str | None = None,
    ) -> list[AssetRecord]:
        """Busca recursos por etiquetas, categoría o nombre.

        Args:
            tags: Etiquetas que debe contener (todas).
            category: Categoría exacta.
            name_contains: Subcadena del nombre, sin distinguir mayúsculas.

        Returns:
            Lista de fichas que cumplen los criterios.
        """
        wanted = [tag.lower() for tag in (tags or [])]
        needle = (name_contains or "").lower()
        results: list[AssetRecord] = []
        for item in self.load_asset_index().get("assets", []):
            record = AssetRecord(**item)
            record_tags = {tag.lower() for tag in record.tags}
            if wanted and not set(wanted).issubset(record_tags):
                continue
            if category and record.category != category:
                continue
            if needle and needle not in record.name.lower():
                continue
            results.append(record)
        return results

    # ------------------------------------------------------------------ write
    def check_duplicate(self, source: Path) -> str | None:
        """Comprueba si un archivo ya está en la biblioteca por checksum.

        Args:
            source: Archivo candidato.

        Returns:
            Identificador del recurso existente, o ``None`` si es nuevo.
        """
        checksum = _checksum(source)
        for item in self.load_asset_index().get("assets", []):
            if item.get("checksum") == checksum:
                return str(item.get("id"))
        return None

    def save_asset(
        self,
        source: Path,
        *,
        category: str,
        name: str | None = None,
        description: str = "",
        origin: str = "propio",
        license_name: str = "propietario",
        tags: list[str] | None = None,
        variants: list[str] | None = None,
    ) -> AssetRecord:
        """Copia un recurso a la biblioteca y lo registra en el índice.

        Si ya existe (mismo checksum) no se copia de nuevo.

        Args:
            source: Archivo original.
            category: Categoría de la estructura (``illustrations/anatomy``...).
            name: Nombre legible; por defecto, el del archivo.
            description: Descripción libre.
            origin: Procedencia (``propio``, ``wikimedia``, ``openverse``...).
            license_name: Identificador de licencia.
            tags: Etiquetas para la búsqueda.
            variants: Variantes disponibles.

        Returns:
            La ficha guardada (existente o nueva).

        Raises:
            FileNotFoundError: Si el archivo de origen no existe.
        """
        if not source.is_file():
            raise FileNotFoundError(f"No existe el asset: {source}")

        existing = self.check_duplicate(source)
        if existing:
            LOGGER.info("Asset ya presente con checksum %s (id %s)", _checksum(source)[:8], existing)
            record = self.get_asset_by_id(existing)
            if record is not None:
                return record

        self.ensure_structure()
        checksum = _checksum(source)
        asset_id = f"{category.replace('/', '_')}_{checksum[:10]}"
        destination_dir = self.root / category
        destination_dir.mkdir(parents=True, exist_ok=True)
        destination = destination_dir / source.name
        if not destination.exists():
            shutil.copy2(source, destination)

        width, height = _image_size(destination)
        record = AssetRecord(
            id=asset_id,
            name=name or source.stem,
            category=category,
            relative_path=destination.relative_to(self.root).as_posix(),
            description=description,
            origin=origin,
            license=license_name,
            width=width,
            height=height,
            format=source.suffix.lower().lstrip("."),
            tags=sorted({tag.lower() for tag in (tags or [])}),
            variants=list(variants or []),
            checksum=checksum,
        )
        index = self.load_asset_index()
        index.setdefault("assets", []).append(record.to_dict())
        self.save_index(index)
        self.update_metadata(record)
        LOGGER.info("Asset guardado: %s (%s)", record.id, record.relative_path)
        return record

    def update_metadata(self, record: AssetRecord) -> None:
        """Actualiza licencias e historial con un recurso.

        Args:
            record: Ficha del recurso guardado.
        """
        self.ensure_structure()
        licenses_path = self.root / LICENSES_NAME
        licenses = _read_json(licenses_path, default={"version": 1, "licenses": {}})
        licenses.setdefault("licenses", {})[record.license] = {
            "id": record.license,
            "origin": record.origin,
            "updated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        licenses_path.write_text(
            json.dumps(licenses, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        history_path = self.root / HISTORY_NAME
        history = _read_json(history_path, default={"version": 1, "events": []})
        history.setdefault("events", []).append(
            {
                "id": record.id,
                "saved_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "origin": record.origin,
                "license": record.license,
            }
        )
        history_path.write_text(
            json.dumps(history, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    def register_usage(self, asset_id: str, video: str) -> None:
        """Anota que un recurso se ha usado en un vídeo.

        Args:
            asset_id: Identificador del recurso.
            video: Identificador del vídeo (p. ej. ``video_01``).
        """
        index = self.load_asset_index()
        for item in index.get("assets", []):
            if str(item.get("id")) == asset_id:
                used = item.setdefault("used_in", [])
                if video not in used:
                    used.append(video)
                    self.save_index(index)
                return
        LOGGER.warning("No se puede registrar uso: asset %s no está en el índice", asset_id)

    def stats(self) -> dict[str, int]:
        """Resumen de la biblioteca.

        Returns:
            Número de recursos y categorías distintas.
        """
        assets = self.load_asset_index().get("assets", [])
        return {
            "assets": len(assets),
            "categories": len({str(item.get("category")) for item in assets}),
        }


def _checksum(path: Path) -> str:
    """Calcula el SHA-256 de un archivo.

    Args:
        path: Archivo a resumir.

    Returns:
        Dígito hexadecimal completo.
    """
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _image_size(path: Path) -> tuple[int, int]:
    """Lee ancho y alto de una imagen sin depender de Pillow.

    Args:
        path: Imagen PNG/JPEG.

    Returns:
        ``(width, height)``; ``(0, 0)`` si no se puede leer.
    """
    try:
        from PIL import Image  # noqa: PLC0415

        with Image.open(path) as image:
            return int(image.width), int(image.height)
    except Exception:  # noqa: BLE001 - el tamaño es informativo
        return 0, 0


def _read_json(path: Path, *, default: dict[str, Any]) -> dict[str, Any]:
    """Lee un JSON o devuelve un valor por defecto.

    Args:
        path: Archivo a leer.
        default: Valor devuelto si falta o está corrupto.

    Returns:
        El contenido del archivo o el valor por defecto.
    """
    if not path.is_file():
        return default
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default
    return payload if isinstance(payload, dict) else default
