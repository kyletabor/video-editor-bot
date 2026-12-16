"""sharearea.py: finding the shared screen and measuring what a mask hides of it. Every picture here is drawn by the test."""

import json
import subprocess

import pytest

from clipbot import cli
from clipbot import redact as rd
from clipbot import sharearea as sa
from clipbot.redact import Redaction
from test_redact import needs_ffmpeg

COLS, ROWS = sa.GRID


def meet_frame(screen=(0, 19, 120, 51), *, tile=True, surround=17) -> bytes:
    """One small grey frame of a Meet share: near-black surround, a lit screen, a speaker tile in a black column."""
    g = [[surround if x < 120 else 0 for x in range(COLS)] for _ in range(ROWS)]
    x0, y0, w, h = screen
    for y in range(y0, y0 + h):
        for x in range(x0, x0 + w):
            g[y][x] = 200
    if tile:
        for y in range(34, 56):
            for x in range(120, COLS):
                g[y][x] = 120
    return bytes(v for row in g for v in row)


def test_share_box_finds_the_screen_and_not_its_surround():
    assert sa.share_box(meet_frame()) == (0, 19, 120, 51)
    assert sa.share_box(meet_frame((10, 0, 90, 90))) == (10, 0, 90, 90)


def test_share_box_is_none_without_a_share():
    assert sa.share_box(bytes([120]) * (COLS * ROWS)) is None  # one person, full frame
    assert sa.share_box(bytes(COLS * ROWS)) is None  # black


def test_large_blurs_measures_the_shared_screen_not_the_frame():
    """Talk #3: the screen was 1440x608 of 1920x1080, and a mask over most of it was 33% of the frame."""
    area = (0, 236, 1440, 608)
    mask = [Redaction(10, 20, (240, 270, 1180, 570))]
    assert rd.large_blurs(mask, 1920, 1080) == []
    found = rd.large_blurs(mask, 1920, 1080, areas=[(0, 30, area)])
    assert len(found) == 1 and found[0][:2] == (10, 20) and found[0][2] > 0.7


def test_large_blurs_counts_only_what_is_on_the_screen_and_falls_back_to_the_frame():
    outside = [Redaction(0, 10, (0, 860, 1920, 220)), Redaction(0, 10, (1440, 0, 480, 1080))]
    assert rd.large_blurs(outside, 1920, 1080, areas=[(0, 10, (0, 236, 1440, 608))]) == []
    whole = [Redaction(0, 10, (0, 0, 1920, 600))]
    assert rd.large_blurs(whole, 1920, 1080, areas=[(0, 4, None), (4, 10, None)])[0][:2] == (0, 10)


def test_large_blurs_follows_the_screen_when_it_moves():
    areas = [(0, 5, (0, 236, 1440, 608)), (5, 10, (300, 0, 900, 1080))]
    mask = [Redaction(0, 10, (0, 236, 1440, 300))]  # half of the first screen, a quarter of the second
    assert [f[:2] for f in rd.large_blurs(mask, 1920, 1080, areas=areas)] == [(0, 5)]


def test_fill_gaps_closes_lines_of_text_but_not_far_apart_words():
    lines = [y % 4 == 0 for y in range(20) for _ in range(20)]
    assert sum(sa.fill_gaps(lines, 20, 20)) >= 17 * 20
    words = [(x, y) in ((2, 2), (15, 15)) for y in range(20) for x in range(20)]
    assert sum(sa.fill_gaps(words, 20, 20)) == 2


def test_too_much_joins_neighbours_and_drops_a_single_frame():
    s = [sa.Sample(t, h, True) for t, h in [(0, .1), (2, .9), (4, .1), (6, .5), (8, .7), (10, .5), (12, 0)]]
    assert sa.too_much(s, 0.4) == [(6, 12, 0.7)]


def _share_video(path, extra: str = "") -> None:
    """8 s, 1920x1080: a shared screen full of fine detail at left, a speaker tile at right; `extra` filters on top."""
    graph = ("[1:v]scale=1440:608:flags=neighbor[s];[0:v][s]overlay=0:236[a];[a][2:v]overlay=1440:404"
             f"{extra},format=yuv420p[v]")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=black:s=1920x1080:r=12:d=8",
                    "-f", "lavfi", "-i", "testsrc2=s=360x152:r=12:d=8", "-f", "lavfi", "-i", "color=gray:s=480x270:r=12:d=8",
                    "-filter_complex", graph, "-map", "[v]", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12",
                    str(path)], check=True)


@needs_ffmpeg
def test_compare_and_cli_see_a_mask_that_is_under_40_percent_of_the_frame(tmp_path, capsys):
    original, masked = tmp_path / "talk.mp4", tmp_path / "masked.mp4"
    _share_video(original)
    _share_video(masked, ",drawbox=x=200:y=260:w=1200:h=560:color=white:t=fill:enable='gte(t,3)'")
    samples = sa.compare(original, masked)
    assert [s.sharing for s in samples] == [True] * len(samples)
    assert samples[0].hidden < 0.05 and samples[-1].hidden > 0.6
    assert cli.main(["check-coverage", "--original", str(original), "--video", str(masked)]) == 1
    assert "hidden" in capsys.readouterr().out
    assert cli.main(["check-coverage", "--original", str(original), "--video", str(original)]) == 0


@needs_ffmpeg
def test_compare_takes_a_trimmed_start(tmp_path):
    original, cut = tmp_path / "talk.mp4", tmp_path / "cut.mp4"
    _share_video(original)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(original), "-ss", "2", "-c:v", "libx264", "-preset",
                    "ultrafast", "-crf", "12", str(cut)], check=True)
    assert max(s.hidden for s in sa.compare(original, cut, offset=2.0)) < 0.1


@needs_ffmpeg
def test_compare_fails_closed_on_a_file_it_cannot_read(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    with pytest.raises(RuntimeError, match="coverage"):
        sa.compare(bad, bad)


@needs_ffmpeg
def test_run_refuses_a_mask_over_the_shared_screen(tmp_path):
    src, spec = tmp_path / "talk.mp4", tmp_path / "boxes.json"
    _share_video(src)
    spec.write_text(json.dumps([{"start": 1, "end": 5, "box": [200, 260, 1200, 560], "why": "whole app"}]))
    with pytest.raises(ValueError, match="of the shared screen"):
        rd.run(src, str(spec), [(0, 8)], tmp_path / "out", duration=8.0)
    assert not (tmp_path / "out" / "talk.redacted.mp4").exists()
