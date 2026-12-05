"""Sonda de voz: mide la frecuencia fundamental media de varios candidatos."""

from __future__ import annotations

import asyncio
import subprocess
import wave
from pathlib import Path

import edge_tts
import numpy as np

TEXT = (
    "Si el Sol se apagara ahora mismo, nadie lo sabria hasta ocho minutos "
    "despues. Eso es lo que ocurriria en las primeras horas."
)
OUT = Path("output/voice_probe")
OUT.mkdir(parents=True, exist_ok=True)


async def synth(voice: str, pitch: str | None) -> Path:
    """Sintetiza la frase de prueba con una voz y devuelve el WAV mono."""
    tag = pitch if pitch else "base"
    mp3 = OUT / f"{voice}_{tag}.mp3"
    communicate = edge_tts.Communicate(
        TEXT, voice, rate="+0%", pitch=pitch or "+0Hz", boundary="WordBoundary"
    )
    await communicate.save(str(mp3))
    wav = mp3.with_suffix(".wav")
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(mp3),
         "-ac", "1", "-ar", "16000", str(wav)],
        check=True,
    )
    return wav


def median_f0(path: Path) -> float:
    """Estima la mediana de F0 por autocorrelación."""
    with wave.open(str(path), "rb") as handle:
        rate = handle.getframerate()
        data = np.frombuffer(handle.readframes(handle.getnframes()), dtype="<i2")
    signal = data.astype(np.float32) / 32768
    frame, hop = 1024, 256
    values: list[float] = []
    for start in range(0, len(signal) - frame, hop):
        segment = signal[start : start + frame]
        if np.max(np.abs(segment)) < 0.02:
            continue
        segment = segment - segment.mean()
        corr = np.correlate(segment, segment, "full")[frame - 1 :]
        corr = corr / (corr[0] + 1e-9)
        low, high = int(rate / 400), int(rate / 70)
        window = corr[low:high]
        if window.size == 0:
            continue
        peak = low + int(np.argmax(window))
        if corr[peak] > 0.3:
            values.append(rate / peak)
    return float(np.median(values)) if values else 0.0


async def main() -> None:
    """Mide los candidatos y las variantes de tono."""
    voices = [
        "es-ES-AlvaroNeural",
        "es-MX-JorgeNeural",
        "es-US-AlonsoNeural",
        "es-CO-GonzaloNeural",
        "es-GQ-JavierNeural",
        "es-PE-AlexNeural",
    ]
    for voice in voices:
        wav = await synth(voice, None)
        print(f"{voice:28s} F0 mediana {median_f0(wav):6.1f} Hz")

    for pitch in ("-8Hz", "-15Hz", "-25Hz"):
        wav = await synth("es-ES-AlvaroNeural", pitch)
        print(f"Alvaro pitch {pitch:8s} F0 mediana {median_f0(wav):6.1f} Hz")

    wav = await synth("es-CO-GonzaloNeural", "-12Hz")
    print(f"Gonzalo pitch -12Hz       F0 mediana {median_f0(wav):6.1f} Hz")


if __name__ == "__main__":
    asyncio.run(main())
