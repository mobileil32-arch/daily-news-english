#!/usr/bin/env python3
"""Daily News English v2: builds the day's lesson videos (two stories) and the archive.

Usage:
  python3 make_episode.py --is-workday [YYYY-MM-DD]        # prints yes/no (KST weekdays, Korean public holidays off)
  python3 make_episode.py DAY_JSON --out OUT --models MODELDIR --icons ICONS_JSON \
      [--archive-dir DIR_WITH_OLD_archive_FILES] [--preview]

DAY_JSON holds {"date","weekday_ko","stories":[story, story]} (schema in RUNBOOK.md).
Writes OUT/videos/<date>-<id>.mp4, OUT/archive/index.json, OUT/archive/<YYYY-MM>.json,
OUT/index.html and prints {"files": [...paths to publish...], "durations": {...}}.

Video structure for each story:
  intro -> STEP 1 whole story, no subtitles (illustrated news graphics)
        -> STEP 2 each sentence: no subtitles once, with subtitles twice,
                  then a mini lesson for each key expression that first appears in it
        -> STEP 3 key expression recap
        -> STEP 4 whole story, no subtitles
        -> STEP 5 whole story with subtitles -> outro
"""
import argparse, datetime as dt, json, math, os, re, shutil, subprocess, sys, tempfile
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H, FPS, SR = 1920, 1080, 30, 24000
SPF = SR // FPS  # audio samples per video frame

PAPER = (244, 241, 234); INK = (17, 17, 17); RED = (214, 40, 40)
GRAY = (104, 100, 94); LIGHT = (214, 208, 198); WHITE = (255, 255, 255); SOFT = (238, 233, 224)
SUB_HL = [(255, 210, 63), (120, 200, 255)]
CARD_HL = [RED, (31, 110, 200)]

EN_FONT = "/usr/share/fonts/opentype/inter/Inter-{}.otf"
KO_FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-{}.ttc"
HANGUL = re.compile(r"[ㄱ-ㆎ가-힣]")

STEPS = [
    ("STEP 1", "전체 듣기", "자막 없이 뉴스 전체를 들어보세요"),
    ("STEP 2", "문장별 연습", "자막 없이 한 번, 자막과 함께 두 번 + 표현 익히기"),
    ("STEP 3", "핵심 표현", "오늘 뉴스의 주요 표현 다시 보기"),
    ("STEP 4", "다시 듣기", "자막 없이 전체를 다시 들어보세요"),
    ("STEP 5", "자막과 함께", "마지막으로 자막을 보며 전체 듣기"),
]

# ---------------------------------------------------------------- workday check
def is_workday(d):
    if d.weekday() >= 5:
        return False
    try:
        import holidays
        return d not in holidays.KR(years=d.year)
    except Exception as e:  # holidays package missing: weekends only
        print(f"warning: holiday check skipped ({e})", file=sys.stderr)
        return True

# ---------------------------------------------------------------- fonts
_fc, _ko_index = {}, [None]

def _ko_idx():
    if _ko_index[0] is None:
        _ko_index[0] = 1
        for i in range(6):
            try:
                f = ImageFont.truetype(KO_FONT.format("Regular"), 20, index=i)
                if "KR" in " ".join(f.getname()):
                    _ko_index[0] = i
                    break
            except Exception:
                break
    return _ko_index[0]

def font(size, weight="Regular", ko=False):
    key = (size, weight, ko)
    if key not in _fc:
        if ko:
            kw = {"Regular": "Regular", "Medium": "Medium", "SemiBold": "Bold", "Bold": "Bold",
                  "ExtraBold": "Black", "Black": "Black"}[weight]
            _fc[key] = ImageFont.truetype(KO_FONT.format(kw), size, index=_ko_idx())
        else:
            _fc[key] = ImageFont.truetype(EN_FONT.format(weight), size)
    return _fc[key]

def tfont(text, size, weight="Regular"):
    return font(size, weight, bool(HANGUL.search(text or "")))

# ---------------------------------------------------------------- text layout
def phrase_re(p):
    return re.compile(r"(?<![a-z])" + re.escape(p.strip().lower()) + r"(?![a-z])")

def tokens_with_highlights(text, phrases):
    low = text.lower()
    spans = []
    for i, p in enumerate(phrases or []):
        if not p or not p.strip():
            continue
        for m in phrase_re(p).finditer(low):
            spans.append((m.start(), m.end(), i % 2))
    toks = []
    for m in re.finditer(r"\S+", text):
        c = next((ci for s, e, ci in spans if m.start() < e and m.end() > s), None)
        toks.append((m.group(), c))
    return toks

