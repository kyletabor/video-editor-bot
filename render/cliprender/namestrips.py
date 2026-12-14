"""Contract v1.5 `clips[].name_strips`: TV-style lower thirds (a name and a title).

The look is the Dec 4 2026 pilot that Kyle approved on 2026-12-14 ("the name captions pilot
looked good"): a navy panel at 88 % opacity with a sun-to-orange edge on its left, the name in
the bold face, the title below it in tracked uppercase mono, set in the lower left above the
Google Meet name tag. Every number below is the pilot's, on a 1920x1080 frame; other frame
sizes scale them by `scale`. Change them only with Kyle's sign-off on a new pilot.

Why a picture and not libass like `overlays`: the panel has a gradient edge and tracked mono
type, which ASS cannot draw faithfully, and Homebrew's FFmpeg has no `drawtext`. Each strip is
drawn once with Pillow into a full-frame transparent PNG and laid over the clip with FFmpeg's
`overlay`, faded in and out on its alpha (`strip_graph`).

Times work like overlays (overlays.py): a strip's [start, end) is in source seconds, and it is
shown on exactly the kept frames whose source time falls inside, so trimming never moves a
name onto the wrong face. A strip whose interval two segments both keep gets one run each.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

from PIL import Image, ImageDraw

# The pilot's layout on a 1920x1080 frame (lowerthirds/make_lowerthirds.py, Dec 14 2026).
BASE_WIDTH, BASE_HEIGHT = 1920, 1080
LEFT = 72  # the panel's left edge
BOTTOM_MARGIN = 150  # frame bottom to panel bottom: clears Meet's name tag (y ~1050)
PAD_X, PAD_TOP, GAP, PAD_BOTTOM = 34, 26, 12, 26
EDGE = 8  # the sun-gradient edge's width
NAME_SIZE, TITLE_SIZE = 56, 26
TRACKING = 0.08  # title letter spacing, as a share of its font size
PANEL_ALPHA = 224
FADE = 0.25  # seconds of fade in and out
STRIP_SECONDS = 5.0  # how long the bot holds a strip (TV norm is 4-6 s)
# Frame-edge margin of the `enable` window, in seconds: frames are at least 1/60 s apart.
EDGE_SECONDS = Fraction(1, 2000)
STRIP_FPS = 30  # frame rate of the looped strip picture; the overlay holds its newest frame


@dataclass(frozen=True)
class StripRun:
    """One stretch of consecutive output frames that show strip `index`: the first and last
    frame's output time in seconds."""

    first: Fraction
    last: Fraction
    index: int


def strip_runs(strips, frames):
    """Group, per strip, the consecutive kept frames whose source time is in [start, end).

    `frames` is `overlays.kept_frames`: (source seconds, output seconds) in output order.
    """
    runs = []
    for index, strip in enumerate(strips):
        start, end = Fraction(str(strip["start"])), Fraction(str(strip["end"]))
        current = None
        for source, output in frames:
            if start <= source < end:
                current = [output, output] if current is None else [current[0], output]
            elif current is not None:
                runs.append(StripRun(current[0], current[1], index))
                current = None
        if current is not None:
            runs.append(StripRun(current[0], current[1], index))
    return sorted(runs, key=lambda run: (run.first, run.index))


def scale_for(size):
    """The pilot's numbers scale with the frame; a narrow (vertical) frame scales by width."""
    width, height = size
    return min(width / BASE_WIDTH, height / BASE_HEIGHT)


def _tracked_width(face, text, tracking):
    return sum(face.getlength(c) for c in text) + tracking * max(0, len(text) - 1)


def _draw_tracked(draw, x, y, text, face, fill, tracking):
    for c in text:
        draw.text((x, y), c, font=face, fill=fill, anchor="ls")
        x += face.getlength(c) + tracking


