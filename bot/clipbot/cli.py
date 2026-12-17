"""clipbot CLI.

    uv run --project bot clipbot plan --source assets/demo-clip.mp4 \\
        --request "the part where I question whether the rooftop garden will work" \\
        --out out/demo/plan.json
    uv run --project bot clipbot outline --source talk.mp4 --out out/talk/outline.md
    uv run --project bot clipbot reel --source talk.mp4 --minutes 4 --out out/talk/plan.json --render

Captions come from the source's subtitle stream, `--srt FILE`, or
`--transcribe` (faster-whisper; needs `--extra whisper`). `--speakers gemini.txt`
labels unlabelled cues from a Gemini transcript (speakers.py). Word timings
(`--words FILE`, or the `.words.json` that `--transcribe` writes) let `reel` cut
fillers and long pauses without ever clipping a word (cuts.py). `--framing FILE`
sets every card around the moments from one JSON file (framing.py). `--style NAME`
picks a style pack: its music, scored to the cards, and its transition (styles.py,
score.py; `clipbot styles` lists them). `--theme NAME|FILE` dresses the cards, captions
and labels in a renderer theme, recorded next to the plan (themes.py). `--redact
auto|text|FILE` blurs private details on screen in a redacted copy of the source that
the plan then names (redact.py; `clipbot redact` does the same for an existing plan).
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import audit as auditmod
from . import captions as cap
from . import cuts
from . import framing as framingmod
from . import llm
from . import namestrips as nsmod
from . import outline as outl
from . import plan as planmod
from . import probe as probemod
from . import redact as redactmod
from . import sharearea as sharemod
from . import reel as reelmod
from . import score as scoremod
from . import select as sel
from . import silence
from . import speakers as spk
from . import styles as stylesmod
from . import summarize as summ
from . import themes as themesmod
from . import words as wordsmod


def tool_environment() -> None:
    """Prefer the repo's pinned ffmpeg (scripts/install_ffmpeg.py) over a system
    build, the same rule scripts/check.py applies. cliprender inherits it."""
    tools = planmod.REPO_ROOT / ".tools" / "ffmpeg"
    if tools.is_dir():
        os.environ["PATH"] = str(tools) + os.pathsep + os.environ.get("PATH", "")


def load_cues(a: argparse.Namespace, info: probemod.SourceInfo, out_dir: Path) -> tuple[list[cap.Cue], str, str | None]:
    """(cues, captions_kind, srt_path) from --srt, --transcribe, or the embedded stream."""
    if a.srt:
        return cap.parse_srt(Path(a.srt).read_text(encoding="utf-8")), "srt", a.srt
    if getattr(a, "transcribe", False):
        from . import transcribe as tr  # lazy: only this path needs the optional extra

        srt = Path(out_dir) / (Path(a.source).stem + ".srt")
        if srt.is_file():
            print(f"clipbot: reusing {srt} (delete it to transcribe again)", file=sys.stderr)
            return cap.parse_srt(srt.read_text(encoding="utf-8")), "srt", str(srt)
        return tr.transcribe(a.source, srt, model=a.whisper_model, language=a.language), "srt", str(srt)
    if info.subtitle_stream_index is not None:
        return cap.parse_srt(cap.extract_embedded_srt(a.source, info.subtitle_stream_index)), "embedded", None
    raise RuntimeError("no captions in the source; pass --srt FILE or --transcribe (needs --extra whisper)")


def load_words(a: argparse.Namespace, srt_path: str | None) -> list[wordsmod.Word]:
    """Word timings from --words, else the `.words.json` next to the SRT
    (what --transcribe writes), else none: embedded Meet captions have no words."""
    path = Path(a.words) if getattr(a, "words", None) else None
    if path is None and srt_path:
        sibling = wordsmod.words_path(srt_path)
        if sibling.is_file():
            path = sibling
    if path is None:
        return []
    words = wordsmod.load_words(path)
    print(f"words: {len(words)} timed words from {path}", file=sys.stderr)
    return words


def add_speakers(a: argparse.Namespace, cues: list[cap.Cue]) -> list[cap.Cue]:
    """--speakers: best effort by design (speakers.py); only a missing file is fatal."""
    if not getattr(a, "speakers", None):
        return cues
    text = Path(a.speakers).read_text(encoding="utf-8", errors="replace")
    try:
        offset = spk.parse_clock(a.speakers_offset)
        unlabelled = sum(1 for c in cues if not c.speaker)
        cues, n = spk.align(cues, spk.parse_gemini(text), offset=offset)
        print(f"speakers: labelled {n} of {unlabelled} unlabelled cues from {a.speakers} (offset {offset:g} s)",
              file=sys.stderr)
    except Exception as e:  # noqa: BLE001 - alignment must never sink the run
        print(f"speakers: skipped ({e})", file=sys.stderr)
    return cues


def cmd_plan(a: argparse.Namespace) -> int:
    info = probemod.probe(a.source)
    lo, hi = planmod.PRESET_BOUNDS[a.preset]
    min_s = a.min_seconds if a.min_seconds is not None else lo
    max_s = a.max_seconds if a.max_seconds is not None else hi
    out_path = Path(a.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cues, captions_kind, srt_path = load_cues(a, info, out_path.parent)

    windows = sel.best_windows(cues, a.request, min_s, max_s, max_clips=a.max_clips)
    if not windows:
        print("clipbot: nothing matched the request within the length bounds", file=sys.stderr)
        return 3

    summary_path = out_path.with_name("summary.md") if a.summary else None
    plan = planmod.build_plan(
        info, windows, out_dir=str(out_path.parent), preset=a.preset,
        captions_kind=captions_kind, srt_path=srt_path,
        summary_path=str(summary_path) if summary_path else None,
    )
    planmod.validate(plan)
    out_path.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    if summary_path:
        md = summ.to_markdown(
            Path(a.source).stem, info.path, info.duration_seconds, cues,
            plan=plan, focus=sel.keywords(a.request),
        )
        summary_path.write_text(md, encoding="utf-8")
    for c in plan["clips"]:
        s = c["segments"][0]
        print(f"{c['id']}\t{s['start']:.1f}-{s['end']:.1f}s\t{c['takeaway']}")
    print(f"plan written: {out_path}")
    if summary_path:
        print(f"summary written: {summary_path}")
    return 0


def cmd_summarize(a: argparse.Namespace) -> int:
    info = probemod.probe(a.source)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cues, _, _ = load_cues(a, info, out.parent)
    cues = add_speakers(a, cues)
    plan = json.loads(Path(a.plan).read_text(encoding="utf-8")) if a.plan else None
    md = summ.to_markdown(a.title or Path(a.source).stem, info.path, info.duration_seconds, cues, plan=plan)
    out.write_text(md, encoding="utf-8")
    print(f"summary written: {out}")
    return 0


def cmd_outline(a: argparse.Namespace) -> int:
    info = probemod.probe(a.source)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cues, _, _ = load_cues(a, info, out.parent)
    cues = add_speakers(a, cues)
    md = outl.outline_markdown(
        a.title or Path(a.source).stem, info.path, info.duration_seconds, cues, block_seconds=a.block_seconds
    )
    out.write_text(md, encoding="utf-8")
    print(f"outline written: {out} ({len(cues)} cues, {len(outl.blocks(cues, a.block_seconds))} blocks)")
    print("moments skeleton (fill it and pass to `clipbot reel --moments`):")
    print(outl.skeleton_json())
    return 0


def _hms(t: float) -> str:
    """h:mm:ss.s — tenths matter once cuts land on word edges."""
    t = max(0.0, t)
    h, rem = divmod(int(t), 3600)
    m, s = divmod(rem, 60)
    return f"{h:d}:{m:02d}:{s + (t - int(t)):04.1f}"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'s' if n != 1 else ''}"


def _cut_summary(rep: cuts.CutReport) -> str:
    if rep.intact:
        return rep.note
    kept = f"; {_plural(rep.embedded, 'filler')} kept (no pause beside {'it' if rep.embedded == 1 else 'them'})" if rep.embedded else ""
    if not rep.removed_seconds:
        return "nothing to cut" + kept
    parts = []
    if rep.fillers:
        parts.append(_plural(rep.fillers, "filler"))
    if rep.silence_seconds:
        parts.append(f"{rep.silence_seconds:.1f} s silence")
    return f"-{rep.removed_seconds:.1f} s ({', '.join(parts)}) -> {_plural(len(rep.segments), 'segment')}{kept}"


def require_tesseract() -> None:
    if not shutil.which("tesseract"):
        raise RuntimeError("name strips: tesseract (OCR) not found on PATH; brew install tesseract")


def apply_name_strips(plan: dict, plan_path: Path, source: str, people: dict[str, str],
                      cuts_file: str | None = None, threshold: float = nsmod.SCENE_THRESHOLD) -> list[dict]:
    """Name strips (namestrips.py) into `plan`, in place, from what the video shows. Camera
    cuts come from `cuts_file`, else `camera-cuts.txt` next to the plan, else are detected
    and saved there."""
    require_tesseract()
    found = None
    if cuts_file:  # given by hand: used as written
        found = nsmod.load_cuts(cuts_file)
    else:
        cache, key = plan_path.parent / "camera-cuts.txt", nsmod.cuts_key(source, threshold)
        if cache.is_file():
            found = nsmod.load_cuts(cache, key)  # None when saved for another video or threshold
        if found is None:
            print(f"name strips: finding camera cuts in {source} (one pass over the video)", file=sys.stderr)
            found = nsmod.detect_cuts(source, threshold)
            nsmod.save_cuts(cache, found, key)
    spans = [(float(s["start"]), float(s["end"])) for c in plan["clips"] for s in c["segments"]]
    duration = float(plan["source"].get("duration_seconds") or max(b for _, b in spans))
    def read(t: float) -> str:
        return nsmod.read_name_tag(source, t)

    shots = nsmod.shots_on_camera(found, duration, spans, people, read=read)
    report = nsmod.place_strips(plan, shots, people, confirm=lambda t: nsmod.match_name(read(t), people))
    for row in report:
        print(f"name strip\t{row['name']}\t{_hms(row['start'])}-{_hms(row['end'])}\t{row['clip']}", file=sys.stderr)
    missing = sorted(set(people) - {row["name"] for row in report})
    if missing:
        print(f"name strips: never on camera long enough: {', '.join(missing)}", file=sys.stderr)
    return report


def cmd_name_strips(a: argparse.Namespace) -> int:
    """Add name strips to an existing plan (a reel or a full session), in place."""
    plan_path = Path(a.plan)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    planmod.validate(plan)
    framing = framingmod.load_framing(a.framing)
    if not framing.people:
        raise ValueError(f'{a.framing}: no "people" to name (see clipbot/framing.py)')
    report = apply_name_strips(plan, plan_path, a.cuts_from or plan["source"]["path"], framing.people,
                               a.cuts, a.scene_threshold)
    planmod.validate(plan)
    plan_path.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    print(f"plan updated: {plan_path} ({len(report)} name strips; render it again)")
    return 0


def cmd_reel(a: argparse.Namespace) -> int:
    minutes = a.minutes if a.minutes is not None else 4.0  # target is advisory
    # The framing file, the style and the theme's name are read first: a typo in one of them must
    # not cost the transcription, the silence scan or the redaction below. (A theme's own keys,
    # such as aoi's episode, are cliprender's to check; it does so before its first encode.)
    # --framing FILE (framing.py) overrides the flags below wherever it says something; the
    # card seconds it sets are in place before the runtime line is computed.
    framing = framingmod.load_framing(a.framing) if a.framing else None
    # A style (styles.py) supplies the music and the transition; --style beats the framing file's
    # "style", and an explicit --music / --transition / framing transition beats the style.
    style_name = a.style or (framing.style if framing else None)
    style = stylesmod.load(style_name) if style_name else None
    # A theme (themes.py) is the renderer's look; --theme beats the framing file's "theme". An
    # empty --theme (an unset shell variable) is an error, not "no theme".
    if a.theme is not None:
        theme_spec, where = themesmod.check_spec(a.theme, "--theme"), "--theme"
    else:
        theme_spec, where = (framing.theme if framing else None), f"{a.framing}.theme"
    theme = themesmod.resolve(theme_spec, where) if theme_spec else None
    if framing and framing.people:
        require_tesseract()  # before the transcript and the moments, not after them
    info = probemod.probe(a.source)
    out_path = Path(a.out)
    out_dir = out_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    cues, captions_kind, srt_path = load_cues(a, info, out_dir)
    cues = add_speakers(a, cues)
    if not cues:
        print("clipbot: the transcript is empty", file=sys.stderr)
        return 2
    words = load_words(a, srt_path)
    snapper = reelmod.snapper_for(cues, words)  # word edges with --words / --transcribe, cue sentences without

    low, _, high = reelmod.target_band(minutes)
    moments: list[reelmod.Moment] = []
    how = "heuristic"
    if a.moments:
        specs = json.loads(Path(a.moments).read_text(encoding="utf-8"))
        if not isinstance(specs, list) or not specs:
            raise ValueError(f"{a.moments}: expected a non-empty JSON list of moments")
        moments = reelmod.moments_from_specs(specs, cues, snapper=snapper, base=Path(a.moments).resolve().parent)
        how = f"--moments {a.moments}"
    elif a.llm:
        if not llm.has_credentials():
            print("llm: ANTHROPIC_API_KEY is not set; using the heuristic selector", file=sys.stderr)
        else:
            try:
                specs = llm.propose_moments(
                    outl.transcript_text(cues), minutes=minutes, duration=info.duration_seconds,
                    log=lambda msg: print(msg, file=sys.stderr),
                )
                moments = reelmod.fit_moments(reelmod.moments_from_specs(specs, cues, snapper=snapper), minutes)
                if len(moments) < reelmod.MIN_MOMENTS:
                    raise RuntimeError(f"the model proposed only {len(moments)} usable moments")
                how = f"llm ({llm.MODEL})"
            except Exception as e:  # noqa: BLE001 - documented: any failure -> heuristic
                print(f"llm: {e}; using the heuristic selector", file=sys.stderr)
                moments = []
    hand_picked = bool(moments)
    if not moments:
        moments = reelmod.pick_moments(cues, minutes, preset=a.preset, snapper=snapper)
    if not moments:
        print("clipbot: could not find any usable moments", file=sys.stderr)
        return 3
    moments, notes = reelmod.resolve_overlaps(moments, info.duration_seconds)
    for note in notes:
        print(f"snap: {note}", file=sys.stderr)
    if not moments:
        print("clipbot: no moment lies inside the source", file=sys.stderr)
        return 3

    # Lead/tail air, then filler + pause removal (cuts.py). A pause is a gap between words that
    # the audio confirms is silent (silence.py); without word timings the audio is all there is.
    # Every silence of at least cuts.MIN_PAUSE is collected (fillers and the moments' edges anchor
    # to those; --max-silence decides which are shortened), out past the moments' edges so the pause
    # beside a first or last word is seen whole (reel.detection_spans).
    silences: list[list[tuple[float, float]]] | None = None  # None: audio not checked
    if not a.keep_fillers:
        spans = reelmod.detection_spans(moments, lead=a.lead_seconds, tail=a.tail_seconds, duration=info.duration_seconds)
        try:
            silences = silence.detect_silences(info.path, spans, min_seconds=min(cuts.MIN_PAUSE, a.max_silence))
        except RuntimeError as e:
            print(f"cuts: silence detection skipped ({e}); "
                  + ("pauses follow the word timing alone" if words else "pauses are kept"), file=sys.stderr)
        if not words:
            print("cuts: no word timestamps (--words FILE, or --transcribe writes them); fillers kept, "
                  "only pauses longer than the limit are shortened", file=sys.stderr)
    moments, reports = reelmod.cut_moments(
        moments, words, silences, lead=a.lead_seconds, tail=a.tail_seconds, duration=info.duration_seconds,
        fillers=bool(words) and not a.keep_fillers, pauses=not a.keep_fillers,
        max_silence=a.max_silence, keep_pause=a.keep_pause,
    )
    if a.keep_fillers:
        reports = []  # padded only: nothing to report per moment

    # --redact (redact.py): blur private details on screen in a copy of the source, read only where
    # the reel shows it (the final keep-lists), and point the plan at the copy. Fails closed.
    plan_info = info
    if a.redact:
        shown = [seg for m in moments
                 for seg in reelmod.segments_for(m, lead=a.lead_seconds, tail=a.tail_seconds, duration=info.duration_seconds)]
        try:
            copy, _ = redactmod.run(
                info.path, a.redact, shown, out_dir, terms_file=a.redact_terms, every=a.redact_every,
                duration=info.duration_seconds, ocr=a.redact_ocr, allow_large=a.allow_large_blur,
                log=lambda msg: print(msg, file=sys.stderr),
            )
        except Exception:
            if out_path.is_file():
                print(f"redact: {out_path} is left from an earlier run and is NOT redacted", file=sys.stderr)
            raise
        if copy:
            plan_info = dataclasses.replace(info, path=str(copy))

    given = None
    if a.takeaways:
        given = Path(a.takeaways).read_text(encoding="utf-8").splitlines()
    takeaways = reelmod.takeaway_lines(moments, cues, given=given, hand_picked=hand_picked)

    has_music = bool(a.music) or bool(style and style.music)
    if framing and not has_music and (framing.music_gain_db is not None or framing.music_fade_seconds is not None):
        print(f"framing: music settings in {a.framing} ignored (no --music)", file=sys.stderr)
    title = a.title or Path(a.source).stem
    date = a.date or datetime.date.fromtimestamp(Path(a.source).stat().st_mtime).isoformat()
    summary_path = out_dir / "summary.md"
    plan = reelmod.build_reel_plan(
        plan_info, moments, out_dir=str(out_dir), title=title, date=date, preset=a.preset,
        captions_kind=captions_kind, srt_path=srt_path, summary_path=str(summary_path),
        lead=a.lead_seconds, tail=a.tail_seconds, takeaways=takeaways, transition=a.transition or "dip",
        music=planmod.contract_path(a.music) if a.music else None, framing=framing,
    )
    if style:
        reel = plan["output"]["reel"]
        if style.transition and a.transition is None and not (framing and framing.transition_kind):
            reel["transition"] = stylesmod.plan_transition(style)
        if not a.music:  # scored last: the cues are cut to the cards and the transition as they now stand
            music, note = scoremod.style_music(
                plan, style, out_dir, gain_db=framing.music_gain_db if framing else None,
                fade_seconds=framing.music_fade_seconds if framing else None,
                at=framing.music_at if framing else None,
            )
            if music:
                reel["music"] = music
            print(note, file=sys.stderr)
            if framing and framing.music_fade_seconds is not None and style.music and style.music["kind"] == "cues":
                print(f"framing: music_fade_seconds in {a.framing} ignored: a cue style carries its own fades",
                      file=sys.stderr)
    if framing and framing.people:
        # The standard look (namestrips.py): a name strip the first time each person is on camera.
        apply_name_strips(plan, out_path, info.path, framing.people)
    planmod.validate(plan)
    title = plan["output"]["reel"]["intro"]["title"]  # what the viewer sees, framing applied
    out_path.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    theme_path = themesmod.record(out_path, theme, log=lambda msg: print(msg, file=sys.stderr))
    moments_path = out_dir / "moments.json"
    moments_path.write_text(json.dumps([m.spec() for m in moments], indent=2) + "\n", encoding="utf-8")
    summary_path.write_text(
        summ.to_markdown(title, info.path, info.duration_seconds, cues, plan=plan), encoding="utf-8"
    )
    for n, m in enumerate(moments, 1):
        print(f"{n}\t[{outl.clock(m.start)}-{outl.clock(m.end)}]\t{m.lesson or m.title}\t{m.why}")
        detail = []
        if m.requested and (abs(m.requested[0] - m.start) > 0.05 or abs(m.requested[1] - m.end) > 0.05):
            detail.append(f"asked {_hms(m.requested[0])}-{_hms(m.requested[1])} -> snapped {_hms(m.start)}-{_hms(m.end)}")
        if reports:
            detail.append(f"cuts: {_cut_summary(reports[n - 1])}")
        if detail:
            print("\t\t" + " · ".join(detail))
    total = reelmod.plan_runtime(plan)  # intro + opening + cards + kept + closing + outro, as on the intro card
    shown = summ._ts(round(total))
    removed = sum(r.removed_seconds for r in reports)
    cut_line = ""
    if reports:
        fillers = sum(r.fillers for r in reports)
        embedded = sum(r.embedded for r in reports)
        sil = sum(r.silence_seconds for r in reports)
        cut_line = f"; cuts removed {removed:.1f} s ({fillers} fillers, {sil:.1f} s silence)"
        if embedded:
            cut_line += f"; {_plural(embedded, 'filler')} kept: no pause beside {'it' if embedded == 1 else 'them'} to cut in"
    if a.minutes is None and how.startswith("--moments"):
        print(f"reel: {len(moments)} moments via {how}; runtime {shown} incl. all cards{cut_line} "
              "(length follows your moments; pass --minutes for a ±20% target check)")
    else:
        band = "within" if low <= total <= high else "OUTSIDE"
        print(f"reel: {len(moments)} moments via {how}; runtime {shown} incl. all cards{cut_line} "
              f"({band} {minutes:g} min ±20%, best effort)")
    print(f"plan written: {out_path}")
    print(f"moments written: {moments_path}")
    print(f"summary written: {summary_path}")
    if theme_path:
        print(f"theme written: {theme_path} ({theme['theme']}; cliprender --theme {theme_path} renders this look again)")
    if a.render:
        return render(out_path, theme=theme_path)
    return 0


def cmd_styles(a: argparse.Namespace) -> int:
    """List the style packs: name, title, music and transition, then the description."""
    styles = stylesmod.available()
    if not styles:
        print(f"no styles installed in {stylesmod.STYLES_DIR}")
        return 0
    for s in styles:
        print(f"{s.name}\t{s.title}\t{s.music_label}\t{s.transition_label}")
        if s.description:
            print(f"\t{s.description}")
    print('use: clipbot reel --style NAME ...  (or "style": "NAME" in the --framing file)')
    return 0


def cmd_score(a: argparse.Namespace) -> int:
    """Re-score an existing plan: write its music for a style and point the plan at it.
    For a plan whose cards or transition were edited by hand after `clipbot reel` wrote it."""
    path = Path(a.plan)
    plan = json.loads(path.read_text(encoding="utf-8"))
    planmod.validate(plan)  # a broken plan is the error to report, not whatever scoring trips over
    reel = plan["output"].get("reel")
    if not reel:
        print("clipbot: the plan has no output.reel to score", file=sys.stderr)
        return 2
    music, note = scoremod.style_music(plan, stylesmod.load(a.style), path.parent, gain_db=a.gain_db, at=a.music_at)
    if music:
        reel["music"] = music
    else:
        reel.pop("music", None)
    planmod.validate(plan)
    path.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    print(note)
    print(f"plan updated: {path}")
    return 0


def cmd_audit_plan(a: argparse.Namespace) -> int:
    """Measure the audio on both sides of every segment edge (audit.py). Exit 1
    when any edge has speech on both sides, so the check works in a script."""
    plan = json.loads(Path(a.plan).read_text(encoding="utf-8"))
    words = wordsmod.load_words(a.words) if a.words else None
    readings = auditmod.audit_plan(plan, a.audio, window=a.window_ms / 1000.0, words=words)
    print(auditmod.report(readings, threshold_db=a.threshold_db, window=a.window_ms / 1000.0, show_all=a.all))
    return 1 if auditmod.offenders(readings, a.threshold_db) else 0


def cmd_storyboard(a: argparse.Namespace) -> int:
    """A plan as a storyboard page (storyboard.py): scenes, speakers, words, slides, audio."""
    from . import storyboard as sb

    plan = json.loads(Path(a.plan).read_text(encoding="utf-8"))
    planmod.validate(plan)
    caps = plan["source"].get("captions") or {}
    srt = a.srt or (caps.get("path") if caps.get("kind") == "srt" else None)
    if srt:
        cues = cap.parse_srt(Path(srt).read_text(encoding="utf-8"))
    else:
        cues = cap.parse_srt(cap.extract_embedded_srt(plan["source"]["path"]))
    cues = add_speakers(a, cues)
    words = wordsmod.load_words(a.words) if a.words else None
    page = sb.build(plan, cues, words=words, source=a.thumbs_from or plan["source"]["path"], title=a.title,
                    notes=a.note or [])
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    print(f"storyboard written: {out}")
    return 0


def cmd_redact(a: argparse.Namespace) -> int:
    """Blur private details on screen in a copy of the source (redact.py). With
    --plan, only the plan's segments are read and the plan is pointed at the copy;
    without it the whole recording is read (slow: one frame every --every seconds)."""
    info = probemod.probe(a.source)
    plan_path = Path(a.plan) if a.plan else None
    if plan_path:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        planmod.validate(plan)
        named = plan["source"]["path"]
        # the plan names this recording, or the redacted copy an earlier run made of it
        if named not in (planmod.contract_path(a.source), planmod.contract_path(redactmod.redacted_path(
                a.source, Path(a.out_dir) if a.out_dir else plan_path.parent))):
            raise ValueError(f"{plan_path} is a plan for {named}, not {a.source}")
        spans = [(s["start"], s["end"]) for c in plan["clips"] for s in c["segments"]]
        out_dir = Path(a.out_dir) if a.out_dir else plan_path.parent
        every = a.every if a.every is not None else redactmod.EVERY_SECONDS
    else:
        spans = [(0.0, info.duration_seconds)]
        out_dir = Path(a.out_dir) if a.out_dir else Path(a.source).parent
        every = a.every if a.every is not None else 2.0
    copy, redactions = redactmod.run(
        info.path, a.redact, spans, out_dir, terms_file=a.terms, every=every,
        duration=info.duration_seconds, ocr=a.ocr, allow_large=a.allow_large_blur,
        log=lambda msg: print(msg, file=sys.stderr),
    )
    for r in redactions:
        print(f"{_hms(r.start)}-{_hms(r.end)}\t{r.box[0]},{r.box[1]} {r.box[2]}x{r.box[3]}\t{r.why or 'manual'}")
    if not copy:
        print("nothing to blur; the source is used as is")
        return 0
    print(f"redacted copy: {copy}")
    if plan_path:
        plan["source"]["path"] = planmod.contract_path(copy)
        planmod.validate(plan)
        plan_path.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
        print(f"plan updated: {plan_path} (render it again)")
    return 0


def render(plan_path: Path, theme: Path | None = None) -> int:
    """Hand the plan to Ramsey's renderer in its own project and echo what it reports.
    `theme` is a theme file for `cliprender --theme` (themes.record writes it)."""
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv not found on PATH; run: uv run --project render cliprender <plan> --root <repo>")
    cmd = [uv, "run", "--project", "render"]
    try:
        kind = json.loads(plan_path.read_text(encoding="utf-8"))["output"]["reel"]["transition"]["kind"]
    except (OSError, KeyError, TypeError, ValueError):  # unreadable here: the renderer reports it properly
        kind = None
    if kind == "module":  # a code-drawn transition needs numpy in the renderer (render/pyproject.toml)
        cmd += ["--extra", "styles"]
    cmd += ["cliprender", str(plan_path.resolve()), "--root", str(planmod.REPO_ROOT), "--overwrite"]
    if theme is not None:
        cmd += ["--theme", str(Path(theme).resolve())]
    print("render: " + subprocess.list2cmdline(cmd), file=sys.stderr)
    print("render: probing the source and cutting clips; on a 1-2 h recording the first clip line "
          "can take a few minutes and the whole reel about ten", file=sys.stderr)
    # `uv run --project bot` exports VIRTUAL_ENV=bot/.venv; the nested uv for render/
    # would warn about it on every run. The renderer must resolve its own venv.
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    reel_path = None
    with subprocess.Popen(cmd, cwd=planmod.REPO_ROOT, env=env, stdout=subprocess.PIPE, text=True,
                          encoding="utf-8", errors="replace") as proc:
        assert proc.stdout is not None
        for line in proc.stdout:  # stream: clip encodes take a while on a long source
            print(line, end="")
            if line.startswith("reel\t"):
                reel_path = line.rstrip("\n").split("\t")[1]
    if proc.returncode:
        print(f"render: cliprender exited {proc.returncode}", file=sys.stderr)
        return proc.returncode
    if reel_path:
        print(f"reel written: {reel_path}")
    else:
        print("render: clips written; this renderer did not report a reel (render/ reel support pending)")
    return 0


def add_caption_args(p: argparse.ArgumentParser, speakers: bool = True) -> None:
    p.add_argument("--srt", default=None, help="sidecar SRT when the source has no captions")
    p.add_argument("--words", default=None,
                   help="word timings JSON [{start,end,word}] for --srt (--transcribe writes <name>.words.json itself)")
    p.add_argument("--transcribe", action="store_true",
                   help="no captions? transcribe with faster-whisper (uv ... --extra whisper); SRT is kept next to --out")
    p.add_argument("--whisper-model", default="base", help="faster-whisper model size (default: base)")
    p.add_argument("--language", default=None, help="language code for --transcribe (default: auto)")
    if speakers:
        p.add_argument("--speakers", default=None, help="Gemini 'Notes by Gemini' transcript to take speaker names from")
        p.add_argument("--speakers-offset", default="0",
                       help="subtract this from the notes' clock (seconds or h:mm:ss) when it started before the video")


def cmd_check_redaction(a: argparse.Namespace) -> int:
    """OCR a rendered reel or clip and list private details still readable (redact.leak_check)."""
    terms = redactmod.compile_terms(Path(a.terms).read_text(encoding="utf-8").splitlines()) if a.terms else []
    frames, hits = redactmod.leak_check(a.video, terms=terms, every=a.every, ocr=a.ocr, min_length=a.min_length,
                                        log=lambda msg: print(msg, file=sys.stderr))
    for t, why, text in hits:
        print(f"{_hms(t)}\t{why}\t{text}")
    if hits:
        print(f"check: {len(hits)} private detail(s) still readable in {a.video}; add boxes or terms and redact "
              "again (false alarms: raise --min-length or tighten the term)", file=sys.stderr)
        return 1
    print(f"check: nothing private readable in {frames} frames of {a.video} (a person still watches it before sharing)")
    return 0


def cmd_check_coverage(a: argparse.Namespace) -> int:
    """Compare a masked copy or a finished cut with the original: how much of the shared screen is hidden (sharearea.py)."""
    samples = sharemod.compare(a.original, a.video, offset=a.offset, every=a.every, seconds=a.seconds)
    shared = [s for s in samples if s.sharing]
    if not shared:
        print(f"coverage: no shared screen in {a.video}; the whole frame was measured")
    for label, group in (("shared screen", shared), ("whole frame, nobody sharing", [s for s in samples if not s.sharing])):
        if group:
            worst = max(group, key=lambda s: s.hidden)
            over = sum(s.hidden > a.limit for s in group) / len(group)
            print(f"{label}: {len(group) * a.every / 60:.1f} min, over {a.limit:.0%} hidden in {over:.0%} of it, "
                  f"worst {worst.hidden:.0%} at {_hms(worst.t)}")
    found = sharemod.too_much(samples, a.limit, every=a.every)
    for start, end, share in found:
        print(f"{_hms(start)}-{_hms(end)}\tup to {share:.0%} hidden")
    if found:
        print(f"coverage: {a.video} hides more than {a.limit:.0%} of the screen in {len(found)} stretch(es); blur the "
              "private words, not the screen (docs/redaction.md)", file=sys.stderr)
        return 1
    print(f"coverage: never over {a.limit:.0%} hidden for {sharemod.MIN_SECONDS:g} s in {len(samples)} frames")
    return 0


OCR_HELP = ("OCR for auto/text: vision (Apple Vision: macOS and the vision extra; reads small shared-screen "
            "text), tesseract (on PATH), or auto (default): vision when it loads, else tesseract")


LARGE_HELP = (f"apply the blur even where it covers more than {redactmod.LARGE_SHARE:.0%}% of the shared screen "
              "(refused by default: blur the private words, not the screen; docs/redaction.md)")


def add_redact_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--redact", nargs="?", const="auto", default=None, metavar="auto|text|FILE",
                   help="blur private details on screen in a redacted copy of the source the plan then names: "
                        "auto, the default when --redact has no value (OCR: the private words only: e-mail addresses, "
                        "phone numbers, keys, card numbers, money, record links, --redact-terms), text (every line of "
                        "text) or a redactions.json [{start, end, box: [x, y, w, h], why}]. auto/text need OCR (--redact-ocr)")
    p.add_argument("--redact-terms", default=None,
                   help="text file, one name or phrase per line (re: for a regex), blurred too with --redact auto")
    p.add_argument("--redact-ocr", default="auto", choices=redactmod.OCR_ENGINES,
                   help=OCR_HELP)
    p.add_argument("--redact-every", type=float, default=redactmod.EVERY_SECONDS,
                   help=f"seconds between the frames --redact auto/text reads inside each moment (default {redactmod.EVERY_SECONDS:g})")
    p.add_argument("--allow-large-blur", action="store_true", help=LARGE_HELP)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="clipbot", description="request -> edit plan")
    sub = p.add_subparsers(dest="cmd", required=True)

    pp = sub.add_parser("plan", help="produce a validated edit plan for one request")
    pp.add_argument("--source", required=True)
    pp.add_argument("--request", required=True, help="what the clip should be about")
    pp.add_argument("--out", default="out/plan.json")
    pp.add_argument("--preset", default="internal", choices=sorted(planmod.PRESET_BOUNDS))
    pp.add_argument("--min-seconds", type=float, default=None)
    pp.add_argument("--max-seconds", type=float, default=None)
    pp.add_argument("--max-clips", type=int, default=1)
    add_caption_args(pp, speakers=False)
    pp.add_argument("--summary", action="store_true", help="also write summary.md next to the plan")
    pp.set_defaults(fn=cmd_plan)

    ps = sub.add_parser("summarize", help="write executive summary + full transcript markdown")
    ps.add_argument("--source", required=True)
    add_caption_args(ps)
    ps.add_argument("--plan", default=None, help="edit plan JSON to list clips from")
    ps.add_argument("--title", default=None)
    ps.add_argument("--out", default="out/summary.md")
    ps.set_defaults(fn=cmd_summarize)

    po = sub.add_parser("outline", help="timestamped transcript in 30 s blocks + a moments skeleton")
    po.add_argument("--source", required=True)
    add_caption_args(po)
    po.add_argument("--title", default=None)
    po.add_argument("--block-seconds", type=int, default=outl.BLOCK_SECONDS)
    po.add_argument("--out", default="out/outline.md")
    po.set_defaults(fn=cmd_outline)

    pr = sub.add_parser("reel", help="N-minute summary reel plan: intro + chapter cards + moments + takeaways")
    pr.add_argument("--source", required=True)
    pr.add_argument("--minutes", type=float, default=None,
                    help="target reel length incl. cards (±20 %%, best effort; default 4). With --moments the reel is as long as your moments")
    pr.add_argument("--out", default="out/reel/plan.json")
    pr.add_argument("--preset", default="internal", choices=sorted(planmod.PRESET_BOUNDS))
    add_caption_args(pr)
    pr.add_argument("--moments", default=None,
                    help="JSON list of {start,end,title,lesson,context,lines,why}; see clipbot outline")
    pr.add_argument("--llm", action="store_true", help="pick moments with Claude when ANTHROPIC_API_KEY is set")
    pr.add_argument("--title", default=None, help="intro slide title (default: source file stem)")
    pr.add_argument("--date", default=None, help="'Recorded' date on the intro (default: source file date)")
    pr.add_argument("--takeaways", default=None,
                    help="text file, one takeaway per line, for the closing cards (default: the moments' lessons)")
    pr.add_argument("--framing", default=None,
                    help="JSON {title, date, what_you_will_learn, takeaways, outro, *_seconds, music_gain_db, "
                         "music_fade_seconds, transition, style, theme, ...}: the cards around the moments, "
                         "overriding the flags (clipbot/framing.py)")
    pr.add_argument("--keep-fillers", action="store_true",
                    help="do not cut filler words or long pauses inside moments")
    pr.add_argument("--max-silence", type=float, default=cuts.MAX_SILENCE,
                    help=f"pauses longer than this many seconds are shortened (default {cuts.MAX_SILENCE})")
    pr.add_argument("--keep-pause", type=float, default=cuts.KEEP_PAUSE,
                    help=f"what a shortened pause becomes, in seconds (default {cuts.KEEP_PAUSE}; needs word timings)")
    pr.add_argument("--lead-seconds", type=float, default=cuts.LEAD_SECONDS,
                    help=f"air before the first word of a moment (default {cuts.LEAD_SECONDS})")
    pr.add_argument("--tail-seconds", type=float, default=cuts.TAIL_SECONDS,
                    help=f"air after the last word of a moment (default {cuts.TAIL_SECONDS})")
    pr.add_argument("--transition", default=None, choices=["cut", "dip", "dissolve"],
                    help="join between cards and clips (default: the style's, else dip 0.4 s)")
    pr.add_argument("--style", default=None,
                    help="style pack: music scored to the cards plus a transition (`clipbot styles` lists them; "
                         "a style directory also works)")
    pr.add_argument("--music", default=None,
                    help="music bed under the cards (audio file you have the rights to; see contract/README.md)")
    pr.add_argument("--theme", default=None, metavar="NAME|FILE",
                    help="the renderer's look for cards, captions and labels: a theme name (aoi) or a theme JSON "
                         'file ({"theme": "aoi", "episode": "04", "date": "..."}). Written next to the plan as '
                         "<plan>.theme.json and passed to cliprender by --render (clipbot/themes.py)")
    add_redact_args(pr)
    pr.add_argument("--render", action="store_true", help="also run cliprender on the plan")
    pr.set_defaults(fn=cmd_reel)

    psb = sub.add_parser("storyboard", help="a plan as one review page: every scene, who talks, what is said, the audio")
    psb.add_argument("--plan", required=True)
    psb.add_argument("--out", required=True, help="the HTML page to write")
    psb.add_argument("--srt", default=None, help="captions (default: the plan's)")
    psb.add_argument("--words", default=None, help="word timings JSON, for exact quotes")
    psb.add_argument("--speakers", default=None, help="Gemini notes, to name who talks (see reel --speakers)")
    psb.add_argument("--speakers-offset", default="0")
    psb.add_argument("--thumbs-from", default=None, help="take frames from this video instead (e.g. a redacted copy)")
    psb.add_argument("--title", default=None)
    psb.add_argument("--note", action="append", help="a line for the 'decisions for review' box at the top (repeatable)")
    psb.set_defaults(fn=cmd_storyboard)

    pns = sub.add_parser("name-strips", help="name + title strips the first time each person is on camera")
    pns.add_argument("plan", help="edit plan JSON to update in place (a reel or a full session)")
    pns.add_argument("--framing", required=True, help='framing JSON with "people": {"Name": "Title, Company"}')
    pns.add_argument("--cuts", default=None, help="camera cuts file (default: camera-cuts.txt next to the plan)")
    pns.add_argument("--cuts-from", default=None,
                     help="read cuts and name tags in this video instead (the original when the plan points at a blurred copy)")
    pns.add_argument("--scene-threshold", type=float, default=nsmod.SCENE_THRESHOLD)
    pns.set_defaults(fn=cmd_name_strips)

    prd = sub.add_parser("redact", help="blur private details on screen in a copy of the source (and point a plan at it)")
    prd.add_argument("--source", required=True)
    prd.add_argument("--redact", default="auto", metavar="auto|text|FILE",
                     help="auto (the default): OCR the frames and blur the private words only: e-mail addresses, phone "
                          "numbers, keys, card numbers, money, record links and --terms; text: blur every line of text; "
                          "FILE: redactions.json [{start, end, box: [x, y, w, h], why}]")
    prd.add_argument("--allow-large-blur", action="store_true", help=LARGE_HELP)
    prd.add_argument("--ocr", default="auto", choices=redactmod.OCR_ENGINES,
                     help=OCR_HELP)
    prd.add_argument("--plan", default=None, help="read only this plan's segments, then point the plan at the copy")
    prd.add_argument("--terms", default=None, help="text file, one name or phrase per line (re: for a regex), to blur too")
    prd.add_argument("--every", type=float, default=None,
                     help=f"seconds between the frames read (default {redactmod.EVERY_SECONDS:g} with --plan, 2 without)")
    prd.add_argument("--out-dir", default=None,
                     help="where redactions.json and <source>.redacted.mp4 go (default: the plan's folder, else the source's)")
    prd.set_defaults(fn=cmd_redact)

    pck = sub.add_parser("check-redaction", help="OCR a rendered video and list private details still readable")
    pck.add_argument("--video", required=True, help="the rendered reel or clip")
    pck.add_argument("--terms", default=None, help="the same names file as --redact-terms / --terms")
    pck.add_argument("--every", type=float, default=0.5, help="seconds between the frames read (default 0.5)")
    pck.add_argument("--ocr", default="auto", choices=redactmod.OCR_ENGINES, help=OCR_HELP)
    pck.add_argument("--min-length", type=int, default=3,
                     help="ignore hits shorter than this many characters: OCR noise (default 3)")
    pck.set_defaults(fn=cmd_check_redaction)

    pcv = sub.add_parser("check-coverage", help="compare a masked copy or cut with the original: how much of the shared "
                                                "screen is hidden (exit 1 over the limit)")
    pcv.add_argument("--original", required=True, help="the unmasked recording")
    pcv.add_argument("--video", required=True, help="the masked copy, or a cut that only had its start or end trimmed")
    pcv.add_argument("--offset", type=float, default=0.0, help="the original's time, in seconds, at the video's 0:00 (default 0)")
    pcv.add_argument("--seconds", type=float, default=None,
                     help="how long the video is meant to be, when its end was trimmed; without it a shorter video is refused")
    pcv.add_argument("--every", type=float, default=sharemod.EVERY,
                     help=f"seconds between the frames compared (default and most: {sharemod.EVERY:g})")
    pcv.add_argument("--limit", type=float, default=redactmod.LARGE_SHARE,
                     help=f"largest share of the shared screen that may be hidden (default {redactmod.LARGE_SHARE:g})")
    pcv.set_defaults(fn=cmd_check_coverage)

    pst = sub.add_parser("styles", help="list the style packs (assets/styles/)")
    pst.set_defaults(fn=cmd_styles)

    psc = sub.add_parser("score", help="write a style's music for an existing reel plan and update the plan")
    psc.add_argument("plan", help="edit plan JSON with an output.reel (clipbot reel --out)")
    psc.add_argument("--style", required=True, help="style name or directory")
    psc.add_argument("--gain-db", type=float, default=None, help="music level under the cards (default: the style's)")
    psc.add_argument("--music-at", default=None, choices=scoremod.MUSIC_AT,
                     help="cards: a cue on every run of slides; ends: only the opening and the closing "
                          "(default: the style's, else cards)")
    psc.set_defaults(fn=cmd_score)

    pa = sub.add_parser("audit-plan", help="measure the audio on both sides of every segment edge of a plan")
    pa.add_argument("plan", help="edit plan JSON (clipbot reel --out)")
    pa.add_argument("--audio", required=True,
                    help="the source's audio: a 16-bit PCM WAV is read directly, anything else is decoded with ffmpeg")
    pa.add_argument("--words", default=None, help="word timings JSON, to name the word whisper puts at an offending edge")
    pa.add_argument("--threshold-db", type=float, default=auditmod.SPEECH_DB,
                    help=f"peak above this on both sides of an edge = the cut runs through sound (default {auditmod.SPEECH_DB:g})")
    pa.add_argument("--window-ms", type=float, default=auditmod.WINDOW * 1000,
                    help=f"milliseconds measured on each side (default {auditmod.WINDOW * 1000:g})")
    pa.add_argument("--all", action="store_true", help="print every edge, not only the offenders")
    pa.set_defaults(fn=cmd_audit_plan)

    a = p.parse_args(argv)
    tool_environment()
    for stream in (sys.stdout, sys.stderr):
        # Titles are transcript text; a Windows cp1252 console must not crash the run.
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(errors="replace")
            except (ValueError, AttributeError):
                pass
    try:
        return a.fn(a)
    except (FileNotFoundError, RuntimeError, ValueError) as e:
        print(f"clipbot: {e}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as e:
        detail = (e.stderr.decode(errors="replace") if isinstance(e.stderr, bytes) else e.stderr or "").strip()
        print(f"clipbot: {Path(str(e.cmd[0])).name} failed ({e.returncode}): {detail[-500:]}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
