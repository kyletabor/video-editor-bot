# Masking a full talk video (decided 2026-12-11)

Reels and clips follow [redaction.md](redaction.md): blur the private words, keep the screen readable.
This page covers the **full** recording of a talk, the long video owners review on the site before
anything is released. Clips for review are cut **from the masked full video**, so they inherit its masks.

## The decision

*Superseded in part on 2026-12-17: see "Mask once, on the full video" below.*

Kyle and Ramsey compared the two approaches on 2026-12-11. Kyle: Ramsey's masking "was better".
Ramsey's method is now the one both agents use for full videos.

**Ramsey's method: keep the content, black out the rest of the desktop.** During a screen share, everything
outside the shared content (the browser tabs and address bar, the menu bar, other windows, the dock, the
desktop) is filled black. The slide, document or app being shown stays sharp and readable. Small extra boxes
cover anything private that remains inside the content. Where it's used, this hides accidental leaks (tabs,
notifications, bookmarks, other apps) without smearing the thing the talk is about, so it fits the
redaction.md rule. It only applies to views with a `keep` box: a view without one is shown whole, and there
the `masks` boxes are the only protection.

## The mask plan file

Each talk gets one `Talk N - Mask plan.json`, in Ramsey's format. Times are strings like `08:50.12` or
`1:02:02.911` on the **source** recording's timeline (seconds as floats in `groupedMasks`). Boxes are pixel corners `[x1, y1, x2, y2]` on the source frame.
(Read from Ramsey's Talk 3-7 plans and their rendered output; Ramsey's renderer itself is on his machine.)

```json
{
  "frameSize": [1920, 1080],
  "keepCaptions": true,
  "views": [
    {"from": "12:09.953", "to": "19:38.75", "bounds": [0, 0, 1440, 1080], "keep": [178, 300, 1076, 821]}
  ],
  "masks": [{"from": "16:14", "to": "16:31", "regions": [[175, 298, 315, 824]]}],
  "playbackCheck": ["12:16", "16:22"]
}
```

- `views`: a screen-share interval. `bounds` is the screen-share area of the call layout; `keep` is the
  content box inside it. Inside `bounds`, everything outside `keep` is filled black. No `keep` means the
  whole `bounds` stays visible.
- `masks`: extra boxes filled for an interval (a client's name, an inbox row, an e-mail address).
- `groupedMasks` (Talk 6): `{regions, intervals}`, one set of boxes reused over many intervals given in
  float seconds.
- `repairRanges`: intervals Ramsey re-checked or re-rendered by hand.
- `keepCaptions`: keep the recording's caption track. Ramsey also exports a `Private captions.vtt` for review.
- `playbackCheck`: times a person or agent looks at after rendering, at full size.

Time outside every view isn't covered by this page. Ramsey's renderer runs on his machine, and its handling
of those stretches hasn't been confirmed. Check those stretches by eye.

## Mask once, on the full video (Kyle, 2026-12-17)

Kyle: "If you're going to do masking, you should just do it once on the full video, and then you don't have to
mask the cuts because the cuts already have it." This holds even when only a clip is wanted now: the full video
will be released later too.

- Read the whole talk's screen once, before any clip is masked. Skip frames where the screen did not change and
  read every frame while it moves (scrolling, switching windows).
- Decide per item, not per area: the text reader gives the words, then each distinct item gets hide, ask or
  leave, with a short reason. Hide the item itself with a tight solid box on every frame it shows.
- Kyle or Ramsey approves the list before a masked video is released. The storyboard is where they do it.
- Keep one list per talk, in seconds of the raw recording, so any cut of that talk can use it.
- Make one mask storyboard for the full cut. A clip's storyboard repeats only the items that show in the clip.

Hiding item by item follows Kyle's 2026-12-17 masking rule: nothing is hidden unless it is on the talk's list, and
whole areas of the screen are never hidden. The rule names no exception for a screen that is private edge to edge, so
ask Kyle or Ramsey about that stretch. Where that differs from the `keep` boxes above or from redaction.md, the newer rule wins.

## Workflow (decided 2026-12-11)

- Mask the full video first, then trim it to the talk (from the speaker intro to the end of on-topic Q&A),
  then cut clips from the trimmed file. Never cut a clip from the unmasked source.
- Attendee names, faces and tiles stay visible in member talk videos (Kyle, 2026-12-14;
  [aoi-standard.md](aoi-standard.md) P4). Their email addresses and other contact details are still masked.
- After rendering, run `clipbot check-coverage` against the original ([aoi-standard.md](aoi-standard.md),
  "Checking a cut"). Blacked-out desktop counts: over 40% of the shared screen hidden is a fix.
- After rendering, look at every `playbackCheck` frame and every mask edge at full size, as redaction.md says.
- Captions and audio are not masked by this method. Review them separately before a public release.
- Review copies go to the site's `review/ai-talk-N/` folder as `full-masked-vN.mp4` and `clip-K-vN.mp4`.
