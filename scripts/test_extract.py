"""Tests for extract.py: PDF input, whole-source default, page/slide selection.

Run: python test_extract.py   (PowerPoint tests are skipped without PowerPoint)
"""
import json, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

import pymupdf

HERE = Path(__file__).parent
EXTRACT = HERE / "extract.py"
ROMAN = "i ii iii iv v vi vii viii ix x xi xii xiii xiv xv".split()


def book(path: Path, front=12, body=200, footer=True, labels=False, unnumbered=(), plate_after=None, restart_at=None):
    """A fake textbook: `front` roman pages, then printed pages 1..body.
    Every page says 'CONTENT printed-page K' so tests can see which pages got in."""
    doc = pymupdf.open()
    for r in ROMAN[:front]:
        p = doc.new_page(width=595, height=842)
        p.insert_text((72, 100), f"Front matter {r}")
        p.insert_text((290, 800), r)
    k = 0
    for j in range(1, body + 1):
        k = 1 if restart_at and j == restart_at else k + 1
        p = doc.new_page(width=595, height=842)
        p.insert_text((72, 100), f"CONTENT printed-page {k}")
        p.draw_rect(pymupdf.Rect(100, 200, 300, 300))
        if footer and k not in unnumbered:
            p.insert_text((290, 800), str(k))
        if plate_after == k:
            q = doc.new_page(width=595, height=842)
            q.insert_text((72, 100), "COLOUR PLATE (unnumbered)")
    if labels:
        doc.set_page_labels([{"startpage": 0, "prefix": "", "style": "r", "firstpagenum": 1},
                             {"startpage": front, "prefix": "", "style": "D", "firstpagenum": 1}])
    doc.save(str(path))


def run(src, out, *args):
    return subprocess.run([sys.executable, str(EXTRACT), str(src), str(out), *args],
                          capture_output=True, text=True, encoding="utf-8")


def contents(out: Path) -> list[str]:
    rows = json.loads((out / "slides.json").read_text(encoding="utf-8"))
    return [r["title"] for r in rows]