def wrap_tokens(toks, f, maxw):
    lines, cur, curw = [], [], 0
    sp = f.getlength(" ")
    for w, c in toks:
        ww = f.getlength(w)
        add = ww if not cur else sp + ww
        if cur and curw + add > maxw:
            lines.append(cur); cur, curw = [(w, c)], ww
        else:
            cur.append((w, c)); curw += add
    if cur:
        lines.append(cur)
    return lines

def draw_lines(d, lines, f, x0, x1, y, lh, base, hl_cols, center=True):
    sp = f.getlength(" ")
    for line in lines:
        lw = sum(f.getlength(w) for w, _ in line) + sp * (len(line) - 1)
        x = (x0 + x1 - lw) / 2 if center else x0
        for w, c in line:
            d.text((x, y), w, font=f, fill=base if c is None else hl_cols[c])
            x += f.getlength(w) + sp
        y += lh
    return y

def plain_lines(text, f, maxw):
    return wrap_tokens([(w, None) for w in (text or "").split()], f, maxw)

def fit_one_line(text, f, maxw):
    if f.getlength(text) <= maxw:
        return text
    while text and f.getlength(text + "…") > maxw:
        text = text[:-1]
    return text.rstrip() + "…"

# ---------------------------------------------------------------- icons
class Icons:
    def __init__(self, path):
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        self.icons, self.w, self.h = d["icons"], d.get("width", 32), d.get("height", 32)
        self.aliases = d.get("aliases", {})
        self.cache, self.tmp = {}, tempfile.mkdtemp(prefix="ic_")

    def resolve(self, name):
        n = (name or "").strip().lower().replace(" ", "-").replace("_", "-")
        if n in self.icons:
            return n
        if n in self.aliases:
            return self.aliases[n].get("parent", "newspaper")
        cands = [k for k in self.icons if n and n in k]
        if cands:
            return sorted(cands, key=len)[0]
        print(f"warning: icon '{name}' not found, using newspaper", file=sys.stderr)
        return "newspaper"

    def get(self, name, size):
        n = self.resolve(name)
        key = (n, size)
        if key not in self.cache:
            ic = self.icons[n]
            w, h = ic.get("width", self.w), ic.get("height", self.h)
            svg = os.path.join(self.tmp, f"{n}.svg")
            with open(svg, "w") as fh:
                fh.write(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}">{ic["body"]}</svg>')
            png = os.path.join(self.tmp, f"{n}_{size}.png")
            subprocess.run(["rsvg-convert", "-w", str(size), "-h", str(size), "-o", png, svg], check=True)
            self.cache[key] = Image.open(png).convert("RGBA")
        return self.cache[key]

ICONS = None

# ---------------------------------------------------------------- frames
def canvas(bg=PAPER):
    im = Image.new("RGB", (W, H), bg)
    return im, ImageDraw.Draw(im)

def header(d, day):
    d.rectangle([0, 0, W, 118], fill=RED)
    d.text((96, 34), "DAILY NEWS ENGLISH", font=font(48, "ExtraBold"), fill=WHITE)
    ds = f"{day['date'].replace('-', '.')} ({day.get('weekday_ko', '')})"
    f = font(42, "Medium", True)
    d.text((W - 96 - f.getlength(ds), 36), ds, font=f, fill=WHITE)

def chip(d, label, counter=None, n_dots=0, cur=None):
    f = font(40, "Bold", True)
    tw = f.getlength(label)
    d.rounded_rectangle([96, 160, 96 + tw + 56, 226], radius=33, fill=INK)
    d.text((124, 168), label, font=f, fill=WHITE)
    xr = W - 96
    if counter:
        fc = font(46, "Bold")
        d.text((xr - fc.getlength(counter), 168), counter, font=fc, fill=INK)
        xr -= fc.getlength(counter) + 40
    if n_dots:
        widths = [64 if i == cur else 22 for i in range(n_dots)]
        x = xr - (sum(widths) + 14 * (n_dots - 1))
        for i, wd in enumerate(widths):
            col = RED if i == cur else (INK if cur is not None and i < cur else LIGHT)
            d.rounded_rectangle([x, 182, x + wd, 204], radius=11, fill=col)
            x += wd + 14

