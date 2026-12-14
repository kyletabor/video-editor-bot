"""Contract v1.5 name strips: the approved pilot look, timed to kept source frames."""

import json
import shutil
from fractions import Fraction
from pathlib import Path

import pytest
from test_integration import cli
from test_v14_integration import DEMO, difference, frame_at, rows

from cliprender.namestrips import (
    BOTTOM_MARGIN,
    LEFT,
    PANEL_ALPHA,
    StripRun,
    draw_strip,
    runs_in,
    scale_for,
    strip_graph,
    strip_input_args,
    strip_runs,
)
from cliprender.renderer import video_graph

STRIP = {"start": 17, "end": 18, "name": "Ada Lovelace", "title": "CTO, Analytical Engines"}


def test_strip_sits_lower_left_at_the_pilot_place_on_1080p():
    image, (left, top, width, height) = draw_strip("Ramsey Jamoul", "Host, Art of Intelligence", (1920, 1080))
    assert image.size == (1920, 1080) and image.mode == "RGBA"
    assert left == LEFT and top + height == 1080 - BOTTOM_MARGIN
    # The panel is the only thing drawn: transparent outside it, navy at the pilot's alpha inside.
    assert image.getbbox() == (left, top, left + width, top + height)
    assert image.getpixel((left + width - 3, top + 3))[3] == PANEL_ALPHA
    assert image.getpixel((left + 2, top + 2))[:3] != image.getpixel((left + 2, top + height - 3))[:3]


def test_strip_scales_with_the_frame_and_never_runs_off_it():
    small, (left, top, width, height) = draw_strip("Ramsey Jamoul", "Host, Art of Intelligence", (1280, 720))
    assert scale_for((1280, 720)) == pytest.approx(2 / 3)
    assert left == round(LEFT * 2 / 3) and top + height == 720 - round(BOTTOM_MARGIN * 2 / 3)
    _, (left, _, width, _) = draw_strip("A Very Long Person Name, Indeed", "X" * 60, (1080, 1920))
    assert left + width <= 1080 - left


def test_runs_follow_kept_frames_in_output_order():
    # Two kept segments: source 16-19 shown at 0-3, source 30-33 shown at 3-6, 10 fps.
    frames = [(Fraction(16) + Fraction(i, 10), Fraction(i, 10)) for i in range(30)]
    frames += [(Fraction(30) + Fraction(i, 10), Fraction(3) + Fraction(i, 10)) for i in range(30)]
    # Frames kept back to back form one run, even across a segment cut; a gap splits it.
    runs = strip_runs([{"start": 18.5, "end": 31}, {"start": 40, "end": 41}], frames)
    assert runs == [StripRun(Fraction(25, 10), Fraction(39, 10), 0)]
    split = strip_runs([{"start": 16.5, "end": 17}, {"start": 30, "end": 32}], frames)
    split += strip_runs([{"start": 16.2, "end": 16.4}], frames)
    assert runs_in(split, Fraction(0), Fraction(1)) == [split[0], split[2]]
    assert runs_in(split, Fraction(3), Fraction(6)) == [split[1]]


def test_graph_fades_on_alpha_and_shows_only_between_the_run_frames():
    run = StripRun(Fraction(1), Fraction(6), 0)
    text = strip_graph("nsbase", [(1, run)])
    assert "[1:v]format=rgba,fade=in:st=0:d=0.250000:alpha=1" in text
    assert "fade=out:st=4.750000:d=0.250000:alpha=1" in text
    assert "setpts=PTS-STARTPTS+1.000000/TB" in text
    assert "enable='between(t,0.999500,6.000500)'[video]" in text
    assert strip_input_args("_strip-00.png", run)[-4:] == ["-t", "5.033333", "-i", "_strip-00.png"]


def test_a_part_without_strips_keeps_its_old_graph():
    part = (0, 10, Fraction(0), Fraction(1), Fraction(0))
    assert video_graph(part, Fraction(0), "scale=1280:720") == video_graph(
        part, Fraction(0), "scale=1280:720", strips=[]
    )
    assert video_graph(part, Fraction(0), "scale=1280:720").endswith("[video]")


