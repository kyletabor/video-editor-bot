"""sharearea.py: finding the shared screen and measuring what a mask hides of it. Every picture here is drawn by the test."""

import json
import subprocess
import sys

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


def _share_video(path, extra: str = "", seconds: int = 8) -> None:
    """8 s unless told otherwise, 1920x1080: a shared screen full of fine detail at left, a speaker tile at right; `extra` filters on top."""
    graph = ("[1:v]scale=1440:608:flags=neighbor[s];[0:v][s]overlay=0:236[a];[a][2:v]overlay=1440:404"
             f"{extra},format=yuv420p[v]")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=black:s=1920x1080:r=12:d={seconds}",
                    "-f", "lavfi", "-i", f"testsrc2=s=360x152:r=12:d={seconds}", "-f", "lavfi", "-i", f"color=gray:s=480x270:r=12:d={seconds}",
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
    with pytest.raises(RuntimeError, match="ffprobe failed"):
        sa.compare(bad, bad)


@needs_ffmpeg
def test_run_refuses_a_mask_over_the_shared_screen(tmp_path):
    src, spec = tmp_path / "talk.mp4", tmp_path / "boxes.json"
    _share_video(src)
    spec.write_text(json.dumps([{"start": 1, "end": 5, "box": [200, 260, 1200, 560], "why": "whole app"}]))
    with pytest.raises(ValueError, match="of the shared screen"):
        rd.run(src, str(spec), [(0, 8)], tmp_path / "out", duration=8.0)
    assert not (tmp_path / "out" / "talk.redacted.mp4").exists()


MASK = ",drawbox=x=200:y=260:w=1200:h=560:color=white:t=fill"


@needs_ffmpeg
def test_compare_refuses_a_copy_that_is_shorter_than_the_original(tmp_path):
    original, short = tmp_path / "talk.mp4", tmp_path / "short.mp4"
    _share_video(original, seconds=20)
    _share_video(short)
    with pytest.raises(ValueError, match="cut short"):
        sa.compare(original, short)
    assert sa.compare(original, short, seconds=8)  # a stated trim is fine


@needs_ffmpeg
def test_compare_refuses_a_file_cut_off_in_the_middle(tmp_path):
    original, cut = tmp_path / "talk.mp4", tmp_path / "cut.mp4"
    _share_video(original, seconds=20)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(original), "-c", "copy", "-movflags", "+faststart", str(cut)],
                   check=True)
    data = cut.read_bytes()
    for part in (0.5, 0.8):  # the file still says it is 20 s long
        cut.write_bytes(data[: int(len(data) * part)])
        with pytest.raises(RuntimeError, match="cut short or damaged|failed"):
            sa.compare(original, cut)


@needs_ffmpeg
def test_compare_sees_a_mask_at_the_very_end(tmp_path):
    original, masked = tmp_path / "talk.mp4", tmp_path / "masked.mp4"
    _share_video(original)
    _share_video(masked, MASK + ":enable='gte(t,4.5)'")
    found = sa.too_much(sa.compare(original, masked), 0.4)
    assert len(found) == 1 and found[0][0] == 6.0


@needs_ffmpeg
def test_share_areas_follow_the_share_ending_and_reach_the_end(tmp_path):
    src = tmp_path / "talk.mp4"
    _share_video(src, ",drawbox=x=0:y=0:w=1920:h=1080:color=gray:t=fill:enable='gte(t,5.2)'")
    areas = sa.share_areas(src, 1920, 1080)
    assert areas[0][0] == 0 and areas[-1][1] >= 8 and [bool(a[2]) for a in areas] == [True, False]
    assert abs(areas[0][1] - 5.2) <= 0.5
    last = sa.share_areas(src, 1920, 1080, start=7.8, end=8.0)
    assert last[0][0] <= 7.8 and last[-1][1] >= 8