class Pdf(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.out = self.tmp / "proj"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def ok(self, src, *args):
        r = run(src, self.out, *args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def refused(self, src, *args):
        r = run(src, self.out, *args)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("SELECTION NOT RESOLVED", r.stderr)
        self.assertFalse((self.out / "slides.json").exists(), "nothing should be extracted")
        return r

    def test_whole_pdf_by_default(self):
        src = self.tmp / "b.pdf"
        book(src, front=2, body=10)
        self.ok(src)
        rows = json.loads((self.out / "slides.json").read_text(encoding="utf-8"))
        self.assertEqual([r["n"] for r in rows], list(range(1, 13)))
        self.assertEqual(len(list((self.out / "slides").glob("slide-*.png"))), 12)
        self.assertEqual(rows[2]["page"], "1")       # first body page is printed 1
        self.assertGreater(rows[2]["drawings"], 0)   # vector diagram noticed
        pix = pymupdf.Pixmap(str(self.out / rows[0]["image"]))
        self.assertEqual((pix.width, pix.height), (3840, 2160))
        src_info = json.loads((self.out / "source.json").read_text(encoding="utf-8"))
        self.assertEqual(src_info["selection"]["by"], "all")

    def test_printed_range_is_exact_and_inclusive(self):
        src = self.tmp / "b.pdf"
        book(src)  # printed page K is file position K + 12
        self.ok(src, "--pages", "134-167")
        got = contents(self.out)
        self.assertEqual(got, [f"CONTENT printed-page {k}" for k in range(134, 168)])
        self.assertNotIn("CONTENT printed-page 133", got)
        self.assertNotIn("CONTENT printed-page 168", got)
        rows = json.loads((self.out / "slides.json").read_text(encoding="utf-8"))
        self.assertEqual(rows[0]["n"], 146)
        self.assertEqual(rows[-1]["n"], 179)
        self.assertEqual(sorted(p.name for p in (self.out / "slides").glob("*.png")),
                         [f"slide-{n:03d}.png" for n in range(146, 180)])

    def test_index_means_file_position(self):
        src = self.tmp / "b.pdf"
        book(src)
        self.ok(src, "--index", "134-167")
        got = contents(self.out)
        self.assertEqual(got[0], "CONTENT printed-page 122")
        self.assertEqual(got[-1], "CONTENT printed-page 155")
        self.assertEqual(len(got), 34)

    def test_pdf_page_labels(self):
        src = self.tmp / "b.pdf"
        book(src, footer=False, labels=True)  # numbers only in the PDF's page labels
        r = self.ok(src, "--pages", "134-167")
        self.assertEqual(contents(self.out), [f"CONTENT printed-page {k}" for k in range(134, 168)])
        self.assertIn("pdf-labels", (self.out / "source.json").read_text(encoding="utf-8"))

    def test_labels_that_contradict_printed_numbers_lose(self):
        src = self.tmp / "b.pdf"
        book(src, body=40)
        doc = pymupdf.open(str(src))  # labels = file positions, wrong vs the printed numbers
        doc.set_page_labels([{"startpage": 0, "prefix": "", "style": "D", "firstpagenum": 1}])
        fixed = self.tmp / "c.pdf"
        doc.save(str(fixed))
        self.ok(fixed, "--pages", "20-22")
        self.assertEqual(contents(self.out), [f"CONTENT printed-page {k}" for k in (20, 21, 22)])

    def test_number_inside_footer_line(self):
        src = self.tmp / "f.pdf"
        doc = pymupdf.open()
        for k in range(1, 15):
            p = doc.new_page(width=595, height=842)
            p.insert_text((72, 100), f"CONTENT printed-page {k}")
            p.insert_text((72, 150), "Step 3")  # a bare number elsewhere must not count
            p.insert_text((72, 780), f"Study notes on example.com: Videos Notes {k}/14")
            p.insert_text((72, 800), "Downloaded at Dec 11, 2026, 11:03:25 PM")
        doc.save(str(src))
        self.ok(src, "--pages", "12-14")
        self.assertEqual(contents(self.out), [f"CONTENT printed-page {k}" for k in (12, 13, 14)])

    def test_single_page(self):
        src = self.tmp / "b.pdf"
        book(src)
        self.ok(src, "--pages", "134")
        self.assertEqual(contents(self.out), ["CONTENT printed-page 134"])

    def test_list_of_ranges(self):
        src = self.tmp / "b.pdf"
        book(src)
        self.ok(src, "--pages", "3,5,9-10")
        self.assertEqual(contents(self.out), [f"CONTENT printed-page {k}" for k in (3, 5, 9, 10)])

    def test_unnumbered_chapter_opener_is_inferred(self):
        src = self.tmp / "b.pdf"
        book(src, unnumbered={150})
        self.ok(src, "--pages", "134-167")
        self.assertEqual(contents(self.out), [f"CONTENT printed-page {k}" for k in range(134, 168)])

    def test_unnumbered_plate_inside_range_asks(self):
        src = self.tmp / "b.pdf"
        book(src, plate_after=140)
        r = self.refused(src, "--pages", "134-167")
        self.assertIn("ask", r.stderr)

    def test_duplicate_numbers_ask(self):
        src = self.tmp / "b.pdf"
        book(src, front=0, body=60, restart_at=31)  # two parts, both numbered from 1
        self.refused(src, "--pages", "5-8")

    def test_page_not_in_book_asks(self):
        src = self.tmp / "b.pdf"
        book(src, body=50)
        self.refused(src, "--pages", "40-999")
        self.refused(src, "--index", "60-70")

    def test_no_page_numbers_asks(self):
        src = self.tmp / "b.pdf"
        book(src, front=0, body=20, footer=False)
        self.refused(src, "--pages", "3-4")
        self.ok(src, "--index", "3-4")
        self.assertEqual(contents(self.out), ["CONTENT printed-page 3", "CONTENT printed-page 4"])

    def test_rerun_removes_pages_from_earlier_run(self):
        src = self.tmp / "b.pdf"
        book(src, front=0, body=12)
        self.ok(src)
        self.ok(src, "--pages", "4-5")
        self.assertEqual(sorted(p.name for p in (self.out / "slides").glob("*.png")),
                         ["slide-004.png", "slide-005.png"])

    def test_info_renders_nothing(self):
        src = self.tmp / "b.pdf"
        book(src, body=30)
        doc = pymupdf.open(str(src))
        doc.set_toc([[1, "Chapter 1", 13], [1, "Chapter 2", 28]])
        withtoc = self.tmp / "toc.pdf"
        doc.save(str(withtoc))
        r = self.ok(withtoc, "--info")
        self.assertIn("Chapter 2  (file position 28, shown 16)", r.stdout)
        self.assertFalse((self.out / "slides").exists())


def have_powerpoint() -> bool:
    r = subprocess.run(["powershell", "-NoProfile", "-Command",
                        "if (Test-Path 'Registry::HKEY_CLASSES_ROOT\\PowerPoint.Application') {'yes'}"],
                       capture_output=True, text=True)
    return "yes" in r.stdout


@unittest.skipUnless(have_powerpoint(), "needs Microsoft PowerPoint")
class Pptx(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from pptx import Presentation
        cls.tmp = Path(tempfile.mkdtemp())
        prs = Presentation()
        for k in range(1, 9):
            s = prs.slides.add_slide(prs.slide_layouts[1])
            s.shapes.title.text = f"Slide {k} title"
            s.placeholders[1].text = f"body of slide {k}"
            s.notes_slide.notes_text_frame.text = f"notes {k}"
        cls.deck = cls.tmp / "deck.pptx"
        prs.save(str(cls.deck))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_whole_deck_by_default(self):
        out = self.tmp / "all"
        r = run(self.deck, out)
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = json.loads((out / "slides.json").read_text(encoding="utf-8"))
        self.assertEqual([r["n"] for r in rows], list(range(1, 9)))
        self.assertEqual(rows[4]["notes"], "notes 5")
        self.assertEqual(len(list((out / "slides").glob("slide-*.png"))), 8)

    def test_slide_selection(self):
        out = self.tmp / "sel"
        r = run(self.deck, out, "--pages", "3-5")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(contents(out), ["Slide 3 title", "Slide 4 title", "Slide 5 title"])
        self.assertEqual(sorted(p.name for p in (out / "slides").glob("*.png")),
                         ["slide-003.png", "slide-004.png", "slide-005.png"])
        self.assertEqual(run(self.deck, self.tmp / "bad", "--pages", "7-9").returncode, 2)

    def test_info_lists_slide_titles(self):
        r = run(self.deck, self.tmp / "info", "--info")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("slide 6: Slide 6 title", r.stdout)
        self.assertFalse((self.tmp / "info" / "slides").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
