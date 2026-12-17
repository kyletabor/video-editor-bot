# The Art of Intelligence video standard, v1 (2026-12-15)

The one checklist for every Pipeline AI talk video. Use it twice: when making a cut, and when checking
one. How-to detail lives in the linked pages; if one of them disagrees with this page, this page wins.

Collected from Kyle's video feedback up to 2026-12-15.

## What each talk gets

- **T1** One cleaned full talk.
- **T2** One clip of about 5 minutes **per part** of the talk (each presenter or segment), not one clip
  that tries to cover everything.
- **T3** A clip's title names only what is in that clip. (The Talk 6 clip was headed "Security Alert +
  Jim and Matt's Demos" and showed only Jim.)
- **T4** Teachable moments: things a founder who wasn't there can use.
- **T5** Slides, talking points and downloads are ready to go with it.
- **T6** Storyboard first for new work (`clipbot storyboard`), before any render.

## The 5-minute clip, in order

- **C1** Intro card: Art of Intelligence look, episode number, recording date.
- **C2** Opens on the presenter's topic, in the presenter's words. No banter; a recap of the bot never goes first.
- **C3** Name + title strip, about 5 s, at the first appearance of each presenter, panelist
  and host. Never for an audience member.
- **C4** The demo step by step. Transition slides say why the step matters. Screen big, speaker tile in the corner.
- **C5** Takeaways card.
- **C6** Clean end: a finished point, never a setup line.

## Clean cuts (clips and full talks)

- **E1** No chatter from before or after the talk.
- **E2** Never start or stop mid-word or mid-sentence.
- **E3** Trim ums and long silences.
- **E4** Cut off-topic breaks.
- **E5** True peak stays under 0 dB. `cliprender` has no limiter and leaves hot speech as it is (a known
  gap), so measure the finished file (`ffmpeg -af ebur128=peak=true`). If it's over, the verdict is fix;
  don't patch the file by hand.
- **E6** Captions are spelled right, names and product names above all.

## Privacy (how: [redaction.md](redaction.md), [full-video-masking.md](full-video-masking.md))

- **P1** On a shared screen, blur the private words, never the whole screen. Masks over more than 40% of
  **the shared screen** are refused, unless it really is private edge to edge (`--allow-large-blur`). The
  share is measured on the screen itself, not the whole video: on Talk 3 the screen was 45% of the picture,
  so a mask over nearly all of it passed the old rule.
- **P2** Hide client and customer names, money amounts, personal details, record IDs, private URLs and passwords.
- **P3** Keep bot names and avatars, tool names and generic task text readable.
- **P4** Presenter and attendee names and faces are fine in member talk videos. This does not cover
  other people named on a shared screen, or attendees' contact details.
- **P5** Masks follow the text when the screen scrolls or changes. Cut a moment that can't be covered.

In a full talk, `full-video-masking.md` may also black out the desktop **around** the shared content. That
counts toward P1's 40% too: when it goes over, show more of the desktop and blur its private words.

## Look and sound

- **L1** The `aoi` theme on every talk: cards, captions, horizon wipe.
- **L2** Links and QR codes only for public things.
- **L3** Music only under the opening and closing cards. The `aoi` style does this by itself.
- **L4** Music: "Night Driving" by HoliznaCC0 (CC0), Kyle picked 2026-12-15. It is the `aoi` style's music
  ([license](../assets/styles/aoi/music/LICENSE)). A cut with the old funk-organ theme
  needs new music in its plan, then a render: `clipbot score PLAN --style aoi`, then `cliprender`. Rendering the
  old plan alone keeps the old music. Give the closing cards 7 seconds or more together: under about 6.2 s the
  song's own ending doesn't fit and its last chord is faded out instead.

## Checking a cut

Go through the rules above one by one, on the rendered file. Reading the screen text by machine is not
enough: also look at each distinct screen at full size. For a full talk, skip only
C2, C4, C5, T2 and T3; the dated intro (C1), name strips (C3) and clean end (C6) still apply.

**Required for every cut with a shared screen: measure what the masks hide.** Compare the masked copy with
the original, frame by frame every 2 s. The render takes its picture from the masked copy, so this covers the cut:

```bash
uv run --project bot clipbot check-coverage --original talk.mp4 --video talk.redacted.mp4
```

For a finished full talk with only its start or end trimmed, give the finished file as `--video` and
`--offset` (the original's time at its 0:00, in seconds), plus `--seconds` (its length) when the end is
trimmed. A video shorter than expected is refused, so a cut-off file can't pass. Over 40% of the shared screen for 4 s or longer
is a P1 **fix**; put the listed times in the verdict. The numbers are close estimates, so also look at the
worst moment by eye.

Give one verdict:

| Verdict | When | Must say |
|---|---|---|
| **pass** | It meets every rule that applies | What you checked, and what you couldn't |
| **fix** | It breaks a rule | The rule (like P2) and the timestamps |
| **ask** | Only Kyle can judge it | One question |

Old music (L4) alone never makes a cut a "fix"; note it, so the next version is re-scored with the new track.
