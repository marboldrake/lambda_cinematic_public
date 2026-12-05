"""Fixtures compartidas de los tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture()
def valid_script_payload() -> dict[str, object]:
    """Payload válido mínimo de un guion (5 escenas, una por plantilla)."""
    return {
        "title": "Prueba de validación",
        "description": "Descripción de prueba con hashtags #test #pipeline",
        "hook": "Esto es un gancho",
        "character": "abogado",
        "scenes": [
            {
                "id": 1,
                "template": "hook",
                "duration_sec": 3.0,
                "narration": "Esto es un gancho.",
                "character_emotion": "surprised",
                "character_pose": "sorprendido",
                "camera_move": "dolly_in",
                "background_variant": "gradient",
                "background_asset": "nature/nature_1",
                "overlays": [],
                "sfx_cues": [
                    {
                        "asset": "extras/mixkit_air_woosh_1489",
                        "at_sec": 0.3,
                        "duration_sec": 1.0,
                        "gain": 0.8,
                    }
                ],
            },
            {
                "id": 2,
                "template": "context",
                "duration_sec": 4.0,
                "narration": "Esto sitúa la historia.",
                "character_emotion": "neutral",
                "character_pose": "explicativo",
                "camera_move": "pan_left",
                "background_variant": "grid",
                "background_asset": "nature/nature_2",
                "overlays": [],
                "sfx_cues": [],
            },
            {
                "id": 3,
                "template": "development",
                "duration_sec": 4.0,
                "narration": "Esto desarrolla la historia.",
                "character_emotion": "thinking",
                "character_pose": "pensativo",
                "camera_move": "pan_right",
                "background_variant": "grid",
                "background_asset": "nature/nature_3",
                "overlays": [],
                "sfx_cues": [],
            },
            {
                "id": 4,
                "template": "climax",
                "duration_sec": 4.0,
                "narration": "Esto es el clímax.",
                "character_emotion": "angry",
                "character_pose": "indicando",
                "camera_move": "shake",
                "background_variant": "particles",
                "background_asset": "nature/nature_4",
                "overlays": [],
                "sfx_cues": [
                    {
                        "asset": "extras/mixkit_movie_trailer_epic_impact_2908",
                        "at_sec": 0.5,
                        "gain": 0.9,
                    }
                ],
            },
            {
                "id": 5,
                "template": "close",
                "duration_sec": 3.0,
                "narration": "Esto cierra el vídeo.",
                "character_emotion": "happy",
                "character_pose": "feliz",
                "camera_move": "zoom_out",
                "background_variant": "cityscape",
                "background_asset": "nature/nature_5",
                "overlays": [],
                "sfx_cues": [],
            },
        ],
        "music": {
            "genre": "cinematic",
            "emotion": "tensión de prueba",
            "atmosphere": "oscura",
            "bpm": 92,
            "key_root": "D",
            "scale": "minor",
            "progression": [0, 5, 3, 4],
            "percussion": "cinematic",
            "bass_style": "sub",
            "lead": "bell",
            "pad": "dark",
            "impact_positions": [0.7],
            "phase_energy": {
                "hook": 0.5,
                "context": 0.4,
                "development": 0.6,
                "climax": 0.9,
                "close": 0.3,
            },
            "ending": "resolve",
            "variation_seed": 5,
        },
        "publish_at_utc": "2099-01-15T18:30:00Z",
        "ideal_publish_time_utc": "18:30 UTC",
        "ideal_publish_time_canarias": "18:30 (Canarias)",
    }
