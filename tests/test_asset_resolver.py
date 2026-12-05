"""Pruebas del resolutor de assets y del esquema de peticiones."""

from __future__ import annotations

from pathlib import Path

import pytest

from lib.asset_request import AssetPosition, AssetRequest, AssetRequestBatch, AssetType
from lib.asset_resolver import MIN_MATCH_SCORE, ResolutionPlan, _score, resolve_requests
from lib.cover_asset_provider import CoverAsset
from src.models import VideoScript

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"


@pytest.fixture()
def script() -> VideoScript:
    import json

    payload = json.loads((FIXTURES / "script_01.json").read_text(encoding="utf-8"))
    return VideoScript.model_validate(payload)


def test_request_validates_and_cleans_keywords() -> None:
    request = AssetRequest(
        id="r1",
        name="Corazón humano",
        description="Ilustración de un corazón latiendo",
        keywords=["Corazon", "corazon", "  latido  "],
        scene_id=2,
        position="right",
        size=0.4,
    )
    assert request.keywords == ["corazon", "latido"]
    assert request.position is AssetPosition.RIGHT
    assert request.type is AssetType.VIDEO


def test_request_rejects_bad_size() -> None:
    with pytest.raises(ValueError):
        AssetRequest(id="r1", name="Corazón", description="Ilustracion valida", scene_id=1, size=2.0)


def test_request_forces_known_animation() -> None:
    request = AssetRequest(
        id="r1",
        name="Corazón",
        description="Ilustracion de corazon",
        scene_id=1,
        animation="explode",
    )
    assert request.animation == "none"


def test_batch_sorts_and_dedupes() -> None:
    batch = AssetRequestBatch(
        requests=[
            AssetRequest(id="b", name="Manzana", description="Manzana cayendo", scene_id=1, priority=2),
            AssetRequest(id="a", name="Manzana", description="Manzana cayendo", scene_id=1, priority=5),
            AssetRequest(id="c", name="Tierra", description="Planeta Tierra girando", scene_id=2, priority=3),
        ]
    )
    assert [item.id for item in batch.requests] == ["a", "c"]
    assert batch.requests[0].priority == 5


def test_score_measures_overlap() -> None:
    assert _score("corazon latido", "Corazón latiendo", ["corazon"]) >= 0.5
    assert _score("corazon", "Heart made of candles", ["heart", "corazon"]) >= 0.9
    assert _score("corazon latido", "Walking around the office", ["office"]) == 0.0


class FakeLibrary:
    """Biblioteca mínima para pruebas."""

    def __init__(self, record: dict[str, object] | None) -> None:
        self.record = record
        self.saved: list[dict[str, object]] = []

    def search_asset(self, query: str) -> dict[str, object] | None:
        return self.record

    def save_asset(self, path: Path, **kwargs: object) -> dict[str, object]:  # noqa: D401
        self.saved.append({"path": str(path), **kwargs})
        return kwargs


class FakeProvider:
    """Proveedor de Coverr simulado."""

    def __init__(self, assets: list[CoverAsset], tmp_path: Path) -> None:
        self.assets = assets
        self.tmp_path = tmp_path
        self.searches = 0

    def search_assets(self, query: str, **_kwargs: object) -> list[CoverAsset]:
        self.searches += 1
        return self.assets

    def download_asset(self, asset: CoverAsset) -> Path:
        target = self.tmp_path / f"{asset.id}.mp4"
        target.write_bytes(b"fake-mp4")
        return target

    def validate_asset(self, path: Path) -> dict[str, object]:
        return {"ok": path.is_file(), "duration_sec": 5.0, "width": 1080, "height": 1920}


def _cover_asset(title: str, tags: list[str]) -> CoverAsset:
    return CoverAsset(
        id="abc123",
        title=title,
        tags=tags,
        duration_sec=6.0,
        mp4_download="https://x/download",
    )


