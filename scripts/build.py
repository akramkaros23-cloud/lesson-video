"""Build narrated HyperFrames chapter videos from lesson JSON.

Usage:
  python build.py <project_dir> [--chapter ID ...] [--snap] [--render] [--asr] [--draft]

<project_dir> holds course.json, chapters/<id>.json and slides/ (from extract.py).
For each chapter: voice every beat (Kokoro, cached), lay out the timeline from the
real audio lengths, write a HyperFrames project to build/<id>/, an SRT to out/<id>.srt,
then (with --render) render out/<id>.mp4 and run quality checks.
"""
import argparse, hashlib, html, json, os, re, shutil, subprocess, sys, wave
from pathlib import Path

HOME = Path.home()
LEMO_TTS = HOME / "lemo-opuscar" / "core" / "tts" / "tts.py"
LEMO_PY = HOME / "lemo-opuscar" / ".venv" / "Scripts" / "python.exe"
PLUGIN_CLI = next(iter(sorted((HOME / ".claude/plugins/cache/hyperframes/hyperframes").glob("*/skills/hyperframes/scripts/plugin-cli.mjs"))), None)
SR = 24000
GAP = 0.45      # silence after each spoken beat
LEAD = 0.6      # scene opens before the first word
TAIL = 0.9      # scene holds after the last word
W, H = 1920, 1080
ENV = {**os.environ, "HYPERFRAMES_NO_TELEMETRY": "1", "PYTHONIOENCODING": "utf-8"}

THEME = {
    "paper": "#F6F3EA", "ink": "#1D2733", "muted": "#5B6675", "accent": "#0E7C6B",
    "accent2": "#D9480F", "soft": "#E7E1D2", "good": "#2B8A3E", "card": "#FFFFFF",
}

# ---------------------------------------------------------------- text helpers

def rich(s: str) -> str:
    """Author markup -> HTML. {frac|a|b} fractions, ~~x~~ cancelled units, **x** bold, [[x]] highlight.
    Tags like <sub>, <sup>, <b>, <i>, <br> pass through untouched."""
    s = re.sub(r"\{frac\|([^|{}]*)\|([^|{}]*)\}",
               r'<span class="frac"><span class="num">\1</span><span class="den">\2</span></span>', s)
    s = re.sub(r"~~(.+?)~~", r'<span class="cancel">\1<i class="strike"></i></span>', s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"\[\[(.+?)\]\]", r'<span class="hl">\1</span>', s)
    return s


def plain(s: str) -> str:
    s = re.sub(r"\{frac\|([^|{}]*)\|([^|{}]*)\}", r"\1 / \2", s)
    s = re.sub(r"<sup>(.*?)</sup>", r"^\1", s)
    s = re.sub(r"<[^>]+>|~~|\*\*|\[\[|\]\]", "", s)
    return html.unescape(s)


def fit(n_chars: int, steps: list[tuple[int, int]]) -> int:
    for limit, px in steps:
        if n_chars <= limit:
            return px
    return steps[-1][1]

# ---------------------------------------------------------------- TTS

def tts_key(text: str, voice: str, speed: float, lang: str) -> str:
    return hashlib.sha1(f"{voice}|{speed}|{lang}|{text}".encode()).hexdigest()[:16]


def voice_beats(beats: list[dict], course: dict, cache: Path) -> None:
    """Fill beat['wav'] and beat['dur'] (seconds), synthesising only uncached lines."""
    voice, speed, lang = course.get("voice", "bf_emma"), course.get("speed", 0.95), course.get("lang", "en-gb")
    cache.mkdir(parents=True, exist_ok=True)
    todo = []
    for b in beats:
        k = tts_key(b["say"], voice, speed, lang)
        b["wav"] = cache / f"{k}.wav"
        if not b["wav"].exists():
            todo.append({"id": k, "text": b["say"], "voice": voice, "speed": speed, "lang": lang})
    if todo:
        print(f"  voicing {len(todo)} new lines ...", flush=True)
        if LEMO_TTS.exists() and LEMO_PY.exists():
            job = cache / "_job.json"
            job.write_text(json.dumps(todo, ensure_ascii=False), encoding="utf-8")
            subprocess.run([str(LEMO_PY), str(LEMO_TTS), str(job), str(cache)], check=True, env=ENV,
                           stdout=subprocess.DEVNULL)
        else:  # shortcut: one process per line, slow; fine as a fallback only
            for t in todo:
                subprocess.run(["node", str(PLUGIN_CLI), "tts", t["text"], "-v", voice, "-s", str(speed),
                                "-o", str(cache / f"{t['id']}.wav")], check=True, env=ENV)
    for b in beats:
        with wave.open(str(b["wav"])) as w:
            assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (SR, 1, 2), f"unexpected WAV format {b['wav']}"
            b["frames"] = w.getnframes()
        b["dur"] = b["frames"] / SR

# ---------------------------------------------------------------- timeline

