# lesson-video

A [Claude Code](https://claude.com/claude-code) skill that turns a PowerPoint class deck (`.pptx`) or a PDF (textbook, class notes, revision guide) into narrated teaching videos, one MP4 per chapter.

It covers exactly the part you ask for: "pages 134 to 167" (the numbers printed on the pages, not the PDF viewer's count), "slides 5-12", "only Chapter 3" or a topic. Name nothing and it uses the whole file. If a range is unclear (a page number missing or printed twice, an unnumbered page inside it), it asks instead of guessing.

Each chapter gets animated diagrams, worked examples, "check yourself" questions, exam-style questions with mark schemes, a common-mistakes scene and a revision summary. Narration is local AI voice (Kokoro), with burned-in captions plus an `.srt` file. Videos are rendered with [HyperFrames](https://github.com/heygen-com/hyperframes).

It also checks the science: every number in the deck's examples and quizzes is recomputed, and slide errors are listed in `ERRATA.md` and taught correctly.

## Install

Copy this folder into your Claude Code skills folder:

```
git clone https://github.com/akramkaros23-cloud/lesson-video ~/.claude/skills/lesson-video
```

Then start a new Claude Code session and type `/lesson-video`, or just give Claude a `.pptx` or `.pdf` and ask for lesson videos.

## Requirements

- For decks: Windows with Microsoft PowerPoint (slide images are exported through COM)
- For PDFs: PyMuPDF (`pip install pymupdf`)
- Python 3 with `python-pptx` and Pillow
- Node 22+ and ffmpeg on PATH
- The HyperFrames Claude Code plugin
- A Kokoro voice: from [lemo-opuscar](https://github.com/lemomo-ai/lemo-opuscar) in `~/lemo-opuscar` if present, otherwise `hyperframes tts`

## What's inside

| File | What it does |
|------|--------------|
| `SKILL.md` | The instructions Claude follows: workflow, how to teach each chapter, narration and visual rules |
| `references/lesson-schema.md` | The JSON format for `course.json` and each chapter file |
| `scripts/extract.py` | Exports slide or PDF page images and `slides.json` (text, notes, printed page number, picture count) for the whole file or a range (`--pages`, `--index`); `--info` lists a PDF's chapters or a deck's slide titles |
| `scripts/test_extract.py` | Tests for PDF input, ranges and slide selection: `python scripts/test_extract.py` |
| `evals/` | Test cases for the scope rules (skill-creator / `claude plugin eval` format) |
| `scripts/build.py` | Voices each beat (cached), builds the HyperFrames project, writes subtitles, renders and checks the MP4 (loudness, black frames, optional Whisper transcript check) |

## Output

```
<project>/
  out/<chapter>.mp4 .srt   the videos
  ERRATA.md                slide errors found
  build/<chapter>/         editable HyperFrames project per chapter
```

A 4-minute chapter takes roughly 10-20 minutes to render.

## License

MIT
