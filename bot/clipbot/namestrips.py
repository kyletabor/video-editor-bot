"""Name strips: a TV-style name and title the first time each person is on camera.

The standard for every talk video since Kyle approved the Dec 4 2026 pilot on 2026-12-14
("the name captions pilot looked good. I like that... we need to do that for the other
videos"). The renderer draws them (contract v1.5 `clips[].name_strips`, render/cliprender/
namestrips.py); this module decides where they go.

How the bot knows who is on camera: from the picture, not the audio. A Google Meet recording
in speaker view prints the person's name in the lower-left corner of the frame, so:

1. `detect_cuts` finds the camera cuts with FFmpeg's scene score (cached next to the plan);
2. `shots_on_camera` reads that name tag with tesseract in the middle of each shot the plan
   keeps (`read_name_tag`) and matches it to a name in `people` (`match_name`). A shot whose
   tag reads as nobody listed (a screen share, the audience, a camera-off tile) gets no one.
   Speaker labels from the transcript were tried first and put Andrew's name on Benjamin's
   face: one mislabelled line ("And Andrew.", said by the host) outvoted a 36 s shot;
3. `place_strips` walks the plan in viewing order and gives each person in the framing file's
   `people` one strip, in the first shot where they are on camera long enough: it starts
   LEAD seconds into what the viewer sees of the shot, lasts STRIP_SECONDS (TV norm 4-6 s),
   and ends early at the next camera cut or the end of the kept segment, so it never sits on
   someone else's face. A shot that leaves less than MIN_SECONDS is skipped for a later one.

Only people listed in `people` get a strip: the host's guests and the host, never a member of
the audience (Pipeline confidentiality). A person with no known title gets "" and a strip that
shows the name alone; never guess a title.
"""

from __future__ import annotations

import re
import subprocess
import tempfile
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

STRIP_SECONDS = 5.0
LEAD = 0.5  # seconds into the shot before the strip fades in: let the cut land first
MIN_SECONDS = 2.5  # shorter than this is a flash, not a name the viewer can read
CUT_MARGIN = 0.1  # seconds the strip ends before a camera cut, so its fade-out is on the right face
SCENE_THRESHOLD = 0.3  # FFmpeg scene score for a camera cut (Meet speaker switches score ~0.5-1)
NAME_LIMIT, TITLE_LIMIT = 40, 60  # contract: name_strips[].name / .title maxLength

# Meet's name tag, as shares of the frame: the lower-left corner (x, y, width, height).
TAG_BOX = (0.0, 0.93, 0.45, 0.07)
MATCH = 0.85  # share of a name's letters the tag text must contain, in order
_PTS = re.compile(r"pts_time:([0-9.]+)")


@dataclass(frozen=True)
class Shot:
    start: float
    end: float
    person: str | None  # the `people` name on camera, or None when it is nobody listed


