# assets/

Sample clips for demos and tests. Read-only during the build (see AGENTS.md).

| File | Source | Specs |
|------|--------|-------|
| `demo-clip.mp4` | Generated sample, no real person: a drawn mock call, a synthetic tone and a made-up talk in the captions. Rebuild with `uv run --project render python scripts/make_demo_clip.py` | 72 s · 1920x1080 · 24 fps · h264 + aac · embedded captions (mov_text) · 1.2 MB |
| `music/bed.mp3` | Bennie Moten's Kansas City Orchestra, "South" (OKeh 8194, rec. 1924-11-29), US public domain; excerpt from archive.org, see `music/LICENSE` | 89 s · 44.1 kHz stereo · mp3 128 kbps · -16 LUFS · 1 s fades · 1.4 MB |
| `music/bed-alt.mp3` | Bennie Moten's Kansas City Orchestra, "Goofy Dust" (OKeh 8184, rec. 1924-11-29), US public domain; excerpt from archive.org, see `music/LICENSE` | 71 s · 44.1 kHz stereo · mp3 128 kbps · -16 LUFS · 1 s fades · 1.1 MB |

Checked in directly (no LFS) — keep total assets well under GitHub's 100 MB per-file limit.
