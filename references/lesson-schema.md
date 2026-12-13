# Lesson JSON schema

## course.json

```json
{
 "title": "The Mole",                 // shown top-left in every scene
 "subject": "IB MYP Chemistry, Unit 1",
 "deck": "C:/path/deck.pptx",           // or a .pdf
 "scope": "whole deck",               // or e.g. "printed pages 134-167 (PDF pages 146-179)"
 "voice": "bf_emma", "speed": 0.95, "lang": "en-gb",   // Kokoro; en-us for af_/am_ voices
 "burn_captions": true,               // false = SRT only
 "chapters": ["01-what-is-a-mole", "02-..."]           // file names in chapters/, in order
}
```

## chapters/<id>.json

```json
{ "title": "What is a mole?", "slides": [3, 4, 5], "scenes": [ ... ] }
```

`slides` is a note of which slides / PDF pages (file positions, `n` in slides.json) the chapter covers (not used by the build).

Every scene has `type` and `beats`. Every beat has `say` (spoken text) and may have:

| field | meaning |
|---|---|
| `say` | Required. Exactly what is spoken. Words, not symbols. |
| `sub` | Caption text if it should differ from `say` (symbols, numbers). |
| `pause` | Seconds of silence after the line, with a "Pause the video and try it" timer bar (in `question` scenes). |

Visual fields per scene type, all optional on a beat; each one appears when its beat starts:

### `title`
Scene: `kicker` ("Chapter 3"), `title`, optional `lead` (default "In this chapter").
Beat: `point` adds a learning objective.

### `explain`
Scene: `title`, optional `svg` (inline SVG string, viewBox `0 0 1080 640`; single or double quotes).
Beat: `reveal: [ids]` shows SVG parts (ids starting with `draw` are stroke-drawn), `highlight: [ids]` pulses parts, `note` adds a text card to the right column (full width when there is no SVG).

### `slide`
Scene: `slide` (deck slide number, or PDF file position = `n` in slides.json, not the printed page number), `title`.
Beat: `focus: [x, y, w, h]` (fractions of the slide, 0-1) zooms to that region and draws a box around it; `focus: null` zooms back out. `note` adds a text card to the right column.

### `steps` (worked example)
Scene: `title`, `problem` (rich text).
Beat: `step` adds a working line, `why` adds its reason in the right margin, `answer: true` boxes the line in green.

### `question`
Scene: `q` (rich text), optional `label` (default "Exam-style question"; use "Quick check" or "Check yourself"), `marks`, `options` (2-4 rich-text strings) with `correct` (0-based index).
Beat: `pause` (timer), `reveal_answer: true` (marks the correct option), `step` / `why` / `answer` (working lines, shown under the question; the options fade out when the first step appears).

### `summary`
Scene: `title` (default "Revision").
Beat: `point` adds a numbered revision card.

## Rich text (everything visual except SVG)

- HTML tags pass through: `<sub>`, `<sup>`, `<b>`, `<i>`, `<br>`.
- `{frac|top|bottom}`: a stacked fraction (conversion factors).
- `~~g~~`: a unit that gets cancelled with an animated red line.
- `**bold**`, `[[highlighted]]`.

Example worked-example beat:

```json
{"say": "Multiply by the conversion factor: one mole over six point zero two times ten to the twenty-three atoms. The atoms cancel.",
 "sub": "Multiply by 1 mol / 6.02 × 10²³ atoms. The atoms cancel.",
 "step": "4.50 × 10<sup>24</sup> ~~atoms~~ × {frac|1 mol|6.02 × 10<sup>23</sup> ~~atoms~~}",
 "why": "inverse of Avogadro's number"}
```
