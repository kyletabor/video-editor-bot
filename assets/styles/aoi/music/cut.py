"""Cut "Night Driving" (night-driving.mp3 beside this file) into the aoi style's cue blocks.

    uv run --python 3.12 --with numpy --with soundfile python assets/styles/aoi/music/cut.py

Needs ffmpeg. The recording runs at a steady 95 BPM, so one grid finds every bar. Blocks next to
each other in the song overlap by XFADE with fades that add up to 1, so the bars played in order
are the song itself, unspliced. Sections (bar 0 is where the drums come in, at 8.88 s):

    pickup        the last two beats before bar 0
    riff-1..8     bars 0 to 7: the Am, Am, F, F loop, twice
    hold          bar 40: the song's final hit and the chord that rings after it
    outro         bar 39 (F, one bar) into that same final hit: the song's own ending
"""

import io
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent
RATE = 48000
BAR = 4 * 60 / 95
START = 8.875  # bar 0, 10 ms ahead of the kick so its attack is whole
XFADE = 0.008
GAIN = 10 ** (-2 / 20)  # 2 dB of room where two blocks overlap


def block(song, start, seconds, fade_out=XFADE):
    """`seconds` of the song from `start`; `fade_out` is added after them when it is the crossfade."""
    total = seconds + XFADE if fade_out == XFADE else seconds
    first, count = round(start * RATE), round(total * RATE)
    out = song[first:first + count] * GAIN
    n = round(XFADE * RATE)
    out[:n] *= np.linspace(0, 1, n, endpoint=False)[:, None]
    n = round(fade_out * RATE)
    curve = np.linspace(1, 0, n, endpoint=False)
    out[-n:] *= (curve if fade_out == XFADE else np.sin(curve * np.pi / 2) ** 2)[:, None]
    return out


def main():
    wav = subprocess.run(["ffmpeg", "-v", "error", "-i", str(HERE / "night-driving.mp3"), "-ar", str(RATE),
                          "-ac", "2", "-c:a", "pcm_f32le", "-f", "wav", "-"], check=True, capture_output=True).stdout
    song, rate = sf.read(io.BytesIO(wav), dtype="float64")
    assert rate == RATE
    blocks = {"pickup": block(song, START - BAR / 2, BAR / 2)}
    for i in range(8):
        blocks[f"riff-{i + 1}"] = block(song, START + i * BAR, BAR)
    blocks["hold"] = block(song, START + 40 * BAR, 6.0, fade_out=3.0)
    blocks["outro"] = block(song, START + 39 * BAR, 8.5, fade_out=3.5)
    for name, data in blocks.items():
        sf.write(HERE / f"{name}.flac", data, RATE, subtype="PCM_16")
        print(f"{name:8} {len(data) / RATE:.3f} s  peak {20 * np.log10(np.abs(data).max()):.1f} dB")


if __name__ == "__main__":
    main()