def lay_out(chapter: dict) -> float:
    """Give every scene start/dur and every beat t (scene-local start) from real audio lengths."""
    t = 0.0
    for sc in chapter["scenes"]:
        local = LEAD
        for b in sc["beats"]:
            b["t"] = local
            b["pause_at"] = local + b["dur"] + 0.25
            local += b["dur"] + GAP + float(b.get("pause", 0))
        sc["start"], sc["dur"] = round(t, 3), round(local + TAIL, 3)
        t += sc["dur"]
    return round(t, 3)


def write_voice(chapter: dict, total: float, out_wav: Path) -> None:
    """Concatenate padded beat clips into one exact-length voice track (stdlib wave)."""
    frames = bytearray(b"\x00\x00" * int(round(total * SR)))
    for sc in chapter["scenes"]:
        for b in sc["beats"]:
            pos = int(round((sc["start"] + b["t"]) * SR)) * 2
            with wave.open(str(b["wav"])) as w:
                data = w.readframes(w.getnframes())
            frames[pos:pos + len(data)] = data
    raw = out_wav.with_suffix(".raw.wav")
    with wave.open(str(raw), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(bytes(frames))
    # speech loudness ~ -16 LUFS so every chapter plays at the same volume
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
                    "-ar", "48000", "-ac", "2", str(out_wav)], check=True)
    raw.unlink()

# ---------------------------------------------------------------- captions

def caption_groups(chapter: dict, max_words: int = 6) -> list[dict]:
    groups = []
    for sc in chapter["scenes"]:
        for b in sc["beats"]:
            text = plain(b.get("sub", b["say"]))
            words = text.split()
            if not words:
                continue
            chunks, cur = [], []
            for w_ in words:
                cur.append(w_)
                if len(cur) >= max_words or re.search(r"[.?!;:]$", w_) or (re.search(r",$", w_) and len(cur) >= 3):
                    chunks.append(cur); cur = []
            if cur:
                if chunks and len(cur) <= 2 and len(chunks[-1]) + len(cur) <= max_words + 2:
                    chunks[-1] += cur
                else:
                    chunks.append(cur)
            total_chars = sum(len(" ".join(c)) for c in chunks)
            t0, span = sc["start"] + b["t"], b["dur"]
            for c in chunks:
                d = span * len(" ".join(c)) / total_chars
                groups.append({"text": " ".join(c), "start": round(t0, 3), "end": round(t0 + d, 3)})
                t0 += d
    for g, nxt in zip(groups, groups[1:]):  # hold each group until the next starts, if close
        if nxt["start"] - g["end"] < 0.6:
            g["end"] = nxt["start"]
    return groups


def srt(groups: list[dict]) -> str:
    def ts(x):
        ms = int(round(x * 1000)); h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    return "\n".join(f"{i}\n{ts(g['start'])} --> {ts(g['end'])}\n{g['text']}\n" for i, g in enumerate(groups, 1))

# ---------------------------------------------------------------- scene HTML

BASE_CSS = """
#root{position:absolute;inset:0;background:var(--paper);color:var(--ink);font-family:Inter,sans-serif;overflow:hidden}
.kicker{position:absolute;left:96px;top:58px;font:700 28px/1 Inter;letter-spacing:.12em;text-transform:uppercase;color:var(--accent)}
.h2{position:absolute;left:96px;right:96px;top:96px;font:700 68px/1.12 Outfit,Inter;letter-spacing:-.01em}
.frac{display:inline-flex;flex-direction:column;vertical-align:middle;text-align:center;margin:0 .15em;font-size:.9em}
.frac .num{border-bottom:3px solid currentColor;padding:0 .2em .05em}
.frac .den{padding:.05em .2em 0}
.cancel{position:relative;display:inline-block}
.cancel .strike{position:absolute;left:-4%;top:50%;width:108%;height:4px;background:var(--accent2);transform-origin:left center}
.hl{background:linear-gradient(transparent 58%,#FFD8A8 58%);padding:0 .1em}
b{font-weight:700}
sub,sup{font-size:.8em;line-height:0}
.note{font:500 40px/1.35 Inter;color:var(--muted);border-left:6px solid var(--accent);padding:6px 0 6px 22px;margin-bottom:22px;background:rgba(255,255,255,.55)}
"""


def css_vars() -> str:
    return ":root{" + "".join(f"--{k}:{v};" for k, v in THEME.items()) + "}"