def paste_icon(im, name, size, cx, cy, disc=True):
    d = ImageDraw.Draw(im)
    if disc:
        r = int(size * 0.66)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=SOFT)
    ic = ICONS.get(name, size)
    im.paste(ic, (int(cx - size / 2), int(cy - size / 2)), ic)

def big_text(d, vis, x, y, size, center=True, maxw=1500):
    """Draws vis['big'] or 'from -> to'. Returns height used."""
    if vis.get("from") and vis.get("to"):
        fa, fb = font(int(size * 0.72), "Bold"), font(size, "ExtraBold")
        a, arrow, b = vis["from"], "  →  ", vis["to"]
        total = fa.getlength(a) + fa.getlength(arrow) + fb.getlength(b)
        while total > maxw and size > 60:
            size -= 8
            fa, fb = font(int(size * 0.72), "Bold"), font(size, "ExtraBold")
            total = fa.getlength(a) + fa.getlength(arrow) + fb.getlength(b)
        x0 = x - total / 2 if center else x
        off = (size - int(size * 0.72)) * 0.8
        d.text((x0, y + off), a, font=fa, fill=GRAY)
        d.text((x0 + fa.getlength(a), y + off), arrow, font=fa, fill=RED)
        d.text((x0 + fa.getlength(a) + fa.getlength(arrow), y), b, font=fb, fill=INK)
        return size * 1.15
    if vis.get("big"):
        t = str(vis["big"])
        f = tfont(t, size, "ExtraBold")
        while f.getlength(t) > maxw and size > 60:
            size -= 8
            f = tfont(t, size, "ExtraBold")
        d.text((x - f.getlength(t) / 2 if center else x, y), t, font=f, fill=INK)
        return size * 1.15
    return 0

def draw_visual(im, box, vis, compact=False):
    d = ImageDraw.Draw(im)
    x0, y0, x1, y1 = box
    d.rounded_rectangle(box, radius=28, fill=WHITE, outline=LIGHT, width=3)
    vis = vis or {}
    names = (vis.get("icons") or ["newspaper"])[:3]
    has_text = bool(vis.get("big") or (vis.get("from") and vis.get("to")))
    label = vis.get("label", "")
    if not compact:
        n = len(names)
        isz = 230 if has_text else 330
        if n >= 3:
            isz = int(isz * 0.85)
        disc = isz * 1.32
        text_h = (150 * 1.15 if has_text else 0) + (72 if label else 0)
        total = disc + (26 if text_h else 0) + text_h
        top = y0 + ((y1 - y0) - total) / 2
        gap = int(isz * 1.6)
        cx0 = (x0 + x1) / 2 - gap * (n - 1) / 2
        for i, nm in enumerate(names):
            paste_icon(im, nm, isz, cx0 + i * gap, top + disc / 2)
        y = top + disc + 26
        if has_text:
            y += big_text(d, vis, (x0 + x1) / 2, y - 12, 150, maxw=(x1 - x0) - 160)
        if label:
            f = tfont(label, 54, "Bold")
            t = fit_one_line(label, f, (x1 - x0) - 160)
            d.text(((x0 + x1) / 2 - f.getlength(t) / 2, y + 2), t, font=f, fill=RED)
    else:
        isz = 190
        n = min(len(names), 2)
        cy = (y0 + y1) / 2
        for i in range(n):
            paste_icon(im, names[i], isz, x0 + 70 + isz * 0.66 + i * isz * 1.45, cy)
        tx = x0 + 70 + isz * 1.32 + (n - 1) * isz * 1.45 + 60
        maxw = x1 - 60 - tx
        th = 0
        if has_text:
            th = 120 * 1.15
        if label:
            th += 60
        y = cy - th / 2
        if has_text:
            y += big_text(d, vis, tx, y, 120, center=False, maxw=maxw)
        if label:
            f = tfont(label, 46, "Bold")
            d.text((tx, y + 4), fit_one_line(label, f, maxw), font=f, fill=RED)

def lower_third(d, story):
    y0, y1 = 930, 1020
    d.rectangle([96, y0, 96 + 190, y1], fill=RED)
    f = font(40, "Black")
    d.text((96 + 95 - f.getlength("NEWS") / 2, y0 + 22), "NEWS", font=f, fill=WHITE)
    d.rectangle([96 + 190, y0, W - 96, y1], fill=INK)
    fh = font(42, "Bold")
    t = fit_one_line(story["headline_en"], fh, W - 96 - (96 + 190) - 70)
    d.text((96 + 190 + 36, y0 + 20), t, font=fh, fill=WHITE)

