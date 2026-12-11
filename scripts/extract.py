"""Extract a .pptx into slide images + text for lesson planning.

Usage: python extract.py <deck.pptx> <out_dir>
Writes <out_dir>/slides/slide-NNN.png (1920x1080, via PowerPoint) and
<out_dir>/slides.json: [{n, title, text, notes, pictures, image}].
"""
import json, subprocess, sys
from pathlib import Path
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE


def export_pngs(deck: Path, out: Path) -> None:
    # PowerPoint COM gives the most faithful render (fonts, SmartArt, equations).
    out.mkdir(parents=True, exist_ok=True)
    ps = (
        "$ErrorActionPreference='Stop';"
        "$pp=New-Object -ComObject PowerPoint.Application;"
        f"$d=$pp.Presentations.Open('{deck}',$true,$false,$false);"
        f"$d.Export('{out}','PNG',1920,1080);"
        "$d.Close();$pp.Quit()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
    # PowerPoint names them Slide1.PNG ... (or localized); normalise to slide-001.png
    for p in out.iterdir():
        digits = "".join(c for c in p.stem if c.isdigit())
        if p.suffix.lower() == ".png" and digits and not p.name.startswith("slide-"):
            p.replace(out / f"slide-{int(digits):03d}.png")


def shape_text(shape) -> list[str]:
    lines = []
    if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
        for s in shape.shapes:
            lines += shape_text(s)
    elif shape.has_text_frame:
        lines += [p.text.strip() for p in shape.text_frame.paragraphs if p.text.strip()]
    elif getattr(shape, "has_table", False) and shape.has_table:
        for row in shape.table.rows:
            lines.append(" | ".join(c.text.strip() for c in row.cells))
    return lines


def count_pictures(shapes) -> int:
    n = 0
    for s in shapes:
        if s.shape_type == MSO_SHAPE_TYPE.PICTURE:
            n += 1
        elif s.shape_type == MSO_SHAPE_TYPE.GROUP:
            n += count_pictures(s.shapes)
    return n


def main() -> None:
    deck, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    export_pngs(deck, out / "slides")
    prs = Presentation(str(deck))
    rows = []
    for i, slide in enumerate(prs.slides, 1):
        title = slide.shapes.title.text.strip() if slide.shapes.title is not None and slide.shapes.title.has_text_frame else ""
        text = [l for s in slide.shapes for l in shape_text(s)]
        notes = (slide.notes_slide.notes_text_frame.text.strip() if slide.notes_slide.notes_text_frame else "") if slide.has_notes_slide else ""  # some notes pages have no text frame
        rows.append({
            "n": i, "title": title, "text": text, "notes": notes,
            "pictures": count_pictures(slide.shapes),
            "image": f"slides/slide-{i:03d}.png",
        })
    (out / "slides.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    missing = [r["n"] for r in rows if not (out / r["image"]).exists()]
    assert not missing, f"no PNG for slides {missing}"
    print(f"{len(rows)} slides -> {out}")


if __name__ == "__main__":
    main()
