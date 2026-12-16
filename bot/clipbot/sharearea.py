"""How much of the shared screen a mask hides.

The 40% rule (docs/redaction.md) used to compare the boxes with the whole video
frame. In a Meet recording the shared screen is only part of that frame: on Talk #3
it was 45%, so a mask over nearly all of Jeff's app stayed under 40% and passed
(Kyle, 2026-12-16: "90% of his screen is masked"). Here the shared screen is found
in the picture, and everything is measured against it.

Finding it: while someone shares, Meet puts the screen in the left three quarters of
the frame and the speaker's tile in the middle of a right column that is otherwise
black. The shared screen is the lit part of the left side (Meet letterboxes it with
near-black). No such column means no share, and the whole frame counts.

Two uses:

- `share_areas`: where the shared screen is over time. `redact.run` gives it to
  `large_blurs`, which refuses a mask over 40% of it.
- `compare` (`clipbot check-coverage`): a masked copy or a finished cut against the
  original, every 2 s. It sees what is hidden whatever did the hiding, so it also
  catches masks drawn outside this tool. Plain areas under a mask (white on white)
  do not change, so small gaps inside a hidden patch are filled; a lone large blank
  area is not counted. Take the numbers as close estimates.
"""

from __future__ import annotations

import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

GRID = (160, 90)  # cells the picture is measured in: 12 px each on a 1080p recording
EVERY = 2.0  # seconds between the frames compared
SIDE = 3 / 4  # the speaker column starts here
COLUMN_BLACK = 8  # mean brightness of the column above and below the tile during a share
SURROUND = 24  # Meet's letterbox around a shared screen is 0 or 17; anything brighter is the screen
LIT_SHARE = 0.02  # a row or column belongs to the screen when this much of it is lit
CHANGED = 6  # mean difference in a cell (0-255): above re-encoding noise, below a blurred line of text
GAP = 2  # cells: plain gaps this wide on each side inside a hidden patch count as hidden
MIN_SECONDS = 4.0  # shorter than this is a page switch caught between two frames, not a mask

Box = tuple[int, int, int, int]