ZONE = (96, 630, W - 96, 1020)

def zone_subtitle(d, s, with_ko=True):
    x0, y0, x1, y1 = ZONE
    d.rounded_rectangle(ZONE, radius=28, fill=INK)
    maxw = (x1 - x0) - 120
    toks = tokens_with_highlights(s["en"], s.get("hl"))
    for es, ks in ((60, 42), (56, 40), (52, 38), (48, 36), (44, 34)):
        fe = font(es, "SemiBold")
        el = wrap_tokens(toks, fe, maxw)
        elh = int(es * 1.32)
        fk = font(ks, "Medium", True)
        kl = plain_lines(s["ko"], fk, maxw) if with_ko else []
        klh = int(ks * 1.45)
        total = len(el) * elh + (24 + len(kl) * klh if kl else 0)
        if total <= (y1 - y0) - 60:
            break
    y = y0 + ((y1 - y0) - total) / 2 - 6
    y = draw_lines(d, el, fe, x0 + 60, x1 - 60, y, elh, WHITE, SUB_HL)
    if kl:
        draw_lines(d, kl, fk, x0 + 60, x1 - 60, y + 24, klh, (200, 196, 188), SUB_HL)

def frame_listen(day, story, label, idx, counter=None):
    im, d = canvas()
    header(d, day)
    chip(d, label, counter, len(story["sentences"]), idx)
    draw_visual(im, (96, 252, W - 96, 900), story["sentences"][idx].get("visual"))
    lower_third(d, story)
    return im

def frame_sub(day, story, label, idx, counter=None, with_ko=True):
    im, d = canvas()
    header(d, day)
    chip(d, label, counter, len(story["sentences"]), idx)
    draw_visual(im, (96, 252, W - 96, 600), story["sentences"][idx].get("visual"), compact=True)
    zone_subtitle(d, story["sentences"][idx], with_ko)
    return im

def frame_step_card(day, k):
    im, d = canvas(RED)
    tag, title, desc = STEPS[k]
    cx = W // 2
    f0 = font(64, "Black")
    d.text((cx - f0.getlength(tag) / 2, 250), tag, font=f0, fill=(255, 214, 210))
    f1 = font(120, "Black", True)
    d.text((cx - f1.getlength(title) / 2, 340), title, font=f1, fill=WHITE)
    f2 = font(48, "Medium", True)
    d.text((cx - f2.getlength(desc) / 2, 520), desc, font=f2, fill=(255, 226, 222))
    fw = font(34, "Bold", True)
    cw = 300
    x = cx - (cw * 5 + 24 * 4) // 2
    for i, (_, ti, _) in enumerate(STEPS):
        on, done = i == k, i < k
        d.rounded_rectangle([x, 760, x + cw, 860], radius=20, fill=WHITE if on else ((168, 28, 28) if done else (190, 34, 34)))
        lab = f"{i + 1}  {ti}"
        d.text((x + (cw - fw.getlength(lab)) / 2, 787), lab, font=fw, fill=RED if on else (255, 214, 210))
        x += cw + 24
    return im

def frame_intro(day, story):
    im, d = canvas()
    header(d, day)
    cx = W // 2
    t = f"오늘의 뉴스 {story.get('id', '').upper()}".strip()
    if story.get("topic_ko"):
        t += f" · {story['topic_ko']}"
    f = font(50, "Bold", True)
    d.text((cx - f.getlength(t) / 2, 230), t, font=f, fill=RED)
    vis = story["sentences"][0].get("visual") or {}
    icons = (vis.get("icons") or ["newspaper"])[:3]
    for i, nm in enumerate(icons):
        paste_icon(im, nm, 150, cx + (i - (len(icons) - 1) / 2) * 240, 400)
    fh = font(92, "ExtraBold")
    lines = plain_lines(story["headline_en"], fh, W - 260)[:3]
    y = draw_lines(d, lines, fh, 130, W - 130, 540, 110, INK, SUB_HL)
    fk = font(50, "Medium", True)
    d.text((cx - fk.getlength(story["headline_ko"]) / 2, y + 26), story["headline_ko"], font=fk, fill=GRAY)
    fs = font(34, "Medium", True)
    s = "  ·  ".join(f"{i + 1} {ti}" for i, (_, ti, _) in enumerate(STEPS))
    d.text((cx - fs.getlength(s) / 2, 985), s, font=fs, fill=GRAY)
    return im

