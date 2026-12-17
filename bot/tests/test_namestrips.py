"""Name strips: who is on camera (Meet's name tag) and where each person's one strip goes."""

import json
import shutil
import subprocess

import pytest

from clipbot import namestrips as ns
from clipbot import plan as planmod
from clipbot.framing import parse_framing
from clipbot.reel import long_date

PEOPLE = {
    "Ramsey Jamoul": "Host, Art of Intelligence",
    "Theo Vox": "Founder, Example Code",
    "Jonathan Deer": "Senior Data Scientist, Sample Corporation",
    "Thomas Halenacher": "CTO, Acme",
}


def plan_with(*clips):
    return {"version": "1", "source": {"path": "talk.mp4", "duration_seconds": 400},
            "output": {"dir": "out", "aspect": "16:9", "captions": "none"},
            "clips": [{"id": f"c{i}", "takeaway": "x", "segments": [{"start": a, "end": b} for a, b in segs]}
                      for i, segs in enumerate(clips)]}


def test_match_name_reads_ocr_noise_but_not_strangers():
    # What tesseract really read off the Dec 4 recording's name tags.
    assert ns.match_name("--Ramseyjamoul .", PEOPLE) == "Ramsey Jamoul"
    assert ns.match_name("Theo Vox eel te", PEOPLE) == "Theo Vox"
    assert ns.match_name("“Jonathan Deer in Deer", PEOPLE) == "Jonathan Deer"
    # Too garbled to be sure ("Bea" could be another word): refused; the shot is read again.
    assert ns.match_name("\" Jonathan Dea Dee o | | . |", PEOPLE) is None
    assert ns.match_name("Thomas Halenacher cr. P ell er", PEOPLE) == "Thomas Halenacher"
    assert ns.match_name("Kyle Tabor |", PEOPLE) is None  # on camera, but not on the list
    assert ns.match_name("", PEOPLE) is None
    assert ns.match_name("ao — #8 +9", PEOPLE) is None


def test_match_name_refuses_near_namesakes_and_screen_shares():
    # A wrong face is worse than no strip (independent review of PR 54).
    assert ns.match_name("Theo Vole", PEOPLE) is None
    assert ns.match_name("Theo Vook", PEOPLE) is None
    assert ns.match_name("Jonathan Derg", PEOPLE) is None
    assert ns.match_name("Theo Fox", PEOPLE) is None
    assert ns.match_name("Jonathan Dear", PEOPLE) is None
    assert ns.match_name("Thomas Halenaker", PEOPLE) is None
    assert ns.match_name("Theo Vx |", PEOPLE) == "Theo Vox"  # a dropped letter is still him
    assert ns.match_name("Ramsey Jamoul (Presentation)", PEOPLE) is None
    assert ns.match_name("Ramsey Jamoul is presenting", PEOPLE) is None
    assert ns.match_name("Theo Vox |", PEOPLE) == "Theo Vox"
    # A whole name with background letters stuck on is still that name...
    assert ns.match_name("Thomas Halenacherpae oF %", PEOPLE) == "Thomas Halenacher"
    # ...but a partial one is refused (a real Dec 4 read; the next read of that shot was clean).
    assert ns.match_name("Thomas Halenachepae oF %, ' > a", PEOPLE) is None


def test_a_strip_whose_start_shows_someone_else_is_dropped():
    plan = plan_with([(0, 40)])
    shots = [ns.Shot(0, 40, "Theo Vox")]
    # The scene score missed a cut at 3 s: the strip's start shows Jonathan, not Theo.
    ns.place_strips(plan, shots, PEOPLE, confirm=lambda t: "Jonathan Deer" if t < 3 else "Theo Vox")
    assert "name_strips" not in plan["clips"][0]
    ns.place_strips(plan, shots, PEOPLE, confirm=lambda t: None)  # unreadable is not a no
    assert plan["clips"][0]["name_strips"][0]["name"] == "Theo Vox"


def test_shots_are_read_only_where_the_plan_keeps_video():
    reads = []
    tags = {(0, 50): "Ramsey Jamoul", (50, 90): "Theo Vox", (90, 400): "Kyle Tabor"}

    def read(t):
        reads.append(t)
        return next(text for (a, b), text in tags.items() if a <= t < b)

    shots = ns.shots_on_camera([50, 90], 400, [(40, 60)], PEOPLE, read)
    assert shots == [ns.Shot(0, 50, "Ramsey Jamoul"), ns.Shot(50, 90, "Theo Vox")]
    assert reads == [45, 55]  # the middle of what each shot keeps; the 90-400 shot is never read


def test_a_shot_that_reads_as_nobody_is_read_once_more():
    texts = iter(["", "Theo Vox"])
    shots = ns.shots_on_camera([], 100, [(0, 100)], PEOPLE, lambda t: next(texts))
    assert shots == [ns.Shot(0, 100, "Theo Vox")]


def test_each_person_gets_one_strip_at_their_first_shot_in_viewing_order():
    # The Dec 4 panel introductions: camera cuts and who Meet's tag named, video checked.
    shots = [ns.Shot(153.12, 203.96, "Ramsey Jamoul"), ns.Shot(203.96, 238.54, "Theo Vox"),
             ns.Shot(238.54, 240.58, "Ramsey Jamoul"), ns.Shot(240.58, 276.62, "Jonathan Deer"),
             ns.Shot(276.62, 278.54, "Ramsey Jamoul"), ns.Shot(278.54, 301.33, "Thomas Halenacher")]
    plan = plan_with([(157.98, 300.05)])
    report = ns.place_strips(plan, shots, PEOPLE)
    strips = plan["clips"][0]["name_strips"]
    assert [(s["name"], s["start"], s["end"]) for s in strips] == [
        ("Ramsey Jamoul", 158.48, 163.48), ("Theo Vox", 204.46, 209.46),
        ("Jonathan Deer", 241.08, 246.08), ("Thomas Halenacher", 279.04, 284.04)]
    assert strips[1]["title"] == "Founder, Example Code"
    assert [r["clip"] for r in report] == ["c0"] * 4
    planmod.validate(plan)