def test_library_has_priority(tmp_path: Path, script: VideoScript) -> None:
    record = {
        "id": "lib-1",
        "name": "Corazón humano",
        "path": str(tmp_path / "corazon.png"),
        "tags": ["corazon", "latido"],
        "license": "propietario",
    }
    (tmp_path / "corazon.png").write_bytes(b"png")
    library = FakeLibrary(record)
    provider = FakeProvider([_cover_asset("Corazón latiendo", ["corazon"])], tmp_path)
    batch = AssetRequestBatch(
        requests=[
            AssetRequest(
                id="r1",
                name="Corazón humano",
                description="Ilustracion de un corazon",
                keywords=["corazon", "latido"],
                scene_id=script.scenes[0].id,
            )
        ]
    )
    plan = resolve_requests(batch, script, library=library, provider=provider, root=tmp_path)
    assert plan.cover_calls == 0
    assert plan.items[0].source == "library"
    assert provider.searches == 0


def test_coverr_used_when_library_misses(tmp_path: Path, script: VideoScript) -> None:
    library = FakeLibrary(None)
    provider = FakeProvider([_cover_asset("Corazón latiendo con luz", ["corazon", "latido"])], tmp_path)
    batch = AssetRequestBatch(
        requests=[
            AssetRequest(
                id="r1",
                name="Corazón latiendo",
                description="Clip de un corazon latiendo",
                keywords=["corazon", "latido"],
                scene_id=script.scenes[0].id,
            )
        ]
    )
    plan = resolve_requests(batch, script, library=library, provider=provider, root=tmp_path)
    assert plan.cover_calls == 1
    assert plan.items[0].source == "coverr"
    assert plan.items[0].usable
    assert library.saved and library.saved[0]["origin"] == "coverr"


def test_coverr_skipped_without_match(tmp_path: Path, script: VideoScript) -> None:
    provider = FakeProvider([_cover_asset("Walking around the office", ["office"])], tmp_path)
    batch = AssetRequestBatch(
        requests=[
            AssetRequest(
                id="r1",
                name="Corazón latiendo",
                description="Clip de un corazon latiendo",
                keywords=["corazon"],
                scene_id=script.scenes[0].id,
            )
        ]
    )
    plan = resolve_requests(batch, script, provider=provider, root=tmp_path)
    assert plan.items[0].source == "none"
    assert plan.skipped == 1


def test_budget_caps_coverr_calls(tmp_path: Path, script: VideoScript) -> None:
    provider = FakeProvider([_cover_asset("Corazón latiendo", ["corazon"])], tmp_path)
    requests = [
        AssetRequest(
            id=f"r{index}",
            name=f"Corazón latiendo {index}",
            description="Clip de un corazon latiendo",
            keywords=["corazon"],
            scene_id=script.scenes[0].id,
        )
        for index in range(4)
    ]
    plan = resolve_requests(
        AssetRequestBatch(requests=requests),
        script,
        provider=provider,
        root=tmp_path,
        max_cover_calls=2,
    )
    assert provider.searches == 2
    assert plan.cover_calls == 2


def test_provider_error_degrades(tmp_path: Path, script: VideoScript) -> None:
    class Broken(FakeProvider):
        def search_assets(self, query: str, **kwargs: object) -> list[CoverAsset]:
            raise RuntimeError("límite alcanzado")

    batch = AssetRequestBatch(
        requests=[
            AssetRequest(
                id="r1",
                name="Corazón",
                description="Clip de un corazon latiendo",
                keywords=["corazon"],
                scene_id=script.scenes[0].id,
            )
        ]
    )
    plan = resolve_requests(batch, script, provider=Broken([], tmp_path), root=tmp_path)
    assert isinstance(plan, ResolutionPlan)
    assert plan.items[0].source == "none"


def test_min_match_threshold_reasonable() -> None:
    assert 0.2 <= MIN_MATCH_SCORE <= 0.6