def draw_strip(name, title, size):
    """A full-frame transparent RGBA picture with one strip, at the pilot's place and look.

    Returns (image, (left, top, width, height)) of the panel in pixels.
    """
    # Imported here so a plan without strips never needs the theme's fonts or colours.
    from .themes.aoi import INK, MUTED, NAVY_900, ORANGE, SUN
    from .themes.fonts import font

    width, height = size
    s = scale_for(size)
    left = round(LEFT * s)
    room = width - 2 * left  # the panel never runs off the frame: long text shrinks instead
    fit = 1.0
    for _ in range(8):
        name_face = font("bold", max(8, round(NAME_SIZE * s * fit)))
        title_face = font("mono", max(6, round(TITLE_SIZE * s * fit)))
        tracking = TRACKING * title_face.size
        text = (title or "").strip().upper()
        name_ascent, name_descent = name_face.getmetrics()
        title_ascent, title_descent = title_face.getmetrics()
        panel_w = (
            (EDGE + 2 * PAD_X + 10) * s
            + max(name_face.getlength(name), _tracked_width(title_face, text, tracking))
        )
        if panel_w <= room:
            break
        fit *= room / panel_w
    panel_h = (PAD_TOP + PAD_BOTTOM - 18) * s + name_ascent + name_descent
    if text:  # a strip with no title is the name alone, with the same padding
        panel_h += GAP * s + title_ascent + title_descent
    panel_w, panel_h = int(min(panel_w, room)), int(panel_h)
    top = int(height - BOTTOM_MARGIN * s - panel_h)
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    panel = Image.new("RGBA", (panel_w, panel_h), tuple(NAVY_900) + (PANEL_ALPHA,))
    draw = ImageDraw.Draw(panel)
    edge = max(1, round(EDGE * s))
    for y in range(panel_h):  # the vertical sun-to-orange edge
        k = y / max(1, panel_h - 1)
        colour = tuple(round(SUN[i] + (ORANGE[i] - SUN[i]) * k) for i in range(3))
        draw.line([(0, y), (edge - 1, y)], fill=colour + (255,))
    image.alpha_composite(panel, (left, top))
    draw = ImageDraw.Draw(image)
    x = left + (EDGE + PAD_X) * s
    baseline = top + PAD_TOP * s + name_ascent - 6 * s
    draw.text((x, baseline), name, font=name_face, fill=tuple(INK), anchor="ls")
    if text:
        _draw_tracked(
            draw, x + 2 * s, baseline + name_descent + GAP * s + title_ascent,
            text, title_face, tuple(MUTED), tracking,
        )
    return image, (left, top, panel_w, panel_h)


def seconds_text(value):
    return f"{float(value):.6f}"


def strip_graph(base, inputs, label="video"):
    """Filter-graph text that lays strip pictures over the stream `base` and names it `label`.

    `inputs` holds (input index, StripRun) per strip picture this part shows. Each picture is
    looped for the run's length (`strip_input_args`), faded on its alpha, moved to the run's
    first output time and shown only between the run's first and last frame.
    """
    lines, previous = [], base
    for k, (index, run) in enumerate(inputs):
        length = run.last - run.first
        fade = min(Fraction(FADE), length / 4) if length > 0 else Fraction(0)
        out = label if k == len(inputs) - 1 else f"ns{k}"
        chain = f"[{index}:v]format=rgba"
        if fade > 0:
            chain += (
                f",fade=in:st=0:d={seconds_text(fade)}:alpha=1"
                f",fade=out:st={seconds_text(length - fade)}:d={seconds_text(fade)}:alpha=1"
            )
        chain += f",setpts=PTS-STARTPTS+{seconds_text(run.first)}/TB[nsp{k}]"
        lines.append(chain)
        lines.append(
            f"[{previous}][nsp{k}]overlay=eof_action=pass:format=auto:"
            f"enable='between(t,{seconds_text(run.first - EDGE_SECONDS)},"
            f"{seconds_text(run.last + EDGE_SECONDS)})'[{out}]"
        )
        previous = out
    return ";\n".join(lines)


def strip_input_args(path, run):
    """FFmpeg input options for one strip picture, looped for the run plus one frame."""
    length = run.last - run.first + Fraction(1, STRIP_FPS)
    return ["-loop", "1", "-framerate", str(STRIP_FPS), "-t", seconds_text(length), "-i", path]


def runs_in(runs, start, end):
    """The runs that show at least one frame with an output time in [start, end)."""
    return [run for run in runs if run.first < end and run.last >= start]
