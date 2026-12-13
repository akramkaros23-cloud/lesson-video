---
name: lesson-video
description: Turn a PowerPoint (.pptx) class deck or a PDF (textbook, class notes, revision guide, worksheet) into narrated teaching videos, one MP4 per chapter, with animated diagrams, worked examples, exam-style questions, a revision summary, AI narration (local Kokoro) and burned-in plus .srt subtitles, rendered with HyperFrames. Covers exactly the pages, slides, chapter or topic the user names (e.g. "pages 134-167", "only lesson 2") and the whole file when they name none. Use when the user gives a .pptx or .pdf and wants a lesson, lecture, revision or teaching video from it (slides, a textbook chapter, class notes, a deck), or types /lesson-video.
---

# Lesson video: .pptx or .pdf → chapter videos

You are a teacher first and an animator second. The deck is the syllabus, not the script: every topic gets explained properly, worked through with numbers, checked with questions and revised at the end. Educational quality beats speed.

Scripts live in `scripts/` next to this file (`<SKILL>` below). The schema for chapter files is in `references/lesson-schema.md`: read it before writing any chapter.

## Before you start

- Ask the user (one AskUserQuestion call) only what the request leaves open: shape (default 16:9), how the chapters come out (default: chapters only), how much to render now, voice (default `bf_emma`, British; Kokoro voices: af_heart, af_nova, af_sky, am_adam, am_michael, bf_emma, bf_isabella, bm_george).
- Work in a project folder **outside Documents**, e.g. `C:\Users\<user>\lesson-video\<deck-slug>\`. Windows Controlled Folder Access blocks Node writes inside Documents.
- Needs: Python 3 with python-pptx and Microsoft PowerPoint (slide images via COM) for decks, PyMuPDF (`import pymupdf`) for PDFs, Node 22+, ffmpeg on PATH, the HyperFrames plugin. The voice comes from lemo-opuscar's Kokoro (`~/lemo-opuscar`) if present, else `hyperframes tts` (slower, one process per line).

## Workflow

1. **Scope, then extract** (see "Scope" below): `python <SKILL>/scripts/extract.py "<deck.pptx|file.pdf>" <project> [--pages 134-167 | --index 3-9]` writes `slides/slide-NNN.png`, `slides.json` (per item: `n` file position, `page` the number shown on it, title, text, notes, pictures, drawings) and `source.json` (what was selected). Read its last line and confirm the shown numbers match the request. Exit code 2 means the range could not be pinned down: ask the user, don't guess.
2. **Read everything you extracted.** Print `slides.json` (use `PYTHONIOENCODING=utf-8`), then look at every slide that has pictures or little text (many are screenshots): make 3×2 contact sheets with Pillow and Read them. Note the worked examples, practice problems (answers are often in the speaker notes) and quizzes.
3. **Plan chapters**: one idea per chapter, 3-6 minutes each. Write `<project>/course.json` (see the schema). Usually each lesson in the deck becomes 1-3 chapters, plus a final `unit-revision` chapter.
4. **Check the science** before writing: recompute every number in the deck's examples and quiz answers. Keep a list of slide errors in `<project>/ERRATA.md` (slide number, or the printed page number for a PDF; what it says, what is right) and teach the right version. Never invent data the deck does not support; mark illustrative numbers as such.
5. **Write each chapter** to `<project>/chapters/<id>.json` following "Teaching each chapter" below.
6. **Build and check**: `python <SKILL>/scripts/build.py <project> --chapter <id>` voices the beats (cached), lays out the timeline from the real audio, writes `build/<id>/` (a HyperFrames project) and `out/<id>.srt`, and runs `hyperframes check`. Fix every error in `build/<id>/check.json`; weigh the warnings.
7. **Look at it**: add `--snap` to the build to save each scene's last frame to `snap/<id>/contact-sheet*.jpg`, and Read the sheets. Check for overflow, overlaps, empty space and unreadable text, then fix the chapter JSON and rebuild (the voice is cached, so rebuilds are quick).
8. **Render**: `python <SKILL>/scripts/build.py <project> --chapter <id> --render --asr` writes `out/<id>.mp4` and checks it: duration, loudness (about -16 LUFS), black frames, and with `--asr` a Whisper transcript scored per beat (`build/<id>/asr.json`). Read the lowest beats in `asr.json` and fix real misreadings (usually a symbol Kokoro reads oddly). Whisper often drops the last words of a line followed by a long pause, and writes digits for spelled-out numbers: if a low score looks like that, transcribe that one clip from `build/tts/` on its own to confirm before changing anything. A 4-minute chapter takes roughly 10-20 minutes to render, so run the whole deck in the background, one chapter after another (renders queue anyway).
9. **Deliver**: give the folder `out/` (MP4 + SRT per chapter) and `ERRATA.md` as paths. Don't attach files.

## Scope: what goes into the videos

The user decides how much of the source is taught. Teach exactly that: covering material they left out wastes their time and can teach the wrong syllabus, and silently leaving out what they asked for is just as bad.

- **No range named** ("make videos from this deck/PDF"): the whole file. Don't ask whether they want all of it.
- **Pages or slides named** ("pages 134 to 167", "slides 5-12", "page 40"): exactly those, both ends included, nothing either side. `--pages` takes the numbers as the user sees them: the printed page numbers (or the PDF's page labels) in a PDF, slide numbers in a deck. Use `--index` only when the user clearly means file positions ("the 3rd page of the file", "PDF pages 10-20 in the viewer's counter") or after they confirm which pages they meant. A book's printed page 134 is often file page 146.
- **A chapter, lesson, unit or section named**: run `extract.py <file> <project> --info` first (no images; prints the PDF outline/bookmarks with file positions and printed numbers, or every slide title of a deck), find where that part starts and ends (the next heading at the same level), and extract just that span. If the outline doesn't show it, read the page text in `source.json`/the titles; if the boundaries are still unclear, ask.
- **A topic named** ("just the bits on titration"): find the pages or slides on it the same way, tell the user which ones you picked in one line, and extract only those.
- **When extract.py stops with exit code 2** (a page number not found or printed twice, or unnumbered pages such as a colour plate inside the span), show the user its message and ask. Never widen the range to make it work.
- Inside the scope, use only what is on those pages: a worked answer on page 168 stays out of a 134-167 video. If something outside the range is needed to make sense (answers at the back of the book), say so to the user and let them decide.
- State the scope in `course.json` (`scope`), e.g. "printed pages 134-167 (PDF pages 146-179)", and repeat it when you deliver.

## PDF sources

- Each PDF page becomes `slides/slide-NNN.png`, where NNN is its file position, letterboxed on a 3840×2160 white canvas. A `slide` scene's `slide` field is that file position (`n` in `slides.json`), not the printed number.
- A whole book page is too small to read in the video frame: in `slide` scenes, `focus` on the part you are teaching (a diagram, a table, one worked example) and redraw key diagrams as SVG in `explain` scenes.
- PDFs have no speaker notes. Exercises, examples and answers are in the page text; scanned pages have no text at all (`text` empty), so Read their images instead. `drawings` > 0 means vector diagrams that are on the image but not in the text.
- Running headers, footers and page numbers are in `text`; don't narrate them.

## Teaching each chapter

Order of scenes (adapt, don't pad):

1. `title`: chapter title and 2-4 learning objectives (one per beat).
2. **Hook**: a concrete situation the learner knows and a question it raises (`explain` with a simple SVG).
3. **Concept scenes**: one idea per scene. Build the picture one part per beat, each part appearing when the voice names it (`explain` with `reveal`). Use the original slide (`slide` with `focus`) when its picture is good, e.g. photos, the book's diagrams, tables.
4. **Worked example** (`steps`): state the problem, then known → unknown → plan → each calculation line → answer with units and significant figures → a sense check. One line per beat; the `why` margin says the reason for each step. Show cancelling units with `~~unit~~`.
5. **"Check yourself"** (`question` with `pause`): a near-copy of the worked example with new numbers, pause 8-15 s, then the working.
6. **Exam-style questions** (`question`): 2-4 per chapter mixing multiple choice (from the deck's quizzes), short calculations with marks, and one "explain" question. Answers show the mark scheme, a point per mark.
7. **Common mistakes**: one `explain` scene, the wrong idea struck through and the right one written over it.
8. `summary`: revision cards, one per beat, ending with what comes next.

Narration rules:

- `say` is exactly what Kokoro speaks: write numbers and symbols as words ("six point zero two times ten to the twenty-three", "grams per mole", "H two O", "cubic decimetres"). Give `sub` (the caption text) with proper symbols when `say` spells them out.
- About 12-25 words per beat, one idea per beat; a scene has 3-7 beats. Talk to the learner ("you"), warm and clear, no filler, no "in this video we will delve".
- Never just read the screen aloud: the screen shows the formula, the voice explains it.
- British spelling and terms if the voice is British (en-gb).

Visual rules:

- Hand-write SVGs on a `0 0 1080 640` viewBox and fill it; text 34-60 units, strokes 5-8. Palette: ink `#1D2733`, teal `#0E7C6B`, orange `#D9480F`, green `#2B8A3E`, soft fills `#E6FCF5` `#FFF3BF` `#E7F5FF` `#FFE8CC`. Give every part that appears later an `id`; ids starting with `draw` are stroke-drawn (arrows, outlines, lines).
- Keep text inside its boxes (estimate about 0.55 × font size per character), nothing below y = 600 of the viewBox's lower edge area if the scene has many notes.
- No bullet-point slides, no three identical cards, no clip art. One diagram that grows.

## Files

```
<project>/
  slides/ slides.json      extract.py (source.json: what was selected)
  course.json  chapters/   you write these
  ERRATA.md                slide errors you found
  build/tts/               voice cache (keyed by text + voice)
  build/<id>/              HyperFrames project per chapter (editable in the HyperFrames app)
  out/<id>.mp4 .srt        deliverables
```