def ex_match(ex):
    return ex.get("match") or ex["phrase"]

def frame_mini(day, story, ex, shown, label="STEP 2 · 표현 익히기"):
    """Expression mini lesson: phrase, meaning, examples revealed one by one."""
    im, d = canvas()
    header(d, day)
    chip(d, label)
    fp = font(104, "ExtraBold")
    phrase = ex["phrase"]
    while fp.getlength(phrase) > W - 192 and fp.size > 60:
        fp = font(fp.size - 8, "ExtraBold")
    d.text((96, 250), phrase, font=fp, fill=INK)
    d.rectangle([96, 250 + fp.size + 22, 96 + min(fp.getlength(phrase), W - 192), 250 + fp.size + 32], fill=RED)
    fm = font(52, "Bold", True)
    d.text((96, 420), ex["meaning"], font=fm, fill=INK)
    if ex.get("note"):
        d.text((96, 494), fit_one_line(ex["note"], font(34, "Regular", True), W - 192), font=font(34, "Regular", True), fill=GRAY)
    x0, y0, x1, y1 = 96, 570, W - 96, 1020
    d.rounded_rectangle([x0, y0, x1, y1], radius=28, fill=WHITE, outline=LIGHT, width=3)
    exs = ex.get("examples") or []
    if not exs:
        return im
    rh = (y1 - y0 - 40) / max(3, len(exs))
    fe, fk = font(42, "SemiBold"), font(32, "Medium", True)
    fnum = font(34, "Bold")
    for k, e in enumerate(exs):
        ry = y0 + 26 + k * rh
        active = k == shown - 1
        visible = k < shown
        cx, cy = x0 + 70, ry + 36
        d.ellipse([cx - 28, cy - 28, cx + 28, cy + 28], fill=RED if active else (LIGHT if not visible else INK))
        n = str(k + 1)
        d.text((cx - fnum.getlength(n) / 2, cy - 22), n, font=fnum, fill=WHITE)
        if not visible:
            continue
        hl = e.get("hl") or [ex_match(ex), ex["phrase"]]
        col = INK if active else GRAY
        lines = wrap_tokens(tokens_with_highlights(e["en"], hl), fe, (x1 - x0) - 180)[:1]
        draw_lines(d, lines, fe, x0 + 130, x1 - 50, ry + 8, 54, col, CARD_HL, center=False)
        if e.get("ko"):
            d.text((x0 + 130, ry + 70), fit_one_line(e["ko"], fk, (x1 - x0) - 180), font=fk, fill=GRAY)
    return im

def frame_recap(day, story, k):
    ex = story["expressions"][k]
    im, d = canvas()
    header(d, day)
    chip(d, "STEP 3 · 핵심 표현", f"{k + 1} / {len(story['expressions'])}")
    fp = font(116, "ExtraBold")
    phrase = ex["phrase"]
    while fp.getlength(phrase) > W - 192 and fp.size > 64:
        fp = font(fp.size - 8, "ExtraBold")
    d.text((96, 262), phrase, font=fp, fill=INK)
    d.rectangle([96, 262 + fp.size + 26, 96 + min(fp.getlength(phrase), W - 192), 262 + fp.size + 38], fill=RED)
    d.text((96, 450), ex["meaning"], font=font(56, "Bold", True), fill=INK)
    if ex.get("note"):
        fn = font(38, "Regular", True)
        d.text((96, 534), fit_one_line(ex["note"], fn, W - 192), font=fn, fill=GRAY)
    x0, y0, x1, y1 = 96, 600, W - 96, 1030
    d.rounded_rectangle([x0, y0, x1, y1], radius=28, fill=WHITE, outline=LIGHT, width=3)
    rx = phrase_re(ex_match(ex))
    news = next((s for s in story["sentences"] if rx.search(s["en"].lower())), None)
    e0 = (ex.get("examples") or [{}])[0]
    fl, fe, fk = font(30, "Bold", True), font(40, "SemiBold"), font(30, "Medium", True)
    y = y0 + 26
    for label, en, ko in (("뉴스 속 문장", news and news["en"], news and news["ko"]), ("예문", e0.get("en"), e0.get("ko"))):
        if not en:
            continue
        d.text((x0 + 48, y), label, font=fl, fill=RED)
        y += 44
        lines = wrap_tokens(tokens_with_highlights(en, [ex_match(ex), ex["phrase"]]), fe, (x1 - x0) - 96)[:2]
        y = draw_lines(d, lines, fe, x0 + 48, x1 - 48, y, 52, INK, CARD_HL, center=False)
        if ko:
            d.text((x0 + 48, y + 2), fit_one_line(ko, fk, (x1 - x0) - 96), font=fk, fill=GRAY)
            y += 44
        y += 22
    return im

