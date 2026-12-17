"""Rebuild assets/demo-clip.mp4: a made-up 72 s sample talk, no real person in it.

    uv run --project render python scripts/make_demo_clip.py [--out assets/demo-clip.mp4]

Picture: a drawn mock call (a slide on the left, a plain speaker tile on the right, a
progress dot that moves so frames differ). Sound: a soft two-note tone, silent in the
pauses between sentences so the bot's pause finder (bot/clipbot/silence.py) has
something to snap to. Captions: an invented talk about a balcony garden, embedded as a
mov_text track in Google Meet's style ("(Speaker)" on its own line, 4 s cues), spoken by
the made-up "Pat Sample". The tests lean on this layout: the cue times, where each
sentence starts and ends, the pauses, the speaker tile at (1440, 270, 480, 270) and the
slide at (0, 0, 1440, 810). Change those and update the tests with it.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SECONDS = 72
WIDTH, HEIGHT, FPS = 1920, 1080, 24
SPEAKER = "Pat Sample"

# One line per 4 s cue, as Meet writes them: sentences run across cue edges.
LINES = [
    "Okay, this is a",
    "sample. Let's see how this plays. Here is my",
    "little uh let's see if this loads. No. No. Oh. Oh, here's my",
    "little garden. Um I'm just trying to see what",
    "colour that this this uh fence comes out in. And then",
    "can we plant tomatoes along the fence? Can we turn this into",
    "like we had like a little orchard? Look at my boots. My boots are all caked",
    "up. I should clean them more often. Uh, but you know, that's enough",
    "detail. I don't think that needs to go in the notes. Uh, what",
    "else? Uh, yeah, I'm really questioning whether the rooftop idea",
    "for a herb garden is going to work. This might be a",
    "giant soggy mess cuz like I don't know how we're going to get our",
    "hoses to reach that far. I also",
    "don't even know how to decide what is",
    "good for a harvest for a small garden. So,",
    "that will be interesting. Um, yeah. Well,",
    "with that, let's uh let's stop recording and see what shape this comes out",
    "in.",
]

# Pauses (start, end) in seconds where the tone is silent: between sentences and at the ends.
PAUSES = [
    (0.00, 2.16), (5.48, 6.68), (8.11, 8.86), (12.57, 13.92), (16.77, 17.46), (22.01, 22.65),
    (25.79, 26.48), (29.31, 30.06), (31.41, 31.70), (33.57, 34.52), (42.78, 43.42), (44.27, 44.89),
    (48.38, 48.73), (49.44, 50.48), (51.33, 51.86), (52.93, 53.95), (56.11, 56.39), (57.40, 58.19),
    (61.08, 61.87), (62.58, 62.87), (63.44, 63.85), (64.86, 65.08), (67.33, 67.57), (68.11, 72.00),
]

SLIDE = (0, 0, 1440, 810)
TILE = (1440, 270, 480, 270)


def srt() -> str:
    def stamp(s: int) -> str:
        return f"00:{s // 60:02d}:{s % 60:02d},000"

    return "".join(f"{n}\n{stamp(4 * (n - 1))} --> {stamp(4 * n)}\n({SPEAKER})\n{line}\n\n"
                   for n, line in enumerate(LINES, 1))


def font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1 has one fixed size
        return ImageFont.load_default()


def background(path: Path) -> None:
    """The still part of every frame."""
    image = Image.new("RGB", (WIDTH, HEIGHT), (30, 38, 51))
    draw = ImageDraw.Draw(image)
    x, y, w, h = SLIDE
    draw.rectangle((x, y, x + w - 1, y + h - 1), fill=(214, 228, 236))
    draw.rectangle((80, 120, 1360, 136), fill=(64, 120, 92))
    draw.text((80, 170), "Balcony garden plan", font=font(72), fill=(28, 44, 38))
    for i, (label, colour) in enumerate((("Tomatoes", (196, 72, 58)), ("Herbs", (92, 150, 82)),
                                         ("Hoses", (70, 110, 170)))):
        top = 300 + 120 * i
        draw.rectangle((120, top, 200, top + 80), fill=colour)
        draw.text((240, top + 14), label, font=font(48), fill=(40, 48, 56))
    draw.rectangle((80, 740, 1360, 752), fill=(160, 176, 188))
    x, y, w, h = TILE
    draw.rectangle((x, y, x + w - 1, y + h - 1), fill=(224, 122, 58))
    draw.ellipse((x + 190, y + 40, x + 290, y + 140), fill=(120, 60, 30))
    draw.rectangle((x + 150, y + 160, x + 330, y + 270 - 1), fill=(120, 60, 30))
    draw.text((x + 16, y + 226), SPEAKER, font=font(28), fill=(255, 255, 255))
    draw.text((40, 900), "Made-up sample recording for tests and demos", font=font(40), fill=(150, 162, 178))
    image.save(path)


def tone() -> str:
    """aevalsrc expression: a soft chord that wobbles like speech, silent in PAUSES."""
    quiet = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in PAUSES)
    return f"0.2*(sin(2*PI*220*t)+0.6*sin(2*PI*330*t))*(0.75+0.25*sin(2*PI*4*t))*not({quiet})"


def build(out: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        sys.exit("ffmpeg not found on PATH")
    with tempfile.TemporaryDirectory(prefix="veb-demo-clip-") as tmp:
        still, captions = Path(tmp) / "still.png", Path(tmp) / "captions.srt"
        background(still)
        captions.write_text(srt(), encoding="utf-8")
        dot = "x='80+t/72*1260':y=726"
        subprocess.run([
            ffmpeg, "-nostdin", "-v", "error", "-y",
            "-loop", "1", "-framerate", str(FPS), "-t", str(SECONDS), "-i", str(still),
            "-f", "lavfi", "-t", str(SECONDS), "-i", f"color=c=0x2f6f8f:s=40x40:r={FPS}",
            "-f", "lavfi", "-t", str(SECONDS), "-i", f"aevalsrc='{tone()}':s=48000:c=stereo",
            "-i", str(captions),
            "-filter_complex", f"[0:v][1:v]overlay={dot}:shortest=1,format=yuv420p[v]",
            "-map", "[v]", "-map", "2:a", "-map", "3:s",
            "-c:v", "libx264", "-profile:v", "high", "-preset", "medium", "-crf", "23", "-r", str(FPS),
            "-c:a", "aac", "-b:a", "128k", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng",
            "-map_metadata", "-1", "-movflags", "+faststart", "-t", str(SECONDS), str(out),
        ], check=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "assets" / "demo-clip.mp4")
    args = parser.parse_args(argv)
    build(args.out)
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