pytestmark_ffmpeg = pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
    reason="Integration tests require FFmpeg and ffprobe on PATH",
)


def strip_plan(tmp_path, strips, name="out"):
    clip = {
        "id": "named",
        "takeaway": "Names follow the picture.",
        "segments": [{"start": 16, "end": 19}, {"start": 30, "end": 33}],
    }
    if strips:
        clip["name_strips"] = strips
    plan = {
        "version": "1",
        "source": {"path": DEMO.as_posix(), "captions": {"kind": "none"}},
        "output": {"dir": (tmp_path / name).as_posix(), "aspect": "16:9", "max_height": 720},
        "clips": [clip],
    }
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    return path


@pytestmark_ffmpeg
def test_strips_show_on_exactly_the_kept_source_times(tmp_path):
    strips = [STRIP, {"start": 31, "end": 40, "name": "Grace Hopper", "title": "Rear Admiral"}]
    named = Path(rows(cli(strip_plan(tmp_path, strips)))["named"][1])
    plain = Path(rows(cli(strip_plan(tmp_path, [], name="plain")))["named"][1])
    _, (left, top, width, height) = draw_strip(STRIP["name"], STRIP["title"], (1280, 720))
    box = (left, top, left + 120, top + height)
    # Output time -> source time: 0.5->16.5, 1.5->17.5, 2.5->18.5, 3.5->30.5, 4.5->31.5.
    shown = {}
    for output in (0.52, 1.52, 2.52, 3.52, 4.52):
        shown[output] = difference(frame_at(named, output).crop(box), frame_at(plain, output).crop(box))
    assert shown[1.52] > 20 and shown[4.52] > 20
    assert shown[0.52] < 3 and shown[2.52] < 3 and shown[3.52] < 3


@pytestmark_ffmpeg
def test_a_strip_that_ends_before_it_starts_is_refused(tmp_path):
    bad = dict(STRIP, start=18, end=17)
    result = cli(strip_plan(tmp_path, [bad]))
    assert result.returncode != 0 and "name strip end must be greater than start" in result.stderr


@pytestmark_ffmpeg
def test_a_strip_that_crosses_a_segment_cut_shows_on_both_sides(tmp_path):
    # From the independent review of PR 54: source 18.5-30.8 spans the cut between 16-19 and 30-33.
    strip = {"start": 18.5, "end": 30.8, "name": "Ada Lovelace", "title": "CTO"}
    named = Path(rows(cli(strip_plan(tmp_path, [strip])))["named"][1])
    plain = Path(rows(cli(strip_plan(tmp_path, [], name="plain")))["named"][1])
    _, (left, top, _, height) = draw_strip(strip["name"], strip["title"], (1280, 720))
    box = (left, top, left + 120, top + height)
    out = {o: difference(frame_at(named, o).crop(box), frame_at(plain, o).crop(box)) for o in (2.2, 2.7, 3.05, 3.4, 3.95)}
    assert out[2.7] > 20 and out[3.05] > 20 and out[3.4] > 20
    assert out[2.2] < 3 and out[3.95] < 3


@pytestmark_ffmpeg
def test_a_strip_that_crosses_a_segment_cut_shows_on_both_sides(tmp_path):
    # From the independent review of PR 54: source 18.5-30.8 spans the cut between 16-19 and 30-33.
    strip = {"start": 18.5, "end": 30.8, "name": "Ada Lovelace", "title": "CTO"}
    named = Path(rows(cli(strip_plan(tmp_path, [strip])))["named"][1])
    plain = Path(rows(cli(strip_plan(tmp_path, [], name="plain")))["named"][1])
    _, (left, top, _, height) = draw_strip(strip["name"], strip["title"], (1280, 720))
    box = (left, top, left + 120, top + height)
    out = {
        o: difference(frame_at(named, o).crop(box), frame_at(plain, o).crop(box))
        for o in (2.2, 2.7, 3.05, 3.4, 3.95)
    }
    assert out[2.7] > 20 and out[3.05] > 20 and out[3.4] > 20
    assert out[2.2] < 3 and out[3.95] < 3
