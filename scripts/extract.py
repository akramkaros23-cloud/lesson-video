"""Extract a .pptx or .pdf into slide images + text for lesson planning.

Usage:
  python extract.py <deck.pptx|book.pdf> <out_dir> [--pages SPEC | --index SPEC]
  python extract.py <deck.pptx|book.pdf> <out_dir> --info

SPEC is a list of inclusive ranges, e.g. "134-167" or "3,5,9-12".
  --pages   numbers as the source shows them: printed page numbers / PDF page
            labels for a PDF, slide numbers for a deck.
  --index   1-based file positions (PDF page 1 = the first page of the file).
  neither   the whole source.
  --info    no images: write source.json (page count, numbering, outline) and
            print a summary, to plan a selection in a long book.

Writes <out_dir>/slides/slide-NNN.png (NNN = file position; 1920x1080 for decks,
3840x2160 for PDF pages so zooming into dense text stays sharp),
<out_dir>/slides.json: [{n, page, title, text, notes, pictures, drawings, image}]
for the selected items only, and <out_dir>/source.json (what was selected).
Exit code 2 = the selection could not be resolved with confidence: ask the user.
"""
import argparse, json, re, subprocess, sys, tempfile
from collections import defaultdict
from pathlib import Path


class SelectionError(Exception):
    pass


def parse_spec(spec: str) -> list[int]:
    out = []
    for part in spec.replace(" ", "").split(","):
        m = re.fullmatch(r"(\d+)(?:[-–—](\d+))?", part)
        if not m:
            raise SelectionError(f"can't read range {part!r} (use e.g. 134-167 or 3,5,9-12)")
        a, b = int(m[1]), int(m[2] or m[1])
        if a < 1 or b < a:
            raise SelectionError(f"bad range {part!r}")
        out += range(a, b + 1)
    return sorted(set(out))


# ---------- printed page numbers (PDF) ----------

NUM = re.compile(r"(?:page|p\.?)?\s*(\d{1,4})(?:\s*(?:of|/)\s*\d+)?", re.I)
NUM_OF = re.compile(r"(?:^|\s)(?:page\s*)?(\d{1,4})\s*(?:of|/)\s*\d{1,4}$", re.I)  # "... Flashcards 10/14"


def detect_printed(lines: list[str]) -> int | None:
    """A page number is a line that is only a number (or ends in 'N/T', 'Page N of T'),
    near the top or bottom of the page. Several different candidates = unknown."""
    found = set()
    for l in lines[:3] + lines[-3:]:
        m = NUM.fullmatch(l.strip()) or NUM_OF.search(l.strip())
        if m:
            found.add(int(m[1]))
    return found.pop() if len(found) == 1 else None


def resolve_printed(wanted: list[int], printed: dict[int, str], total: int, exact: bool) -> list[int]:
    """Map shown page numbers to file positions. printed = {position: number as shown}."""
    by_num = defaultdict(list)
    for i, p in printed.items():
        by_num[p].append(i)
    nums = {i: int(p) for i, p in printed.items() if p.isdigit()}
    idx, problems = {}, []
    for w in wanted:
        hits = by_num.get(str(w), [])
        if len(hits) == 1:
            idx[w] = hits[0]
            continue
        if hits:
            problems.append(f"page {w} is printed on several PDF pages {hits}")
            continue
        if not exact:
            # No number on this page (chapter opener, full-page figure): infer it only when the
            # nearest numbered pages on both sides agree on the same offset.
            lo = max((i for i in nums if nums[i] < w), key=lambda i: nums[i], default=None)
            hi = min((i for i in nums if nums[i] > w), key=lambda i: nums[i], default=None)
            if lo and hi and lo - nums[lo] == hi - nums[hi]:
                i = w + lo - nums[lo]
                if 1 <= i <= total and i not in nums:
                    idx[w] = i
                    continue
        problems.append(f"page {w} not found")
    if problems:
        raise SelectionError("; ".join(problems[:6]) + (" ..." if len(problems) > 6 else ""))
    order = [idx[w] for w in wanted]
    if order != sorted(order):
        raise SelectionError(f"pages {wanted[0]}-{wanted[-1]} are not in file order")
    # Pages inside the span with another or no number are neither clearly in nor out: the user decides.
    for a, b in zip(wanted, wanted[1:]):
        if b == a + 1 and idx[b] - idx[a] > 1:
            raise SelectionError(
                f"PDF pages {idx[a] + 1}-{idx[b] - 1} sit between pages {a} and {b} but carry "
                f"another or no number; ask whether to include them, then use --index")
    return order