def frame_outro(day, story):
    im, d = canvas(RED)
    cx = W // 2
    t1 = "오늘도 수고하셨습니다"
    f1 = font(96, "Black", True)
    d.text((cx - f1.getlength(t1) / 2, 200), t1, font=f1, fill=WHITE)
    t2 = "See you next time."
    f2 = font(54, "Bold")
    d.text((cx - f2.getlength(t2) / 2, 340), t2, font=f2, fill=(255, 226, 222))
    t3 = "오늘의 표현"
    f3 = font(40, "Bold", True)
    d.text((cx - f3.getlength(t3) / 2, 520), t3, font=f3, fill=(255, 214, 210))
    fp = font(50, "SemiBold")
    phrases = [e["phrase"] for e in story["expressions"]]
    y = 600
    for i in range(0, len(phrases), 3):
        s = "   ·   ".join(phrases[i:i + 3])
        d.text((cx - fp.getlength(s) / 2, y), s, font=fp, fill=WHITE)
        y += 80
    return im

# ---------------------------------------------------------------- audio
class Voice:
    def __init__(self, models):
        from kokoro_onnx import Kokoro
        mp = os.path.join(models, "kokoro-v1.0.fp16.onnx")
        if not os.path.exists(mp):
            mp = os.path.join(models, "kokoro-v1.0.onnx")
        self.k = Kokoro(mp, os.path.join(models, "voices-v1.0.bin"))
        self.cache = {}

    def say(self, text, voice, speed=1.0):
        key = (text, voice, speed)
        if key not in self.cache:
            lang = "en-gb" if voice.startswith("b") else "en-us"  # bf_/bm_ voices are British
            a, sr = self.k.create(text, voice=voice, speed=speed, lang=lang)
            a = np.asarray(a, dtype=np.float32)
            if sr != SR:
                raise RuntimeError(f"unexpected sample rate {sr}")
            idx = np.where(np.abs(a) > 0.006)[0]
            if len(idx):
                a = a[max(0, idx[0] - int(0.02 * SR)): idx[-1] + int(0.08 * SR)]
            pk = float(np.max(np.abs(a))) if len(a) else 0
            if pk > 0:
                a = a * (0.85 / pk)
            self.cache[key] = a
        return self.cache[key]

def sil(sec):
    return np.zeros(int(sec * SR), dtype=np.float32)