class Scene:
    """Collects markup + GSAP calls for one scene file."""

    def __init__(self, sid: str, sc: dict, chapter: dict, course: dict):
        self.sid, self.sc, self.chapter, self.course = sid, sc, chapter, course
        self.parts: list[str] = []
        self.css: list[str] = []
        self.js: list[str] = []
        self.n = 0

    def id(self, name: str) -> str:
        return f"{self.sid}-{name}"

    def add(self, markup: str) -> None:
        self.parts.append(markup)

    def tween_in(self, el: str, t: float, kind: str = "up") -> None:
        frm = {"up": "{opacity:0,y:24}", "fade": "{opacity:0}", "pop": "{opacity:0,scale:.85}", "left": "{opacity:0,x:-30}"}[kind]
        to = {"up": "{opacity:1,y:0", "fade": "{opacity:1", "pop": "{opacity:1,scale:1", "left": "{opacity:1,x:0"}[kind]
        self.js.append(f'tl.fromTo("#{el}",{frm},{to},duration:.5,ease:"power3.out"}},{t:.3f});')

    def strikes(self, el: str, t: float) -> None:
        self.js.append(f'tl.fromTo("#{el} .strike",{{scaleX:0,rotation:-14}},{{scaleX:1,rotation:-14,duration:.35,ease:"power2.out",stagger:.25}},{t:.3f});')

    def header(self, title: str | None) -> None:
        kick = html.escape(f"{self.course['title']} · {self.chapter['title']}")
        self.add(f'<div id="{self.id("kick")}" class="kicker">{kick}</div>')
        self.tween_in(self.id("kick"), 0.05, "fade")
        if title:
            self.add(f'<div id="{self.id("h2")}" class="h2">{rich(title)}</div>')
            self.tween_in(self.id("h2"), 0.15, "up")

    def html(self) -> str:
        sid, dur = self.sid, self.sc["dur"]
        return f"""<template>
<style>{css_vars()}{BASE_CSS}{''.join(self.css)}</style>
<div id="root" data-hold data-composition-id="{sid}" data-width="{W}" data-height="{H}" data-duration="{dur}">
{chr(10).join(self.parts)}
</div>
<script>
const tl = gsap.timeline({{ paused: true }});
{chr(10).join(self.js)}
window.__timelines["{sid}"] = tl;
</script>
</template>
"""


def scene_title(s: Scene) -> None:
    sc = s.sc
    s.css.append(f"""
#{s.id('big')}{{position:absolute;left:96px;right:96px;top:260px;font:800 132px/1.04 Outfit,Inter;letter-spacing:-.02em}}
#{s.id('chap')}{{position:absolute;left:96px;top:190px;font:700 34px/1 Inter;color:var(--accent2)}}
#{s.id('list')}{{position:absolute;left:96px;right:300px;top:{480 if len(sc['title']) < 26 else 620}px}}
.{s.id('pt')}{{font:500 48px/1.3 Inter;margin:0 0 24px;padding-left:52px;position:relative}}
.{s.id('pt')}::before{{content:"";position:absolute;left:0;top:.42em;width:26px;height:26px;border-radius:50%;background:var(--accent)}}
#{s.id('lead')}{{font:600 30px/1 Inter;color:var(--muted);margin-bottom:26px;text-transform:uppercase;letter-spacing:.1em}}
""")
    s.header(None)
    s.add(f'<div id="{s.id("chap")}">{html.escape(sc.get("kicker", ""))}</div>')
    s.add(f'<div id="{s.id("big")}">{rich(sc["title"])}</div>')
    # title stays on screen from frame 0 (it is the thumbnail)
    items = []
    for i, b in enumerate(sc["beats"]):
        if b.get("point"):
            items.append(f'<div id="{s.id(f"p{i}")}" class="{s.id("pt")}">{rich(b["point"])}</div>')
            s.tween_in(s.id(f"p{i}"), b["t"] + 0.1, "left")
    if items:
        lead = sc.get("lead", "In this chapter")
        s.add(f'<div id="{s.id("list")}"><div id="{s.id("lead")}">{html.escape(lead)}</div>{"".join(items)}</div>')
        first = next(b["t"] for b in sc["beats"] if b.get("point"))
        s.tween_in(s.id("lead"), first - 0.2, "fade")


def prefix_svg(svg: str, sid: str) -> tuple[str, set[str]]:
    svg = re.sub(r"""(\w[\w:-]*)='([^']*)'""", r'\1="\2"', svg)  # authors may write single-quoted attributes
    ids = set(re.findall(r'\bid="([^"]+)"', svg))
    for i in sorted(ids, key=len, reverse=True):
        svg = re.sub(rf'\bid="{re.escape(i)}"', f'id="{sid}-{i}"', svg)
        svg = svg.replace(f"#{i})", f"#{sid}-{i})").replace(f'href="#{i}"', f'href="#{sid}-{i}"')
    return svg, ids


