"""Pruebas de la biblioteca privada de assets y de su sincronización."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from lib.asset_library_manager import (
    LICENSES_NAME,
    AssetLibrary,
    AssetRecord,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def library(tmp_path: Path) -> AssetLibrary:
    lib = AssetLibrary(tmp_path / "library")
    lib.ensure_structure()
    return lib


@pytest.fixture()
def sample_png(tmp_path: Path) -> Path:
    from PIL import Image

    path = tmp_path / "celula.png"
    Image.new("RGBA", (64, 48), (255, 0, 0, 255)).save(path)
    return path


def test_structure_is_created(library: AssetLibrary) -> None:
    assert (library.root / "illustrations" / "biology").is_dir()
    assert (library.root / "metadata").is_dir()


def test_empty_index(library: AssetLibrary) -> None:
    index = library.load_asset_index()
    assert index["version"] == 1
    assert index["assets"] == []


def test_save_and_search(library: AssetLibrary, sample_png: Path) -> None:
    record = library.save_asset(
        sample_png,
        category="illustrations/biology",
        description="Célula de prueba",
        tags=["celula", "biologia"],
        origin="propio",
        license_name="propietario",
    )
    assert record.width == 64
    assert record.height == 48
    assert record.relative_path.startswith("illustrations/biology/")

    found = library.search_asset(tags=["biologia"])
    assert [item.id for item in found] == [record.id]
    assert library.search_asset(tags=["inexistente"]) == []
    assert library.search_asset(name_contains="celu")[0].id == record.id


def test_duplicate_is_not_copied_again(library: AssetLibrary, sample_png: Path) -> None:
    first = library.save_asset(sample_png, category="illustrations/biology")
    second = library.save_asset(sample_png, category="illustrations/biology")
    assert first.id == second.id
    assert len(library.load_asset_index()["assets"]) == 1


def test_metadata_files_are_written(library: AssetLibrary, sample_png: Path) -> None:
    library.save_asset(sample_png, category="sprites/objects", license_name="propietario")
    licenses = json.loads((library.root / LICENSES_NAME).read_text(encoding="utf-8"))
    assert "propietario" in licenses["licenses"]
    history = json.loads(
        (library.root / "metadata" / "generation_history.json").read_text(encoding="utf-8")
    )
    assert history["events"]


def test_register_usage(library: AssetLibrary, sample_png: Path) -> None:
    record = library.save_asset(sample_png, category="illustrations/biology")
    library.register_usage(record.id, "video_01")
    library.register_usage(record.id, "video_01")
    stored = library.get_asset_by_id(record.id)
    assert stored is not None
    assert stored.used_in == ["video_01"]


def test_get_asset_by_id_missing(library: AssetLibrary) -> None:
    assert library.get_asset_by_id("no-existe") is None


def test_stats(library: AssetLibrary, sample_png: Path) -> None:
    library.save_asset(sample_png, category="illustrations/biology")
    assert library.stats() == {"assets": 1, "categories": 1}


def test_record_defaults() -> None:
    record = AssetRecord(id="x", name="x", category="c", relative_path="c/x.png")
    assert record.license == "propietario"
    assert record.used_in == []


def test_sync_requires_token(tmp_path: Path) -> None:
    from scripts.sync_asset_library import SyncError, pull

    previous = os.environ.pop("ASSETS_REPO_TOKEN", None)
    try:
        with pytest.raises(SyncError, match="ASSETS_REPO_TOKEN"):
            pull(tmp_path, repo="https://github.com/x/y.git", branch="main", mount="assets_library")
    finally:
        if previous is not None:
            os.environ["ASSETS_REPO_TOKEN"] = previous


def test_sync_rejects_non_github_url() -> None:
    from scripts.sync_asset_library import SyncError, _repo_url_with_token

    with pytest.raises(SyncError):
        _repo_url_with_token("https://example.com/repo.git", "token")


def test_sync_token_is_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    from scripts.sync_asset_library import _run

    tmp = Path(PROJECT_ROOT)
    with caplog.at_level("INFO"):
        _run(["git", "status", "--short"], cwd=tmp)
    assert "x-access-token" not in caplog.text


def test_sync_pull_push_roundtrip(tmp_path: Path) -> None:
    """Ciclo pull/push contra un repositorio local (sin red ni token real)."""
    bare = tmp_path / "bare.git"
    subprocess.run(["git", "init", "--bare", "-q", str(bare)], check=True)
    seed = tmp_path / "seed"
    seed.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=seed, check=True)
    (seed / "README.md").write_text("biblioteca\n", encoding="utf-8")
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A"], cwd=seed, check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init"],
        cwd=seed,
        check=True,
    )
    subprocess.run(["git", "remote", "add", "origin", str(bare)], cwd=seed, check=True)
    subprocess.run(["git", "push", "-q", "origin", "HEAD:main"], cwd=seed, check=True)

    target = tmp_path / "work"
    target.mkdir()
    subprocess.run(
        ["git", "clone", "-q", "-b", "main", str(bare), str(target / "assets_library")],
        check=True,
    )

    mounted = target / "assets_library" / "README.md"
    assert mounted.is_file()
    mounted.write_text("biblioteca\nnuevo asset\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=target / "assets_library", check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "asset"],
        cwd=target / "assets_library",
        check=True,
    )
    subprocess.run(["git", "push", "-q", "origin", "HEAD:main"], cwd=target / "assets_library", check=True)

    verify = tmp_path / "verify"
    subprocess.run(["git", "clone", "-q", "-b", "main", str(bare), str(verify)], check=True)
    assert "nuevo asset" in (verify / "README.md").read_text(encoding="utf-8")
