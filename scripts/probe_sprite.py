"""Sonda: verifica que el sprite 2.5D se dibuja de verdad en la escena."""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(r"C:\Users\arafa\Documents\lambda_cinematic_public")
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "lib"))

from lib.procedural_assets import generate_asset  # noqa: E402
from src.asset_catalog import load_catalog  # noqa: E402
from src.models import VideoScript  # noqa: E402
from src.renderer import (  # noqa: E402
    BROWSER_ARGS,
    _open_page,
    _scene_payload,
    start_static_server,
)

OUT = REPO / "output" / "check_sprite.png"


def main() -> int:
    payload_source = json.loads((REPO / "tests" / "fixtures" / "script_01.json").read_text(encoding="utf-8"))
    script = VideoScript.model_validate(payload_source)
    scene = script.scenes[0]
    catalog = load_catalog()

    record = generate_asset("pulse", REPO / "output" / "video_probe" / "animations", frames=24, size=256)
    sheet = Path(record.sheet_path).resolve()
    animation = {
        "url": "/" + sheet.relative_to(REPO).as_posix(),
        "frames": record.frames,
        "fps": record.fps,
        "start_sec": 0.0,
        "anchor": "left",
        "animation": record.animation,
    }

    from playwright.sync_api import sync_playwright

    server, base_url = start_static_server(REPO)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(args=list(BROWSER_ARGS))
            page = _open_page(browser, base_url, 1080, 1920)
            try:
                payload = _scene_payload(
                    scene,
                    1080,
                    1920,
                    character_id=script.character,
                    root=REPO,
                    catalog=catalog,
                    visual_profile="medium",
                    animation=animation,
                )
                page.evaluate("(payload) => window.__initScene(payload)", payload)
                page.wait_for_function("window.__sceneReady === true", timeout=60000)
                page.evaluate("(t) => window.__renderFrame(t)", 1.2)
                page.screenshot(path=str(OUT), type="png")
                print("report:", page.evaluate("() => window.__assetReport"))
                print("guardado", OUT)
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