def scene_explain(s: Scene) -> None:
    sc = s.sc
    s.header(sc.get("title"))
    has_svg = bool(sc.get("svg"))
    notes_left = 1250 if has_svg else 96
    s.css.append(f"""
#{s.id('fig')}{{position:absolute;left:96px;top:215px;width:1120px;height:664px}}
#{s.id('fig')} svg{{width:100%;height:100%;overflow:visible}}
#{s.id('fig')} text{{font-family:Inter,sans-serif}}
#{s.id('notes')}{{position:absolute;left:{notes_left}px;right:96px;top:{250 if has_svg else 260}px}}
#{s.id('notes')} .note{{font-size:{38 if has_svg else 48}px}}
""")
    known = set()
    if has_svg:
        svg, known = prefix_svg(sc["svg"], s.sid)
        s.add(f'<div id="{s.id("fig")}" data-layout-allow-overflow>{svg}</div>')
        s.tween_in(s.id("fig"), 0.3, "fade")
    hidden, notes = [], []
    for i, b in enumerate(sc["beats"]):
        for r in b.get("reveal", []):
            assert r in known, f"{s.sid}: reveal id '{r}' is not in the scene's svg"
            hidden.append(r)
            if r.startswith("draw"):  # stroke-draw lines, arrows and outlines
                s.js.append(f'(function(){{const e=document.getElementById("{s.sid}-{r}");const L=(e.getTotalLength?e.getTotalLength():400)+2;'
                            f'tl.fromTo(e,{{strokeDasharray:L,strokeDashoffset:L,opacity:1}},{{strokeDashoffset:0,opacity:1,duration:.8,ease:"power2.inOut"}},{b["t"] + 0.1:.3f});}})();')
            else:
                s.js.append(f'tl.fromTo("#{s.sid}-{r}",{{opacity:0,scale:.9,transformOrigin:"50% 50%"}},{{opacity:1,scale:1,duration:.5,ease:"back.out(1.6)"}},{b["t"] + 0.1:.3f});')
        for h_ in b.get("highlight", []):
            assert h_ in known, f"{s.sid}: highlight id '{h_}' is not in the scene's svg"
            s.js.append(f'tl.fromTo("#{s.sid}-{h_}",{{scale:1,transformOrigin:"50% 50%"}},{{scale:1.12,duration:.3,yoyo:true,repeat:1,ease:"sine.inOut"}},{b["t"] + 0.2:.3f});')
        if b.get("note"):
            notes.append(f'<div id="{s.id(f"n{i}")}" class="note">{rich(b["note"])}</div>')
            s.tween_in(s.id(f"n{i}"), b["t"] + 0.15, "up")
            if "strike" in notes[-1]:
                s.strikes(s.id(f"n{i}"), b["t"] + 0.9)
    for r in dict.fromkeys(hidden):
        s.js.insert(0, f'gsap.set("#{s.sid}-{r}",{{opacity:0}});')
    s.add(f'<div id="{s.id("notes")}">{"".join(notes)}</div>')


def scene_slide(s: Scene) -> None:
    sc = s.sc
    s.header(sc.get("title"))
    fw, fh, fx, fy = 1216, 684, 96, 205
    s.css.append(f"""
#{s.id('frame')}{{position:absolute;left:{fx}px;top:{fy}px;width:{fw}px;height:{fh}px;overflow:hidden;border-radius:18px;box-shadow:0 18px 50px rgba(29,39,51,.18);background:#fff}}
#{s.id('cam')}{{position:absolute;left:0;top:0;width:{fw}px;height:{fh}px;transform-origin:0 0}}
#{s.id('cam')} img{{position:absolute;left:0;top:0;width:{fw}px;height:{fh}px;object-fit:contain}}
.{s.id('box')}{{position:absolute;border:6px solid var(--accent2);border-radius:10px;opacity:0}}
#{s.id('notes')}{{position:absolute;left:1360px;right:96px;top:215px}}
#{s.id('notes')} .note{{font-size:36px}}
""")
    boxes, notes, cam = [], [], []
    for i, b in enumerate(sc["beats"]):
        if "focus" in b:
            f = b["focus"]
            if f:
                x, y, w, h = f
                sc_ = min(1 / w, 1 / h) * 0.86
                sc_ = max(1.0, min(sc_, 3.0))
                tx = fw / 2 - (x + w / 2) * fw * sc_
                ty = fh / 2 - (y + h / 2) * fh * sc_
                tx, ty = min(0, max(fw - fw * sc_, tx)), min(0, max(fh - fh * sc_, ty))
                cam.append(f'tl.to("#{s.id("cam")}",{{x:{tx:.1f},y:{ty:.1f},scale:{sc_:.3f},duration:1.1,ease:"power2.inOut"}},{b["t"]:.3f});')
                bid = s.id(f"b{i}")
                boxes.append(f'<div id="{bid}" class="{s.id("box")}" style="left:{x * fw:.0f}px;top:{y * fh:.0f}px;width:{w * fw:.0f}px;height:{h * fh:.0f}px;border-width:{6 / sc_:.1f}px"></div>')
                s.js.append(f'tl.fromTo("#{bid}",{{opacity:0,scale:1.08}},{{opacity:1,scale:1,duration:.4,ease:"power2.out"}},{b["t"] + 0.9:.3f});')
                nxt = next((bb["t"] for bb in sc["beats"][i + 1:] if "focus" in bb), None)
                if nxt is not None:
                    s.js.append(f'tl.to("#{bid}",{{opacity:0,duration:.3}},{nxt - 0.1:.3f});')
            else:
                cam.append(f'tl.to("#{s.id("cam")}",{{x:0,y:0,scale:1,duration:1.0,ease:"power2.inOut"}},{b["t"]:.3f});')
        if b.get("note"):
            notes.append(f'<div id="{s.id(f"n{i}")}" class="note">{rich(b["note"])}</div>')
            s.tween_in(s.id(f"n{i}"), b["t"] + 0.15, "up")
    img = f"assets/slides/slide-{int(sc['slide']):03d}.png"
    s.add(f'<div id="{s.id("frame")}"><div id="{s.id("cam")}"><img id="{s.id("img")}" src="{img}" alt="slide {sc["slide"]}">{"".join(boxes)}</div></div>')
    s.js.insert(0, f'gsap.set("#{s.id("cam")}",{{x:0,y:0,scale:1}});')
    s.js += cam
    s.tween_in(s.id("frame"), 0.25, "fade")
    s.add(f'<div id="{s.id("notes")}">{"".join(notes)}</div>')