def test_a_strip_ends_early_at_a_cut_and_skips_shots_too_short_to_read():
    shots = [ns.Shot(0, 2.5, "Theo Vox"), ns.Shot(2.5, 6.0, "Ramsey Jamoul"), ns.Shot(6.0, 20, "Theo Vox")]
    plan = plan_with([(0, 20)])
    ns.place_strips(plan, shots, PEOPLE)
    strips = {s["name"]: (s["start"], s["end"]) for s in plan["clips"][0]["name_strips"]}
    assert strips["Ramsey Jamoul"] == (3.0, 5.9)  # cut at 6.0, minus the margin
    assert strips["Theo Vox"] == (6.5, 11.5)  # the 2.5 s first shot was too short


def test_the_first_appearance_counts_across_clips_and_reruns_are_stable():
    shots = [ns.Shot(0, 100, "Theo Vox"), ns.Shot(100, 200, "Theo Vox")]
    plan = plan_with([(120, 140)], [(10, 30)])  # viewing order: clip 0 (source 120) first
    ns.place_strips(plan, shots, PEOPLE)
    assert plan["clips"][0]["name_strips"][0]["start"] == 120.5 and "name_strips" not in plan["clips"][1]
    once = json.dumps(plan)
    ns.place_strips(plan, shots, PEOPLE)
    assert json.dumps(plan) == once


def test_a_strip_never_runs_past_its_kept_segment():
    plan = plan_with([(10, 13), (50, 60)])
    ns.place_strips(plan, [ns.Shot(0, 100, "Theo Vox")], PEOPLE)
    assert plan["clips"][0]["name_strips"] == [
        {"start": 10.5, "end": 13.0, "name": "Theo Vox", "title": "Founder, Example Code"}]


def test_framing_people_are_checked():
    assert parse_framing({"people": {" Theo  Vox ": "Founder,  Example Code"}}).people == {
        "Theo Vox": "Founder, Example Code"}
    for bad in ({}, [], {"Theo Vox": 7}, {"x" * 41: "Title"}, {"Theo Vox": "t" * 61}):
        with pytest.raises(ValueError):
            parse_framing({"people": bad})


def test_cuts_file_round_trips_and_is_refused_for_another_video(tmp_path):
    path = tmp_path / "camera-cuts.txt"
    key = ns.cuts_key(tmp_path / "talk.mp4", 0.3)
    ns.save_cuts(path, [203.958, 153.125], key)
    assert ns.load_cuts(path) == [153.125, 203.958]
    assert ns.load_cuts(path, key) == [153.125, 203.958]
    assert ns.load_cuts(path, ns.cuts_key(tmp_path / "other.mp4", 0.3)) is None
    assert ns.load_cuts(path, ns.cuts_key(tmp_path / "talk.mp4", 0.4)) is None


def test_intro_date_is_spelled_out():
    assert long_date("2026-12-04") == "Friday, December 4, 2026"
    assert long_date("Security Review Panel · Friday, December 4, 2026").startswith("Security")


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("tesseract"),
                    reason="needs ffmpeg and tesseract")
def test_cuts_and_name_tag_are_read_from_a_real_video(tmp_path):
    # Two "camera shots" with a name tag drawn where Meet puts it, built with Pillow + ffmpeg.
    # Pillow is the renderer's dependency, not the bot's: run with --with pillow to include this.
    pytest.importorskip("PIL", reason="Pillow draws the test frames")
    from PIL import Image, ImageDraw, ImageFont

    frames = []
    for i, (colour, name) in enumerate((((20, 30, 50), "Theo Vox"), ((235, 210, 90), "Jonathan Deer"))):
        image = Image.new("RGB", (640, 360), colour)
        ImageDraw.Draw(image).text((10, 338), name, fill="white" if i == 0 else "black", font=ImageFont.load_default(18))
        path = tmp_path / f"shot{i}.png"
        image.save(path)
        frames.append(path)
    video = tmp_path / "talk.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-t", "3", "-i", str(frames[0]),
                    "-loop", "1", "-t", "3", "-i", str(frames[1]), "-filter_complex",
                    "[0][1]concat=n=2:v=1,fps=24,format=yuv420p", str(video)], check=True)
    cuts = ns.detect_cuts(video)
    assert len(cuts) == 1 and abs(cuts[0] - 3.0) < 0.1
    shots = ns.shots_on_camera(cuts, 6.0, [(0, 6)], PEOPLE, lambda t: ns.read_name_tag(video, t))
    assert [s.person for s in shots] == ["Theo Vox", "Jonathan Deer"]


def test_a_person_with_no_known_title_gets_a_name_only_strip():
    people = ns.check_people({"Jim West": "", "Theo Vox": "Founder, Example Code"})
    assert people["Jim West"] == ""
    plan = plan_with([(0, 40)])
    ns.place_strips(plan, [ns.Shot(0, 40, "Jim West")], people)
    assert plan["clips"][0]["name_strips"][0] == {"start": 0.5, "end": 5.5, "name": "Jim West"}
    with pytest.raises(ValueError):
        ns.check_people({"Jim West": None})