@needs_ffmpeg
@pytest.mark.parametrize("start, end", [(6.8, 8), (7.6, 8), (0, 1)])
def test_run_measures_masks_at_the_edges_of_the_file(tmp_path, start, end):
    src, spec = tmp_path / "talk.mp4", tmp_path / "boxes.json"
    _share_video(src)
    spec.write_text(json.dumps([{"start": 0, "end": 2, "box": [300, 300, 60, 20], "why": "word"},
                                {"start": start, "end": end, "box": [200, 260, 1200, 560], "why": "whole app"}]))
    with pytest.raises(ValueError, match="of the shared screen"):
        rd.run(src, str(spec), [(0, 8)], tmp_path / "out", duration=8.0)


@needs_ffmpeg
def test_run_takes_one_word_in_the_last_half_second(tmp_path):
    src, spec = tmp_path / "talk.mp4", tmp_path / "boxes.json"
    _share_video(src)
    spec.write_text(json.dumps([{"start": 7.6, "end": 8, "box": [300, 300, 60, 20], "why": "word"}]))
    copy, _ = rd.run(src, str(spec), [(0, 8)], tmp_path / "out", duration=8.0)
    assert copy.is_file()


@needs_ffmpeg
def test_a_copy_refused_after_the_read_back_loses_its_normal_name(tmp_path, monkeypatch):
    src = tmp_path / "talk.mp4"
    _share_video(src)
    whole = Redaction(5, 8, (200, 260, 1200, 560), "found on reading back")
    monkeypatch.setattr(rd, "detect", lambda *a, **k: [Redaction(1, 2, (300, 300, 60, 20), "word")])
    monkeypatch.setattr(rd, "check_and_patch", lambda s, c, r, *a, **k: [*r, whole])
    monkeypatch.setattr(rd, "pick_engine", lambda *a, **k: "vision", raising=False)
    with pytest.raises(ValueError, match="of the shared screen"):
        rd.run(src, "auto", [(0, 8)], tmp_path / "out", duration=8.0)
    assert not (tmp_path / "out" / "talk.redacted.mp4").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in ffmpeg is a shell script")
def test_frames_does_not_hang_on_a_flood_of_errors(tmp_path, monkeypatch):
    fake = tmp_path / "ffmpeg"
    fake.write_text("#!/bin/sh\nhead -c 400000 /dev/zero >&2\nprintf abcd\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    assert list(sa._frames([], 4)) == [b"abcd"]


def test_compare_refuses_a_useless_interval(tmp_path):
    for every in (0, -1, 3):
        with pytest.raises(ValueError, match="every"):
            sa.compare(tmp_path / "a.mp4", tmp_path / "b.mp4", every=every)


def test_too_much_catches_a_four_second_mask_at_any_interval():
    for every in (0.5, 0.7, 1.0, 1.5, 1.7, 1.9, 2.0):
        for start in (2.0, 2.1, 2.9, 3.3):
            samples = [sa.Sample(k * every, 0.9 if start <= k * every < start + 4 else 0.0, True) for k in range(30)]
            assert sa.too_much(samples, 0.4, every=every), (every, start)


@needs_ffmpeg
@pytest.mark.parametrize("extra", [[], ["-output_ts_offset", "1.4"]])
def test_compare_reads_the_last_picture(tmp_path, extra):
    """A mask over the last half second only: the regular samples stop before it."""
    paths = []
    for name, more in (("talk", ""), ("masked", MASK + ":enable='gte(t,6.9)'")):
        plain, moved = tmp_path / f"{name}.mp4", tmp_path / f"{name}.mkv"
        _share_video(plain, more, seconds=7.4)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(plain), "-c", "copy", *extra, str(moved)], check=True)
        paths.append(moved)
    samples = sa.compare(*paths)
    assert [s.t for s in samples[:4]] == [0, 2, 4, 6] and 7.0 < samples[-1].t < 7.4
    assert samples[-1].hidden > 0.4 and not any(s.hidden > 0.4 for s in samples[:-1])