def steps_block(s: Scene, beats: list[dict], top: int, left: int, right: int, field: str = "step") -> None:
    rows = [(i, b) for i, b in enumerate(beats) if b.get(field)]
    n = len(rows)
    size = 52 if n <= 4 else 46 if n <= 6 else 40
    s.css.append(f"""
#{s.id('steps')}{{position:absolute;left:{left}px;right:{right}px;top:{top}px}}
.{s.id('st')}{{font:500 {size}px/1.25 Inter;margin:0 0 {int(size * .45)}px;padding:8px 18px;border-radius:10px;display:flex;gap:18px;align-items:center}}
.{s.id('st')} .why{{font:500 {max(28, int(size * .66))}px/1.3 Inter;color:var(--muted);margin-left:auto;max-width:42%;text-align:right}}
.{s.id('st')}.ans{{background:#E6F4EA;border:3px solid var(--good);font-weight:700}}
""")
    out = []
    for k, (i, b) in enumerate(rows):
        eid = s.id(f"st{i}")
        why = f'<span class="why">{rich(b["why"])}</span>' if b.get("why") else ""
        cls = f'{s.id("st")} ans' if b.get("answer") else s.id("st")
        out.append(f'<div id="{eid}" class="{cls}"><span>{rich(b[field])}</span>{why}</div>')
        s.tween_in(eid, b["t"] + 0.1, "left")
        if "~~" in b[field]:
            s.strikes(eid, b["t"] + 0.9)
        # the newest line is tinted; earlier ones settle back
        if not b.get("answer"):
            s.js.append(f'tl.fromTo("#{eid}",{{backgroundColor:"rgba(14,124,107,0.12)"}},{{backgroundColor:"rgba(14,124,107,0.12)",duration:.01}},{b["t"] + 0.1:.3f});')
            nxt = rows[k + 1][1]["t"] if k + 1 < n else None
            if nxt is not None:
                s.js.append(f'tl.to("#{eid}",{{backgroundColor:"rgba(14,124,107,0)",duration:.4}},{nxt:.3f});')
    s.add(f'<div id="{s.id("steps")}">{"".join(out)}</div>')


def scene_steps(s: Scene) -> None:
    sc = s.sc
    s.header(sc.get("title"))
    prob = sc.get("problem", "")
    psize = fit(len(plain(prob)), [(110, 44), (200, 38), (320, 33), (9999, 29)])
    s.css.append(f"""
#{s.id('prob')}{{position:absolute;left:96px;right:96px;top:200px;font:500 {psize}px/1.35 Inter;background:var(--card);border-radius:16px;padding:22px 30px;box-shadow:0 8px 30px rgba(29,39,51,.08);border-left:10px solid var(--accent2)}}
""")
    top = 200 + 60 + int(psize * 1.35 * max(1, len(plain(prob)) * psize * 0.52 / 1600)) + 40
    if prob:
        s.add(f'<div id="{s.id("prob")}">{rich(prob)}</div>')
        s.tween_in(s.id("prob"), 0.3, "up")
    steps_block(s, sc["beats"], top if prob else 220, 96, 96)


def timer(s: Scene, i: int, b: dict) -> None:
    tid = s.id(f"tm{i}")
    s.add(f'<div id="{tid}" class="{s.id("timer")}"><div class="lbl">Pause the video and try it</div><div class="bar"><div id="{tid}-fill" class="fill"></div></div></div>')
    t0, d = b["pause_at"], float(b["pause"])
    s.js.append(f'tl.fromTo("#{tid}",{{opacity:0,y:10}},{{opacity:1,y:0,duration:.3}},{t0:.3f});')
    s.js.append(f'tl.fromTo("#{tid}-fill",{{scaleX:1}},{{scaleX:0,duration:{d - 0.3:.2f},ease:"none"}},{t0 + 0.1:.3f});')
    s.js.append(f'tl.to("#{tid}",{{opacity:0,duration:.25}},{t0 + d - 0.2:.3f});')