# ---------------------------------------------------------------- build one story
def build_story(day, story, out, voice):
    work = tempfile.mkdtemp(prefix="ep_")
    S, E = story["sentences"], story.get("expressions", [])
    n = len(S)
    vname, speed = story.get("voice", "af_heart"), float(story.get("speed", 1.0))
    say = lambda t: voice.say(t, vname, speed)
    scenes, marks = [], {"practice": [], "ex": [None] * len(E)}

    def t_now():
        return sum(f for _, f, _ in scenes) / FPS

    def add(img, audio, min_sec=0.0):
        frames = max(math.ceil(len(audio) / SPF), math.ceil(min_sec * FPS), 1)
        audio = np.concatenate([audio, np.zeros(frames * SPF - len(audio), dtype=np.float32)])
        p = os.path.join(work, f"s{len(scenes):04d}.png")
        img.save(p, compress_level=1)
        scenes.append((p, frames, audio))

    sent_audio = [say(s.get("say") or s["en"]) for s in S]
    # which sentence introduces each expression
    first_in = {}
    for k, ex in enumerate(E):
        rx = phrase_re(ex_match(ex))
        for i, s in enumerate(S):
            if rx.search(s["en"].lower()):
                first_in.setdefault(i, []).append(k)
                break
        else:
            print(f"warning: expression '{ex['phrase']}' not found in any sentence", file=sys.stderr)

    add(frame_intro(day, story), sil(4.0))
    marks["step1"] = t_now(); add(frame_step_card(day, 0), sil(2.6))
    for i, a in enumerate(sent_audio):
        add(frame_listen(day, story, "STEP 1 · 전체 듣기", i), np.concatenate([sil(0.5 if i == 0 else 0), a, sil(0.45)]))

    marks["step2"] = t_now(); add(frame_step_card(day, 1), sil(2.6))
    for i, a in enumerate(sent_audio):
        marks["practice"].append(t_now())
        c = f"{i + 1} / {n}"
        add(frame_listen(day, story, "STEP 2 · 자막 없이", i, c), np.concatenate([sil(0.6), a, sil(1.0)]))
        add(frame_sub(day, story, "STEP 2 · 자막과 함께 ①", i, c), np.concatenate([sil(0.4), a, sil(1.5)]))
        add(frame_sub(day, story, "STEP 2 · 자막과 함께 ②", i, c), np.concatenate([sil(0.3), a, sil(1.8)]))
        for k in first_in.get(i, []):
            ex = E[k]
            marks["ex"][k] = t_now()
            add(frame_mini(day, story, ex, 0), np.concatenate([sil(0.5), say(ex["phrase"]), sil(1.1)]), min_sec=3.0)
            for j, e in enumerate(ex.get("examples") or []):
                add(frame_mini(day, story, ex, j + 1), np.concatenate([sil(0.4), say(e.get("say") or e["en"]), sil(1.7)]), min_sec=3.5)

    marks["step3"] = t_now(); add(frame_step_card(day, 2), sil(2.6))
    for k, ex in enumerate(E):
        if marks["ex"][k] is None:
            marks["ex"][k] = t_now()
        rx = phrase_re(ex_match(ex))
        si = next((i for i, s in enumerate(S) if rx.search(s["en"].lower())), None)
        parts = [sil(0.6), say(ex["phrase"]), sil(0.9)]
        if si is not None:
            parts += [sent_audio[si], sil(1.5)]
        add(frame_recap(day, story, k), np.concatenate(parts), min_sec=6.0)

    marks["step4"] = t_now(); add(frame_step_card(day, 3), sil(2.6))
    for i, a in enumerate(sent_audio):
        add(frame_listen(day, story, "STEP 4 · 다시 듣기", i), np.concatenate([sil(0.5 if i == 0 else 0), a, sil(0.45)]))
    marks["step5"] = t_now(); add(frame_step_card(day, 4), sil(2.6))
    for i, a in enumerate(sent_audio):
        add(frame_sub(day, story, "STEP 5 · 자막과 함께", i, None, with_ko=False), np.concatenate([sil(0.5 if i == 0 else 0), a, sil(0.7)]))
    add(frame_outro(day, story), sil(5.0))

    import soundfile as sf
    wav = os.path.join(work, "audio.wav")
    sf.write(wav, np.concatenate([a for _, _, a in scenes]), SR, subtype="PCM_16")
    lst = os.path.join(work, "list.txt")
    with open(lst, "w") as fh:
        for p, f, _ in scenes:
            fh.write(f"file '{p}'\nduration {f / FPS:.6f}\n")
        fh.write(f"file '{scenes[-1][0]}'\n")
    os.makedirs(os.path.join(out, "videos"), exist_ok=True)
    rel = f"videos/{day['date']}-{story['id']}.mp4"
    final = os.path.join(out, rel)
    tmp = final[:-4] + ".part.mp4"
    total = sum(f for _, f, _ in scenes) / FPS
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-i", wav,
                    "-vf", "fps=30,scale=1280:720:flags=lanczos,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
                    "-tune", "stillimage", "-crf", "27", "-g", "300", "-c:a", "aac", "-b:a", "48k", "-ac", "1", "-ar", "44100",
                    "-t", f"{total:.3f}", "-movflags", "+faststart", tmp], check=True)
    os.replace(tmp, final)
    # audio-only copy of the same lesson (same timeline) for screen-off listening on phones
    arel = rel[:-4] + ".m4a"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", final, "-vn", "-c:a", "copy", "-movflags", "+faststart",
                    os.path.join(out, arel)], check=True)
    shutil.rmtree(work, ignore_errors=True)
    r = lambda x: round(x, 2)
    st = dict(story)
    st.update(video=rel, video_mb=round(os.path.getsize(final) / 1e6, 2), duration=r(total), chapters=[r(marks[f"step{i}"]) for i in range(1, 6)],
              practice=[r(x) for x in marks["practice"]], exmarks=[r(x) for x in marks["ex"]],
              audio=arel, audio_mb=round(os.path.getsize(os.path.join(out, arel)) / 1e6, 2))
    return st