def detect_cuts(source: str | Path, threshold: float = SCENE_THRESHOLD) -> list[float]:
    """Camera cuts in source seconds: frames whose scene score passes `threshold`.

    Decodes the whole video once at a small size (a 55-minute 1080p talk takes a few minutes).
    """
    cmd = [
        "ffmpeg", "-hide_banner", "-nostats", "-i", str(source), "-an", "-sn",
        "-vf", f"scale=320:-2,select='gt(scene,{threshold})',showinfo", "-f", "null", "-",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return sorted({round(float(m), 3) for m in _PTS.findall(result.stderr)})


def cuts_key(source: str | Path, threshold: float) -> str:
    """What a saved cuts file was found from: the video's full path and the scene threshold."""
    return f"source={Path(source).resolve()} threshold={threshold:g}"


def load_cuts(path: str | Path, key: str | None = None) -> list[float] | None:
    """One cut per line, in source seconds; blank lines and # comments are ignored.

    With `key`, a file saved for another video or threshold (`save_cuts`) returns None, so
    the caller detects again instead of using the wrong cuts."""
    text = Path(path).read_text(encoding="utf-8")
    if key is not None and f"# {key}" not in text.splitlines():
        return None
    cuts = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            cuts.append(float(line))
    return sorted(cuts)


def save_cuts(path: str | Path, cuts: list[float], key: str | None = None) -> None:
    text = "# camera cuts, source seconds (clipbot name-strips; delete to detect again)\n"
    if key is not None:
        text += f"# {key}\n"
    Path(path).write_text(text + "".join(f"{c:.3f}\n" for c in cuts), encoding="utf-8")


def _letters(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.casefold())


def match_name(text: str, people) -> str | None:
    """The name in `people` that the OCR'd tag `text` spells, or None.

    OCR drops spaces and adds stray marks ("--Ramseyjamoul ."), so both are compared as bare
    letters: at least MATCH of the name's letters must be found in order in the tag. A wrong
    face is worse than no strip, so a partial match that starts or ends inside a longer word
    is refused ("Chad Cole" is not Chad Cox, "Benjamin Berg" is not Benjamin Beer), and so is
    one with a different letter in the middle ("Chad Fox", "Benjamin Bear"), while a
    whole name with background letters stuck to it ("Andrew Rademacherpae") is kept; and when
    the tag says the person is presenting (the picture is their screen, not their face). A
    refused read costs nothing: the shot is read again, and a later shot can still name them.
    """
    lowered = text.casefold()
    if "present" in _letters(lowered):
        return None
    where = [i for i, c in enumerate(lowered) if "a" <= c <= "z"]  # tag letter -> text index
    tag = "".join(lowered[i] for i in where)
    best, score = None, 0.0
    for name in people:
        want = _letters(name)
        if not want or not tag:
            continue
        blocks = [b for b in SequenceMatcher(None, want, tag, autojunk=False).get_matching_blocks() if b.size]
        found = sum(b.size for b in blocks)
        if not blocks or found / len(want) < MATCH:
            continue
        first, last = where[blocks[0].b], where[blocks[-1].b + blocks[-1].size - 1]
        inside = (first > 0 and lowered[first - 1].isalpha()) or (
            last + 1 < len(lowered) and lowered[last + 1].isalpha())
        # A partial match may only miss letters (OCR drops them), never swap them: a foreign
        # letter between the first and last matched one is another name ("Chad Fox").
        span = blocks[-1].b + blocks[-1].size - blocks[0].b
        if found < len(want) and (inside or span > found):
            continue
        if found / len(want) > score:
            best, score = name, found / len(want)
    return best


def read_name_tag(source: str | Path, t: float) -> str:
    """The text in Meet's name-tag corner at source second `t` (tesseract, one line)."""
    x, y, w, h = TAG_BOX
    with tempfile.TemporaryDirectory() as tmp:
        png = Path(tmp) / "tag.png"
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t:.3f}", "-i", str(source),
             "-frames:v", "1", "-vf", f"crop=iw*{w}:ih*{h}:iw*{x}:ih*{y},scale=iw*3:-1,format=gray", str(png)],
            check=True, capture_output=True,
        )
        result = subprocess.run(["tesseract", str(png), "-", "--psm", "7"], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def shots_on_camera(cuts: list[float], duration: float, spans, people, read) -> list[Shot]:
    """Shots between consecutive cuts that overlap a kept span, each with who is on camera.

    `spans` are the plan's kept (start, end) source seconds; a shot outside all of them is not
    read. `read(t)` returns the name-tag text at source second t (`read_name_tag`, bound by the
    caller); a shot is read in the middle of its longest kept part and, if that names nobody,
    once more a quarter of the way in."""
    edges = [0.0, *[c for c in cuts if 0.0 < c < duration], duration]
    shots = []
    for start, end in zip(edges, edges[1:]):
        kept = [(max(start, a), min(end, b)) for a, b in spans if a < end and b > start]
        if not kept:
            continue
        a, b = max(kept, key=lambda k: k[1] - k[0])
        person = None
        for t in (a + (b - a) / 2, a + (b - a) / 4):
            person = match_name(read(t), people)
            if person:
                break
        shots.append(Shot(start, end, person))
    return shots


def place_strips(plan: dict, shots: list[Shot], people: dict[str, str], confirm=None) -> list[dict]:
    """Put one strip per person into `plan` (in place) at their first on-camera shot.

    Viewing order is the plan's: clips in order, segments in order. Returns a report row per
    person who got a strip: {name, title, clip, start, end} in source seconds. Any strips the
    plan already had are replaced, so running this twice gives the same plan.

    `confirm(t)`, when given, names who is on camera at source second t (None when the tag
    can't be read); a strip is dropped when it clearly names someone else at the strip's own
    start. The tag is read elsewhere in the shot, so this catches a camera cut the scene score
    missed between the two. An unreadable tag is not a disagreement: single reads often come
    back blank right after a cut.
    """
    done: set[str] = set()
    report = []
    for clip in plan["clips"]:
        clip.pop("name_strips", None)
        strips = []
        for segment in clip["segments"]:
            seg_start, seg_end = float(segment["start"]), float(segment["end"])
            for shot in shots:
                if shot.end <= seg_start or shot.start >= seg_end:
                    continue
                name = shot.person
                if name is None or name in done:
                    continue
                start = max(shot.start, seg_start) + LEAD
                end = min(start + STRIP_SECONDS, shot.end - CUT_MARGIN, seg_end)
                if end - start < MIN_SECONDS:
                    continue
                if confirm is not None and confirm(start) not in (None, name):
                    continue
                strip = {"start": round(start, 3), "end": round(end, 3), "name": name}
                if people[name]:  # no title known: the strip shows the name alone
                    strip["title"] = people[name]
                strips.append(strip)
                done.add(name)
                report.append({**strip, "clip": clip["id"]})
        if strips:
            clip["name_strips"] = sorted(strips, key=lambda s: s["start"])
    return report


def check_people(value, where: str = "people") -> dict[str, str]:
    """A framing file's `people`: {"Full Name": "Title, Company", ...}. Raises ValueError.

    A title of "" means none is known: that person's strip shows the name alone."""
    if not isinstance(value, dict) or not value:
        raise ValueError(f'{where}: expected an object such as {{"Ada Lovelace": "CTO, Analytical"}}')
    out = {}
    for name, title in value.items():
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > NAME_LIMIT:
            raise ValueError(f"{where}: name {name!r} must be 1-{NAME_LIMIT} characters")
        if not isinstance(title, str) or len(title.strip()) > TITLE_LIMIT:
            raise ValueError(f"{where}.{name}: title must be text of at most {TITLE_LIMIT} characters (\"\" for none)")
        out[" ".join(name.split())] = " ".join(title.split())
    return out