def scene_question(s: Scene) -> None:
    sc = s.sc
    kind = sc.get("label", "Exam-style question")
    marks = sc.get("marks")
    s.header(None)
    q = sc["q"]
    qsize = fit(len(plain(q)), [(90, 58), (170, 50), (280, 42), (9999, 36)])
    opts = sc.get("options") or []
    s.css.append(f"""
#{s.id('lab')}{{position:absolute;left:96px;top:104px;font:800 40px/1 Outfit,Inter;color:var(--accent2)}}
#{s.id('marks')}{{position:absolute;right:96px;top:98px;font:700 28px/1 Inter;background:var(--ink);color:var(--paper);padding:12px 22px;border-radius:40px}}
#{s.id('q')}{{position:absolute;left:96px;right:96px;top:200px;font:600 {qsize}px/1.32 Inter}}
#{s.id('opts')}{{position:absolute;left:96px;right:96px;top:{200 + int(qsize * 1.32 * (1 + len(plain(q)) * qsize * .5 // 1700)) + 70}px;display:grid;grid-template-columns:1fr 1fr;gap:30px 40px}}
.{s.id('op')}{{font:500 46px/1.25 Inter;background:var(--card);border:3px solid var(--soft);border-radius:18px;padding:28px 30px;display:flex;gap:20px;align-items:center}}
.{s.id('op')} .L{{flex:0 0 64px;height:64px;border-radius:50%;background:var(--soft);font:800 34px/64px Outfit,Inter;text-align:center}}
.{s.id('timer')}{{position:absolute;left:560px;right:560px;top:790px;opacity:0;text-align:center}}
.{s.id('timer')} .lbl{{font:700 34px/1 Inter;color:var(--accent2);margin-bottom:16px}}
.{s.id('timer')} .bar{{height:14px;border-radius:7px;background:var(--soft);overflow:hidden}}
.{s.id('timer')} .fill{{height:100%;background:var(--accent2);transform-origin:left center}}
""")
    s.add(f'<div id="{s.id("lab")}">{html.escape(kind)}</div>')
    s.tween_in(s.id("lab"), 0.1, "fade")
    if marks:
        s.add(f'<div id="{s.id("marks")}">[{marks} mark{"s" if int(marks) != 1 else ""}]</div>')
        s.tween_in(s.id("marks"), 0.2, "pop")
    s.add(f'<div id="{s.id("q")}">{rich(q)}</div>')
    s.tween_in(s.id("q"), 0.25, "up")
    if opts:
        tiles = "".join(f'<div id="{s.id(f"o{k}")}" class="{s.id("op")}"><span class="L">{"ABCD"[k]}</span><span>{rich(o)}</span></div>' for k, o in enumerate(opts))
        s.add(f'<div id="{s.id("opts")}">{tiles}</div>')
        for k in range(len(opts)):
            s.tween_in(s.id(f"o{k}"), 0.6 + 0.12 * k, "up")
    reveal_t = None
    for i, b in enumerate(sc["beats"]):
        if b.get("pause"):
            timer(s, i, b)
        if b.get("reveal_answer") and reveal_t is None:
            reveal_t = b["t"]
    if opts and reveal_t is not None:
        c = int(sc["correct"])
        for k in range(len(opts)):
            if k == c:
                s.js.append(f'tl.to("#{s.id(f"o{k}")}",{{backgroundColor:"#E6F4EA",borderColor:"#2B8A3E",scale:1.04,duration:.4}},{reveal_t + 0.1:.3f});')
                s.js.append(f'tl.to("#{s.id(f"o{k}")} .L",{{backgroundColor:"#2B8A3E",color:"#fff",duration:.4}},{reveal_t + 0.1:.3f});')
            else:
                s.js.append(f'tl.to("#{s.id(f"o{k}")}",{{opacity:.35,duration:.4}},{reveal_t + 0.1:.3f});')
    if any(b.get("step") for b in sc["beats"]):
        # working appears below the question (no options) or replaces the options area
        top = 200 + int(qsize * 1.32 * (1 + len(plain(q)) * qsize * .5 // 1700)) + 70
        if opts:
            first = next(b["t"] for b in sc["beats"] if b.get("step"))
            s.js.append(f'tl.to("#{s.id("opts")}",{{opacity:0,duration:.3}},{first - 0.1:.3f});')
        steps_block(s, sc["beats"], top, 96, 96)


def scene_summary(s: Scene) -> None:
    sc = s.sc
    s.header(sc.get("title", "Revision"))
    pts = [(i, b) for i, b in enumerate(sc["beats"]) if b.get("point")]
    cols = 2 if len(pts) > 3 else 1
    size = 46 if len(pts) <= 4 else 40 if len(pts) <= 6 else 34
    s.css.append(f"""
#{s.id('grid')}{{position:absolute;left:96px;right:96px;top:230px;display:grid;grid-template-columns:repeat({cols},1fr);gap:24px 30px}}
.{s.id('card')}{{background:var(--card);border-radius:18px;padding:30px 32px;font:500 {size}px/1.32 Inter;display:flex;gap:20px;box-shadow:0 6px 24px rgba(29,39,51,.07)}}
.{s.id('card')} .k{{flex:0 0 56px;height:56px;border-radius:14px;background:var(--accent);color:#fff;font:800 32px/56px Outfit,Inter;text-align:center}}
""")
    cards = []
    for k, (i, b) in enumerate(pts, 1):
        eid = s.id(f"c{i}")
        cards.append(f'<div id="{eid}" class="{s.id("card")}"><span class="k">{k}</span><span>{rich(b["point"])}</span></div>')
        s.tween_in(eid, b["t"] + 0.1, "up")
    s.add(f'<div id="{s.id("grid")}">{"".join(cards)}</div>')


BUILDERS = {"title": scene_title, "explain": scene_explain, "slide": scene_slide,
            "steps": scene_steps, "question": scene_question, "summary": scene_summary}

# ---------------------------------------------------------------- project files

def captions_html(groups: list[dict], total: float) -> str:
    divs, js = [], []
    for i, g in enumerate(groups):
        d = round(g["end"] - g["start"], 3)
        divs.append(f'<div id="cap{i}" class="clip cap" data-start="{g["start"]}" data-duration="{d}"><span id="cap{i}-t">{html.escape(g["text"])}</span></div>')
        js.append(f'tl.fromTo("#cap{i}-t",{{opacity:0}},{{opacity:1,duration:.12}},{g["start"]:.3f});')
    return f"""<template>
<style>
#root{{position:absolute;inset:0;pointer-events:none}}
.cap{{position:absolute;left:0;right:0;bottom:84px;text-align:center;overflow:visible}}
.cap span{{display:inline-block;font:600 46px/1.25 Inter,sans-serif;color:#fff;background:rgba(20,27,36,.82);padding:10px 26px;border-radius:14px;max-width:1500px}}
</style>
<div id="root" data-composition-id="captions" data-width="{W}" data-height="{H}" data-duration="{total}">
{chr(10).join(divs)}
</div>
<script>
const tl = gsap.timeline({{ paused: true }});
{chr(10).join(js)}
window.__timelines["captions"] = tl;
</script>
</template>
"""


def index_html(chapter: dict, total: float, burn: bool) -> str:
    hosts = []
    for sc in chapter["scenes"]:
        sid = sc["sid"]
        hosts.append(f'<div id="{sid}" data-composition-id="{sid}" data-composition-src="compositions/{sid}.html" '
                     f'data-start="{sc["start"]}" data-duration="{sc["dur"]}" data-track-index="1" data-track-kind="graphics" '
                     f'data-width="{W}" data-height="{H}"></div>')
    if burn:
        hosts.append(f'<div id="captions" data-composition-id="captions" data-composition-src="compositions/captions.html" '
                     f'data-start="0" data-duration="{total}" data-track-index="2" data-track-kind="captions" '
                     f'data-width="{W}" data-height="{H}" style="z-index:10"></div>')
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width={W}, height={H}" />
<script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>
<style>
*{{margin:0;padding:0;box-sizing:border-box}}
html,body{{width:{W}px;height:{H}px;overflow:hidden;background:{THEME['paper']}}}
#root{{width:100%;height:100%;position:relative;background:{THEME['paper']}}}
</style>
</head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-duration="{total}" data-width="{W}" data-height="{H}">
{chr(10).join(hosts)}
<audio id="voice" class="clip" src="assets/voice.wav" data-start="0" data-duration="{total}" data-track-index="3" data-volume="1"></audio>
</div>
<script>
const tl = gsap.timeline({{ paused: true }});
window.__timelines["main"] = tl;
</script>
</body>
</html>
"""


def run_cli(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    assert PLUGIN_CLI, "HyperFrames plugin CLI not found"
    return subprocess.run(["node", str(PLUGIN_CLI), *args], cwd=cwd, env=ENV, text=True, encoding="utf-8",
                          errors="replace", capture_output=True)


def build_chapter(proj: Path, course: dict, cid: str, render: bool, asr: bool, draft: bool, snap: bool = False) -> None:
    chapter = json.loads((proj / "chapters" / f"{cid}.json").read_text(encoding="utf-8"))
    chapter.setdefault("id", cid)
    print(f"[{cid}] {chapter['title']}", flush=True)
    for k, sc in enumerate(chapter["scenes"], 1):
        sc["sid"] = f"s{k:02d}"
        assert sc["type"] in BUILDERS, f"{cid} scene {k}: unknown type {sc['type']}"
        assert sc.get("beats"), f"{cid} scene {k}: no beats"
    beats = [b for sc in chapter["scenes"] for b in sc["beats"]]
    voice_beats(beats, course, proj / "build" / "tts")
    total = lay_out(chapter)

    out_dir = proj / "build" / cid
    if out_dir.exists():
        shutil.rmtree(out_dir / "compositions", ignore_errors=True)
    (out_dir / "compositions").mkdir(parents=True, exist_ok=True)
    (out_dir / "assets" / "slides").mkdir(parents=True, exist_ok=True)
    write_voice(chapter, total, out_dir / "assets" / "voice.wav")
    for sc in chapter["scenes"]:
        s = Scene(sc["sid"], sc, chapter, course)
        BUILDERS[sc["type"]](s)
        (out_dir / "compositions" / f"{sc['sid']}.html").write_text(s.html(), encoding="utf-8")
        if sc["type"] == "slide":
            src = proj / "slides" / f"slide-{int(sc['slide']):03d}.png"
            shutil.copy2(src, out_dir / "assets" / "slides" / src.name)
    groups = caption_groups(chapter)
    burn = course.get("burn_captions", True)
    (out_dir / "compositions" / "captions.html").write_text(captions_html(groups, total), encoding="utf-8")
    (out_dir / "index.html").write_text(index_html(chapter, total, burn), encoding="utf-8")
    (out_dir / "hyperframes.json").write_text(json.dumps({"paths": {"blocks": "compositions", "assets": "assets"}, "authoringSkill": "hyperframes"}, indent=1))
    (out_dir / "meta.json").write_text(json.dumps({"id": cid, "name": chapter["title"]}))
    final = proj / "out"
    final.mkdir(exist_ok=True)
    (final / f"{cid}.srt").write_text(srt(groups), encoding="utf-8")
    (out_dir / "timing.json").write_text(json.dumps([{"sid": sc["sid"], "type": sc["type"], "start": sc["start"], "dur": sc["dur"],
        "beats": [{"t": round(sc["start"] + b["t"], 2), "say": b["say"]} for b in sc["beats"]]} for sc in chapter["scenes"]], indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"  {len(chapter['scenes'])} scenes, {len(beats)} beats, {total / 60:.1f} min -> {out_dir}", flush=True)

    chk = run_cli(["check", "--json"], out_dir)
    try:
        rep = json.loads(chk.stdout[chk.stdout.index("{"):])
        errs = [f for f in rep.get("findings", rep.get("issues", [])) if f.get("severity") == "error"]
    except (ValueError, AttributeError):
        rep, errs = None, []
    (out_dir / "check.json").write_text(chk.stdout, encoding="utf-8")
    print(f"  check: exit {chk.returncode}, {len(errs)} errors (build/{cid}/check.json)", flush=True)

    if snap:
        at = ",".join(f"{sc['start'] + sc['dur'] - 0.6:.2f}" for sc in chapter["scenes"])
        r = run_cli(["snapshot", "--at", at, "--no-end", "-o", str(proj / "snap" / cid)], out_dir)
        print(f"  snapshots: snap/{cid}/contact-sheet*.jpg (each scene's last frame)" if r.returncode == 0 else f"  snapshot failed: {r.stderr[-300:]}", flush=True)

    if render:
        mp4 = final / f"{cid}.mp4"
        r = run_cli(["render", ".", "-o", str(mp4), "--quality", "draft" if draft else "looks", "--quiet"], out_dir)
        (out_dir / "render.log").write_text(r.stdout + r.stderr, encoding="utf-8")
        if r.returncode or not mp4.exists():
            sys.exit(f"  render failed, see build/{cid}/render.log")
        qc(mp4, total, out_dir, asr, chapter)


def qc(mp4: Path, total: float, out_dir: Path, asr: bool, chapter: dict) -> None:
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp4)],
                           capture_output=True, text=True).stdout.strip()
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(mp4), "-vf", "blackdetect=d=0.5:pix_th=0.10",
                        "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    lufs = re.findall(r"I:\s+(-?[\d.]+) LUFS", r)
    blacks = r.count("black_start")
    report = {"duration": float(probe or 0), "expected": total, "lufs": float(lufs[-1]) if lufs else None, "black_segments": blacks}
    if asr:
        report["asr"] = asr_check(out_dir, chapter)
    (out_dir / "qc.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(f"  QC: {report['duration']:.1f}s (expected {total:.1f}), {report['lufs']} LUFS, {blacks} black segments"
          + (f", ASR worst beats: {report['asr'][:3]}" if asr else ""), flush=True)


def asr_check(out_dir: Path, chapter: dict) -> list:
    """Transcribe the voice track and score each beat against its script (word overlap)."""
    r = run_cli(["transcribe", "assets/voice.wav", "--model", "small.en", "--json"], out_dir)
    words = json.loads((out_dir / "assets" / "transcript.json").read_text(encoding="utf-8"))
    words = words.get("words", words) if isinstance(words, dict) else words
    scores = []
    for sc in chapter["scenes"]:
        for b in sc["beats"]:
            # whisper timings drift and it writes digits ("6.02"), so pad the window and also score against the caption text
            t0, t1 = sc["start"] + b["t"] - 0.8, sc["start"] + b["t"] + b["dur"] + 0.8
            heard = " ".join(w["text"] for w in words if w["end"] > t0 and w["start"] < t1)
            norm = lambda x: re.sub(r"[^a-z0-9 ]", " ", plain(x).lower().replace("×", " times ")).split()
            h = norm(heard)
            recall = lambda ref: sum(w_ in h for w_ in norm(ref)) / max(1, len(norm(ref)))  # share of script words heard
            ratio = max(recall(b["say"]), recall(b.get("sub", b["say"])))
            scores.append({"t": round(t0, 1), "score": round(ratio, 2), "say": b["say"], "heard": heard})
    scores.sort(key=lambda x: x["score"])
    (out_dir / "asr.json").write_text(json.dumps(scores, indent=1, ensure_ascii=False), encoding="utf-8")
    return [(x["t"], x["score"]) for x in scores if x["score"] < 0.8]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--chapter", nargs="*")
    ap.add_argument("--render", action="store_true")
    ap.add_argument("--asr", action="store_true")
    ap.add_argument("--draft", action="store_true")
    ap.add_argument("--snap", action="store_true", help="snapshot each scene's last frame for review")
    a = ap.parse_args()
    proj = Path(a.project).resolve()
    course = json.loads((proj / "course.json").read_text(encoding="utf-8"))
    for cid in a.chapter or course["chapters"]:
        build_chapter(proj, course, cid, a.render, a.asr, a.draft, a.snap)


if __name__ == "__main__":
    main()
