"""Sonda del escenario: captura un frame por perfil sin producir un vídeo.

Sirve para comparar LOW/MEDIUM/HIGH rápido cuando se ajusta el motor visual.
Escribe ``output/probe_<perfil>.png`` y ``output/probe_report.json``.

Uso:
    python scripts/probe_stage.py            # los tres perfiles
    python scripts/probe_stage.py low        # solo uno
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.asset_catalog import load_catalog  # noqa: E402
from src.models import VideoScript  # noqa: E402
from src.renderer import (  # noqa: E402
    BROWSER_ARGS,
    _open_page,
    _scene_payload,
    start_static_server,
)

OUTPUT = PROJECT_ROOT / "output"


def main(argv: list[str]) -> int:
    """Captura un frame por perfil.

    Args:
        argv: Nombres de perfil a probar (vacío = los tres).

    Returns:
        ``0`` si todas las capturas salieron bien.
    """
    profiles = argv or ["low", "medium", "high"]
    payload_source = json.loads(
        (PROJECT_ROOT / "tests" / "fixtures" / "script_01.json").read_text(encoding="utf-8")
    )
    script = VideoScript.model_validate(payload_source)
    scene_index = int(os.environ.get("PROBE_SCENE", "1"))
    scene = script.scenes[min(scene_index, len(script.scenes) - 1)]
    print("escena", scene.id, scene.background_asset)
    catalog = load_catalog()
    OUTPUT.mkdir(parents=True, exist_ok=True)

    from playwright.sync_api import sync_playwright

    server, base_url = start_static_server(PROJECT_ROOT)
    report: dict[str, object] = {}
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(args=list(BROWSER_ARGS))
            page = _open_page(browser, base_url, 1080, 1920)
            try:
                for profile in profiles:
                    payload = _scene_payload(
                        scene,
                        1080,
                        1920,
                        character_id=script.character,
                        root=PROJECT_ROOT,
                        catalog=catalog,
                        visual_profile=profile,
                    )
                    started = time.monotonic()
                    page.evaluate("(payload) => window.__initScene(payload)", payload)
                    page.wait_for_function("window.__sceneReady === true", timeout=60000)
                    init_sec = time.monotonic() - started
                    page.evaluate("(t) => window.__renderFrame(t)", 1.0)
                    target = OUTPUT / f"probe_{profile}.png"
                    page.screenshot(path=str(target), type="png")
                    assets = page.evaluate("() => window.__assetReport")
                    report[profile] = {
                        "init_sec": round(init_sec, 2),
                        "assets": assets,
                        "file": str(target.relative_to(PROJECT_ROOT)),
                    }
                    print(profile, assets, f"init {init_sec:.2f}s")
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()

    (OUTPUT / "probe_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