# ---------------------------------------------------------------- archive
def load_json(path, default):
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    return default

def update_archive(out, old_dir, day_entry):
    month = day_entry["date"][:7]
    os.makedirs(os.path.join(out, "archive"), exist_ok=True)
    idx = load_json(old_dir and os.path.join(old_dir, "index.json"), {"months": []})
    mf = load_json(old_dir and os.path.join(old_dir, f"{month}.json"), {"month": month, "days": []})
    mf["days"] = [d for d in mf["days"] if d["date"] != day_entry["date"]] + [day_entry]
    mf["days"].sort(key=lambda d: d["date"], reverse=True)
    months = {m["month"]: m for m in idx.get("months", [])}
    months[month] = {"month": month, "days": len(mf["days"]), "latest": mf["days"][0]["date"]}
    idx = {"months": sorted(months.values(), key=lambda m: m["month"], reverse=True),
           "latest": max(m["latest"] for m in months.values())}
    for name, obj in (("index.json", idx), (f"{month}.json", mf)):
        with open(os.path.join(out, "archive", name), "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False, indent=1)
    return [f"archive/index.json", f"archive/{month}.json"]

# ---------------------------------------------------------------- main
def check_day(day):
    assert re.match(r"\d{4}-\d{2}-\d{2}$", day["date"]), "date must be YYYY-MM-DD"
    ids = set()
    for st in day["stories"]:
        assert st.get("id") and st["id"] not in ids, "each story needs a unique id (a, b)"
        ids.add(st["id"])
        for k in ("headline_en", "headline_ko", "sentences", "expressions"):
            assert st.get(k), f"story {st['id']} missing {k}"
        for s in st["sentences"]:
            assert s.get("en") and s.get("ko"), "every sentence needs en and ko"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("day", nargs="?")
    ap.add_argument("--is-workday", nargs="?", const="today")
    ap.add_argument("--out")
    ap.add_argument("--models")
    ap.add_argument("--icons")
    ap.add_argument("--archive-dir")
    ap.add_argument("--template", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "index_template.html"))
    ap.add_argument("--preview", action="store_true", help="render sample frames to OUT/preview and stop")
    a = ap.parse_args()
    if a.is_workday:
        if a.is_workday == "today":
            d = (dt.datetime.utcnow() + dt.timedelta(hours=9)).date()
        else:
            d = dt.date.fromisoformat(a.is_workday)
        print("yes" if is_workday(d) else "no")
        return
    global ICONS
    ICONS = Icons(a.icons)
    with open(a.day, encoding="utf-8") as fh:
        day = json.load(fh)
    check_day(day)
    os.makedirs(a.out, exist_ok=True)
    if a.preview:
        pv = os.path.join(a.out, "preview"); os.makedirs(pv, exist_ok=True)
        for st in day["stories"]:
            S = st["sentences"]; longest = max(range(len(S)), key=lambda i: len(S[i]["en"]))
            ex0 = st["expressions"][0]
            frames = {"intro": frame_intro(day, st),
                      "listen": frame_listen(day, st, "STEP 1 · 전체 듣기", longest),
                      "listen2": frame_listen(day, st, "STEP 2 · 자막 없이", 3, f"4 / {len(S)}"),
                      "sub": frame_sub(day, st, "STEP 2 · 자막과 함께 ①", longest, f"{longest + 1} / {len(S)}"),
                      "mini": frame_mini(day, st, ex0, len(ex0.get("examples") or [])),
                      "recap": frame_recap(day, st, 0), "card": frame_step_card(day, 1)}
            for k, im in frames.items():
                im.save(os.path.join(pv, f"{st['id']}_{k}.png"))
        print(json.dumps({"preview": pv}))
        return
    voice = Voice(a.models)
    built = [build_story(day, st, a.out, voice) for st in day["stories"]]
    entry = {"date": day["date"], "weekday_ko": day.get("weekday_ko", ""), "stories": built}
    files = [b["video"] for b in built] + update_archive(a.out, a.archive_dir, entry)
    shutil.copy(a.template, os.path.join(a.out, "index.html"))
    files.append("index.html")
    print(json.dumps({"files": files, "durations": {b["id"]: b["duration"] for b in built}}, ensure_ascii=False))

if __name__ == "__main__":
    main()
