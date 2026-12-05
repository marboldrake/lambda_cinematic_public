"""Pruebas del proveedor de Coverr (sin red: sesión simulada)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lib.cover_asset_provider import (
    API_BASE,
    MAX_REQUESTS_PER_HOUR,
    CoverAsset,
    CoverError,
    CoverLimitError,
    CoverProvider,
    RateLimiter,
    _parse_video,
    is_configured,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class FakeResponse:
    """Respuesta mínima compatible con ``requests``."""

    def __init__(self, payload: dict[str, object], status: int = 200, content: bytes = b"mp4") -> None:
        self._payload = payload
        self.status_code = status
        self.content = content
        self.headers = {"content-length": str(len(content))}
        self.text = json.dumps(payload)

    def json(self) -> dict[str, object]:
        return self._payload


class FakeSession:
    """Sesión que devuelve respuestas encoladas y registra cabeceras."""

    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = responses
        self.calls: list[dict[str, object]] = []

    def get(self, url: str, **kwargs: object) -> FakeResponse:
        self.calls.append({"url": url, **kwargs})
        if not self.responses:
            return FakeResponse({}, status=500)
        return self.responses.pop(0)


HIT = {
    "id": "S1YbPl1NfI",
    "title": "Corazón latiendo",
    "description": "Primer plano de un corazón animado",
    "tags": ["heart", "medical"],
    "duration": 9.5,
    "is_vertical": True,
    "aspect_ratio": "9:16",
    "poster": "https://storage.coverr.co/p/x",
    "thumbnail": "https://storage.coverr.co/t/x",
    "urls": {
        "mp4": "https://storage.coverr.co/videos/x",
        "mp4_preview": "https://storage.coverr.co/videos/x/preview",
        "mp4_download": "https://storage.coverr.co/videos/x/download",
    },
}


@pytest.fixture()
def provider(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CoverProvider:
    monkeypatch.setenv("COVER_API_KEY", "test-key")
    session = FakeSession([FakeResponse({"hits": [HIT]})])
    return CoverProvider(
        project_root=tmp_path,
        session=session,
        limiter=RateLimiter(tmp_path / "rate.json"),
    )


def test_is_configured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("COVER_API_KEY", raising=False)
    assert not is_configured()
    monkeypatch.setenv("COVER_API_KEY", "x")
    assert is_configured()


def test_parse_video_maps_urls() -> None:
    asset = _parse_video(HIT)
    assert asset.id == "S1YbPl1NfI"
    assert asset.duration_sec == pytest.approx(9.5)
    assert asset.is_vertical is True
    assert asset.mp4_download.endswith("/download")


def test_search_uses_real_endpoint_and_key_header(provider: CoverProvider) -> None:
    assets = provider.search_assets("latido corazón", vertical_only=True)
    assert len(assets) == 1
    call = provider._session.calls[0]  # type: ignore[attr-defined]
    assert str(call["url"]) == f"{API_BASE}/videos"
    assert call["headers"] == {"x-api-key": "test-key"}
    params = call["params"]
    assert params["query"] == "latido corazón"
    assert "is_vertical:true" in params["filter"]
    assert "is_premium:false" in params["filter"]
    assert params["urls"] == "true"


def test_search_is_cached(provider: CoverProvider) -> None:
    first = provider.search_assets("latido")
    second = provider.search_assets("latido")
    assert [asset.id for asset in first] == [asset.id for asset in second]
    assert len(provider._session.calls) == 1  # type: ignore[attr-defined]


def test_missing_key_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("COVER_API_KEY", raising=False)
    provider = CoverProvider(project_root=tmp_path, session=FakeSession([]))
    with pytest.raises(CoverError, match="COVER_API_KEY"):
        provider.search_assets("corazon")


def test_rate_limit_blocks_after_fifty(tmp_path: Path) -> None:
    limiter = RateLimiter(tmp_path / "rate.json")
    for _ in range(MAX_REQUESTS_PER_HOUR):
        limiter.acquire()
    assert limiter.remaining() == 0
    with pytest.raises(CoverLimitError):
        limiter.acquire()


def test_rate_limit_is_persistent(tmp_path: Path) -> None:
    path = tmp_path / "rate.json"
    limiter = RateLimiter(path)
    limiter.acquire()
    limiter.acquire()
    assert RateLimiter(path).used() == 2


def test_retry_on_429(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("COVER_API_KEY", "k")
    monkeypatch.setattr("lib.cover_asset_provider.RETRY_BASE_SEC", 0.0)
    session = FakeSession([FakeResponse({}, status=429), FakeResponse({"hits": [HIT]})])
    provider = CoverProvider(project_root=tmp_path, session=session, limiter=RateLimiter(tmp_path / "r.json"))
    assets = provider.search_assets("corazon")
    assert assets and len(session.calls) == 2


def test_server_error_raises_after_retries(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("COVER_API_KEY", "k")
    monkeypatch.setattr("lib.cover_asset_provider.RETRY_BASE_SEC", 0.0)
    session = FakeSession([FakeResponse({}, status=500) for _ in range(3)])
    provider = CoverProvider(project_root=tmp_path, session=session, limiter=RateLimiter(tmp_path / "r.json"))
    with pytest.raises(CoverError):
        provider.search_assets("corazon")


def test_details_are_cached(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COVER_API_KEY", "k")
    session = FakeSession([FakeResponse(HIT)])
    provider = CoverProvider(project_root=tmp_path, session=session, limiter=RateLimiter(tmp_path / "r.json"))
    first = provider.get_asset_details("S1YbPl1NfI")
    calls = len(session.calls)
    second = provider.get_asset_details("S1YbPl1NfI")
    assert first.id == second.id
    assert len(session.calls) == calls


def test_download_caches_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COVER_API_KEY", "k")
    session = FakeSession([FakeResponse({}, content=b"0123456789")])
    provider = CoverProvider(project_root=tmp_path, session=session, limiter=RateLimiter(tmp_path / "r.json"))
    asset = CoverAsset(id="abc", title="t", mp4_download="https://x/download")
    path = provider.download_asset(asset)
    assert path.is_file() and path.read_bytes() == b"0123456789"
    again = provider.download_asset(asset)
    assert again == path
    assert len(session.calls) == 1


def test_download_without_url_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COVER_API_KEY", "k")
    provider = CoverProvider(project_root=tmp_path, session=FakeSession([]), limiter=RateLimiter(tmp_path / "r.json"))
    with pytest.raises(CoverError):
        provider.download_asset(CoverAsset(id="x", title="t"))


def test_check_api_limit(provider: CoverProvider) -> None:
    provider.search_assets("corazon")
    summary = provider.check_api_limit()
    assert summary["limit"] == MAX_REQUESTS_PER_HOUR
    assert summary["used"] >= 1
    assert summary["remaining"] == summary["limit"] - summary["used"]


def test_key_never_written_to_disk(provider: CoverProvider) -> None:
    provider.search_assets("corazon")
    for path in Path(provider.root).rglob("*"):
        if path.is_file():
            assert b"test-key" not in path.read_bytes(), path