def share_box(gray: bytes, cols: int = GRID[0], rows: int = GRID[1]) -> Box | None:
    """The shared screen in one small grey frame, in cells (x, y, w, h); None without a share."""
    side = int(cols * SIDE) + 2  # past the edge, where scaling mixes the screen into the column
    top, bottom = range(0, rows // 3), range(rows - rows // 3, rows)
    for band in (top, bottom):
        cells = [gray[y * cols + x] for y in band for x in range(side, cols)]
        if sum(cells) / len(cells) >= COLUMN_BLACK:
            return None
    left = int(cols * SIDE)
    lit = [[gray[y * cols + x] > SURROUND for x in range(left)] for y in range(rows)]
    ys = [y for y in range(rows) if sum(lit[y]) > LIT_SHARE * left]
    xs = [x for x in range(left) if sum(row[x] for row in lit) > LIT_SHARE * rows]
    if not ys or not xs:
        return None
    return (xs[0], ys[0], xs[-1] - xs[0] + 1, ys[-1] - ys[0] + 1)


def _frames(args: list[str], size: int) -> Iterator[bytes]:
    """Raw frames of `size` bytes from an ffmpeg command. An ffmpeg error is an error here:
    a check that stopped half way must not read as a pass."""
    try:
        proc = subprocess.Popen(["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", *args, "-f", "rawvideo", "-"],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError as e:
        raise RuntimeError("ffmpeg not found on PATH") from e
    finished = False
    try:
        while len(data := proc.stdout.read(size)) == size:
            yield data
        finished = True
    finally:
        if not finished:
            proc.kill()
        err = proc.stderr.read().decode(errors="replace").strip()
        proc.stdout.close()
        proc.stderr.close()
        code = proc.wait()
    if code:
        raise RuntimeError(f"coverage: ffmpeg failed: {(err.splitlines() or ['no output'])[-1]}")


def _small(every: float) -> str:
    return f"fps={1 / every:.6f}:round=near,scale={GRID[0]}:{GRID[1]}:flags=area,format=gray"


def share_areas(source: str | Path, width: int, height: int, *, every: float = EVERY,
                start: float = 0.0, end: float | None = None) -> list[tuple[float, float, Box | None]]:
    """(start, end, box in source pixels or None) covering [start, end] of `source`, neighbours
    with the same box joined. A box is the shared screen; None means nobody is sharing."""
    cut = ["-ss", f"{start:.3f}"] + (["-t", f"{end - start + every:.3f}"] if end is not None else [])
    cols, rows = GRID
    out: list[tuple[float, float, Box | None]] = []
    for k, gray in enumerate(_frames([*cut, "-i", str(source), "-map", "0:v:0", "-vf", _small(every)], cols * rows)):
        cell = share_box(gray)
        box = None
        if cell:
            x0, y0 = cell[0] * width // cols, cell[1] * height // rows
            x1, y1 = (cell[0] + cell[2]) * width // cols, (cell[1] + cell[3]) * height // rows
            box = (x0, y0, x1 - x0, y1 - y0)
        a, b = start + max(0.0, (k - 0.5) * every), start + (k + 0.5) * every
        if out and out[-1][2] == box:
            out[-1] = (out[-1][0], b, box)
        else:
            out.append((a, b, box))
    if not out:
        raise RuntimeError(f"coverage: no frames read from {source}")
    return out


@dataclass(frozen=True)
class Sample:
    t: float  # seconds in the checked video
    hidden: float  # share of the shared screen (or of the frame, without a share) that is hidden
    sharing: bool


def fill_gaps(cells: list[bool], cols: int, rows: int, gap: int = GAP) -> list[bool]:
    """Morphological closing: grow the marked cells by `gap`, then shrink back. Closes the plain
    paper between hidden lines of text without growing the patch outward."""
    def grow(c: list[bool], w: int, h: int) -> list[bool]:
        for step, n, lines in ((1, w, [y * w for y in range(h)]), (w, h, list(range(w)))):
            new = [False] * len(c)
            for first in lines:
                for i in range(n):
                    if c[first + i * step]:
                        for j in range(max(0, i - gap), min(n, i + gap + 1)):
                            new[first + j * step] = True
            c = new
        return c

    pad = gap + 1  # room to grow at the border, so shrinking does not eat a patch that touches it
    w, h = cols + 2 * pad, rows + 2 * pad
    wide = [False] * (w * h)
    for y in range(rows):
        wide[(y + pad) * w + pad:(y + pad) * w + pad + cols] = cells[y * cols:(y + 1) * cols]
    grown = grow(wide, w, h)
    shrunk = [not v for v in grow([not v for v in grown], w, h)]
    return [shrunk[(y + pad) * w + pad + x] or cells[y * cols + x] for y in range(rows) for x in range(cols)]


def hidden_share(diff: bytes, box: Box | None, cols: int = GRID[0], rows: int = GRID[1]) -> float:
    """Share of `box` (the whole frame when None) whose cells changed between original and copy."""
    x, y, w, h = box or (0, 0, cols, rows)
    cells = [diff[(y + j) * cols + x + i] > CHANGED for j in range(h) for i in range(w)]
    return sum(fill_gaps(cells, w, h)) / len(cells)


def compare(original: str | Path, video: str | Path, *, offset: float = 0.0, every: float = EVERY) -> list[Sample]:
    """What `video` hides of `original`, every `every` seconds. `offset`: the original's time at
    the video's 0:00, for a copy with its start trimmed. The two must run in step: a cut with
    pieces removed is checked through its masked copy, which has the original's timeline."""
    cols, rows = GRID
    n = cols * rows
    # original and copy come from one ffmpeg run, as [small original | small difference] side by side: the
    # difference is taken at full size, where blurred text still differs from sharp text
    graph = (f"[0:v:0]fps={1 / every:.6f}:round=near,format=gbrp,split[o1][o2];"
             f"[1:v:0]fps={1 / every:.6f}:round=near,format=gbrp[c0];[c0][o1]scale2ref[c][o];"
             f"[o][c]blend=all_mode=difference:shortest=1,format=gray,scale={cols}:{rows}:flags=area[d];"
             f"[o2]format=gray,scale={cols}:{rows}:flags=area[s];[s][d]vstack=shortest=1[v]")
    args = ["-ss", f"{offset:.3f}", "-i", str(original), "-i", str(video), "-filter_complex", graph, "-map", "[v]"]
    out = []
    for k, pair in enumerate(_frames(args, 2 * n)):
        box = share_box(pair[:n])
        out.append(Sample(k * every, hidden_share(pair[n:], box), box is not None))
    if not out:
        raise RuntimeError(f"coverage: no frames to compare in {original} and {video}")
    return out


def too_much(samples: list[Sample], share: float, *, every: float = EVERY,
             min_seconds: float = MIN_SECONDS) -> list[tuple[float, float, float]]:
    """(start, end, largest share) of each stretch that hides more than `share` for `min_seconds` or longer."""
    runs: list[list[float]] = []
    for s in samples:
        if s.hidden <= share:
            continue
        if runs and s.t - runs[-1][1] <= every * 1.5:
            runs[-1][1:] = [s.t, max(runs[-1][2], s.hidden)]
        else:
            runs.append([s.t, s.t, s.hidden])
    return [(a, b + every, m) for a, b, m in runs if b + every - a >= min_seconds]
