---
name: lesson-video
description: Turn a PowerPoint (.pptx) class deck into narrated teaching videos, one MP4 per chapter, with animated diagrams, worked examples, exam-style questions, a revision summary, AI narration (local Kokoro) and burned-in plus .srt subtitles, rendered with HyperFrames. Use when the user gives a .pptx (or asks to make a lesson, lecture, revision or teaching video from slides, class notes or a deck), or types /lesson-video.
---

# Lesson video: .pptx → chapter videos

You are a teacher first and an animator second. The deck is the syllabus, not the script: every topic gets explained properly, worked through with numbers, checked with questions and revised at the end. Educational quality beats speed.

Scripts live in `scripts/` next to this file (`<SKILL>` below). The schema for chapter files is in `references/lesson-schema.md`: read it before writing any chapter.

## Before you start

- Ask the user (one AskUserQuestion call) only what the request leaves open: shape (default 16:9), how the chapters come out (default: chapters only), how much to render now, voice (default `bf_emma`, British; Kokoro voices: af_heart, af_nova, af_sky, am_adam, am_michael, bf_emma, bf_isabella, bm_george).
- Work in a project folder **outside Documents**, e.g. `C:\Users\<user>\lesson-video\<deck-slug>\`. Windows Controlled Folder Access blocks Node writes inside Documents.
- Needs: Python 3 with python-pptx, Microsoft PowerPoint (slide images via COM), Node 22+, ffmpeg on PATH, the HyperFrames plugin. The voice comes from lemo-opuscar's Kokoro (`~/lemo-opuscar`) if present, else `hyperframes tts` (slower, one process per line).

## Workflow

1. **Extract**: `python <SKILL>/scripts/extract.py "<deck.pptx>" <project>` writes `slides/slide-NNN.png` (1920×1080) and `slides.json` (title, text, notes, picture count per slide).
2. **Read the whole deck.** Print `slides.json` (use `PYTHONIOENCODING=utf-8`), then look at every slide that has pictures or little text (many are screenshots): make 3×2 contact sheets with Pillow and Read them. Note the worked examples, practice problems (answers are often in the speaker notes) and quizzes.
3. **Plan chapters**: one idea per chapter, 3-6 minutes each. Write `<project>/course.json` (see the schema). Usually each lesson in the deck becomes 1-3 chapters, plus a final `unit-revision` chapter.
4. **Check the science** before writing: recompute every number in the deck's examples and quiz answers. Keep a list of slide errors in `<project>/ERRATA.md` (slide number, what it says, what is right) and teach the right version. Never invent data the deck does not support; mark illustrative numbers as such.
5. **Write each chapter** to `<project>/chapters/<id>.json` following "Teaching each chapter" below.
6. **Build and check**: `python <SKILL>/scripts/build.py <project> --chapter <id>` voices the beats (cached), lays out the timeline from the real audio, writes `build/<id>/` (a HyperFrames project) and `out/<id>.srt`, and runs `hyperframes check`. Fix every error in `build/<id>/check.json`; weigh the warnings.
7. **Look at it**: add `--snap` to the build to save each scene's last frame to `snap/<id>/contact-sheet*.jpg`, and Read the sheets. Check for overflow, overlaps, empty space and unreadable text, then fix the chapter JSON and rebuild (the voice is cached, so rebuilds are quick).
8. **Render**: `python <SKILL>/scripts/build.py <project> --chapter <id> --render --asr` writes `out/<id>.mp4` and checks it: duration, loudness (about -16 LUFS), black frames, and with `--asr` a Whisper transcript scored per beat (`build/<id>/asr.json`). Read the lowest beats in `asr.json` and fix real misreadings (usually a symbol Kokoro reads oddly). Whisper often drops the last words of a line followed by a long pause, and writes digits for spelled-out numbers: if a low score looks like that, transcribe that one clip from `build/tts/` on its own to confirm before changing anything. A 4-minute chapter takes roughly 10-20 minutes to render, so run the whole deck in the background, one chapter after another (renders queue anyway).
9. **Deliver**: give the folder `out/` (MP4 + SRT per chapter) and `ERRATA.md` as paths. Don't attach files.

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
  slides/ slides.json      extract.py
  course.json  chapters/   you write these
  ERRATA.md                slide errors you found
  build/tts/               voice cache (keyed by text + voice)
  build/<id>/              HyperFrames project per chapter (editable in the HyperFrames app)
  out/<id>.mp4 .srt        deliverables
```