# ---------- PDF ----------

def pdf_open(src: Path):
    try:
        import pymupdf
    except ImportError:
        sys.exit("PDF support needs PyMuPDF: pip install pymupdf  (nothing was extracted)")
    doc = pymupdf.open(str(src))
    if doc.needs_pass:
        sys.exit("the PDF is password-protected; ask the user for an unlocked copy")
    return pymupdf, doc


def pdf_numbering(doc) -> tuple[dict[int, str], str]:
    labels = {i + 1: p.get_label() for i, p in enumerate(doc)}
    printed = {}
    for i, p in enumerate(doc, 1):
        n = detect_printed([l for l in p.get_text().splitlines() if l.strip()])
        if n is not None:
            printed[i] = str(n)
    if any(labels.values()):
        # Some PDFs carry labels that just repeat the file position: trust the numbers
        # printed on the pages when most of them disagree with the labels.
        agree = sum(labels[i] == p for i, p in printed.items())
        if agree * 2 >= len(printed):
            return {i: l for i, l in labels.items() if l}, "pdf-labels"
    return printed, "printed-text" if printed else "none"


def pdf_rows(pymupdf, doc, positions, printed, slides: Path) -> list[dict]:
    W, H = 3840, 2160
    rows = []
    for n in positions:
        page = doc[n - 1]
        z = min(W / page.rect.width, H / page.rect.height)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False)
        # Letterbox onto a 16:9 white canvas like a PowerPoint export, so build.py's
        # `focus` fractions mean the same thing for PDFs and decks.
        canvas = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, W, H), False)
        canvas.clear_with(255)
        pix.set_origin((W - pix.width) // 2, (H - pix.height) // 2)
        canvas.copy(pix, pix.irect)
        canvas.save(str(slides / f"slide-{n:03d}.png"))
        lines = [l.strip() for l in page.get_text(sort=True).splitlines() if l.strip()]
        rows.append({
            "n": n, "page": printed.get(n), "title": lines[0] if lines else "", "text": lines, "notes": "",
            "pictures": len(page.get_images()), "drawings": len(page.get_drawings()),
            "image": f"slides/slide-{n:03d}.png",
        })
    return rows


# ---------- PPTX ----------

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
    from pptx.enum.shapes import MSO_SHAPE_TYPE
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
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    n = 0
    for s in shapes:
        if s.shape_type == MSO_SHAPE_TYPE.PICTURE:
            n += 1
        elif s.shape_type == MSO_SHAPE_TYPE.GROUP:
            n += count_pictures(s.shapes)
    return n


def slide_title(slide) -> str:
    t = slide.shapes.title
    return t.text.strip() if t is not None and t.has_text_frame else ""


def pptx_rows(prs, positions, printed) -> list[dict]:
    rows = []
    slides = list(prs.slides)
    for i in positions:
        slide = slides[i - 1]
        notes = (slide.notes_slide.notes_text_frame.text.strip() if slide.notes_slide.notes_text_frame else "") if slide.has_notes_slide else ""  # some notes pages have no text frame
        rows.append({
            "n": i, "page": printed[i], "title": slide_title(slide), "text": [l for s in slide.shapes for l in shape_text(s)],
            "notes": notes, "pictures": count_pictures(slide.shapes), "image": f"slides/slide-{i:03d}.png",
        })
    return rows


# ---------- main ----------

def select(args, total: int, printed: dict[int, str], numbering: str) -> tuple[list[int], str]:
    if args.index:
        pos = parse_spec(args.index)
        if pos[-1] > total:
            raise SelectionError(f"--index {args.index}: the file has only {total} pages/slides")
        return pos, f"index {args.index}"
    if args.pages:
        if numbering == "none":
            raise SelectionError("no page numbers found in this PDF; ask the user, then use --index")
        return resolve_printed(parse_spec(args.pages), printed, total, numbering != "printed-text"), f"pages {args.pages}"
    return list(range(1, total + 1)), "all"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--pages")
    g.add_argument("--index")
    g.add_argument("--info", action="store_true")
    args = ap.parse_args()
    src, out = Path(args.src).resolve(), Path(args.out).resolve()
    if not src.exists():
        sys.exit(f"not found: {src}")
    kind = src.suffix.lower().lstrip(".")
    if kind not in ("pdf", "pptx"):
        sys.exit(f"unsupported file type .{kind}: give a .pptx or .pdf (save .ppt/.key/.docx as PDF or .pptx first)")
    out.mkdir(parents=True, exist_ok=True)

    titles = None
    if kind == "pdf":
        pymupdf, doc = pdf_open(src)
        total = doc.page_count
        printed, numbering = pdf_numbering(doc)
        outline = [{"level": l, "title": t, "n": p} for l, t, p, *_ in doc.get_toc()]
    else:
        from pptx import Presentation
        prs = Presentation(str(src))
        total = len(prs.slides)
        first = int(prs.part._element.get("firstSlideNum", "1"))  # a deck can start numbering at e.g. 0
        printed, numbering = {i: str(first + i - 1) for i in range(1, total + 1)}, "slide-numbers"
        outline = []
        titles = {i: slide_title(s) for i, s in enumerate(prs.slides, 1)}

    info = {"source": str(src), "kind": kind, "total": total, "numbering": numbering, "outline": outline}
    if args.info:
        info["printed"] = printed
        if titles:
            info["titles"] = titles
        (out / "source.json").write_text(json.dumps(info, indent=1, ensure_ascii=False), encoding="utf-8")
        keys = list(printed)[:: max(1, len(printed) // 12)][:12]
        sample = ", ".join(f"{i}->{printed[i]}" for i in keys)
        print(f"{kind}, {total} pages/slides, numbering: {numbering}; file position->shown number: {sample or 'none'}")
        for o in outline[:80]:
            print(f"{'  ' * (o['level'] - 1)}{o['title']}  (file position {o['n']}, shown {printed.get(o['n'], '?')})")
        if len(outline) > 80:
            print(f"... {len(outline) - 80} more outline entries in source.json")
        for i, t in (titles or {}).items():
            print(f"slide {printed[i]}: {t}")
        return

    try:
        positions, how = select(args, total, printed, numbering)
    except SelectionError as e:
        print(f"SELECTION NOT RESOLVED: {e}", file=sys.stderr)
        sys.exit(2)

    slides = out / "slides"
    slides.mkdir(exist_ok=True)
    for old in slides.glob("slide-*.png"):  # our own output from an earlier run, maybe another range
        old.unlink()
    if kind == "pdf":
        rows = pdf_rows(pymupdf, doc, positions, printed, slides)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            export_pngs(src, Path(tmp))
            for n in positions:
                p = Path(tmp) / f"slide-{n:03d}.png"
                if p.exists():
                    p.replace(slides / p.name)
        rows = pptx_rows(prs, positions, printed)

    (out / "slides.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    info["selection"] = {"by": how, "positions": positions, "first_shown": rows[0]["page"], "last_shown": rows[-1]["page"]}
    (out / "source.json").write_text(json.dumps(info, indent=1, ensure_ascii=False), encoding="utf-8")
    missing = [r["n"] for r in rows if not (out / r["image"]).exists()]
    assert not missing, f"no PNG for slides {missing}"
    unit = "PDF pages" if kind == "pdf" else "slides"
    print(f"{len(rows)} {unit} ({how}): file positions {positions[0]}-{positions[-1]}, "
          f"shown as {rows[0]['page']}-{rows[-1]['page']} -> {out}")


if __name__ == "__main__":
    main()
