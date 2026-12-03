"""Reads numbers like '12,345,678' or '41.6M' from a screen region using learned glyphs.

No Tesseract needed: you teach it the game's font once (python main.py teach-digits),
and it matches each character against those samples.
"""
import os
import re
import cv2
import numpy as np

GLYPH_SIZE = (16, 24)        # w, h every glyph is normalised to
SAFE_NAMES = {".": "dot", ",": "comma"}


def binarize(img_bgr, invert=False, scale=2):
    """Light text on dark background -> white glyphs on black."""
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    if invert:
        gray = 255 - gray
    _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return bw


def segment(bw):
    """Split a binary image into glyph boxes, left to right. Returns [(x, y, w, h)]."""
    n, _, stats, _ = cv2.connectedComponentsWithStats(bw, connectivity=8)
    boxes = [tuple(stats[i][:4]) for i in range(1, n) if stats[i][4] >= 6]
    boxes.sort(key=lambda b: b[0])
    merged = []
    for b in boxes:   # merge pieces of the same character that overlap horizontally
        if merged:
            px, py, pw, ph = merged[-1]
            overlap = min(px + pw, b[0] + b[2]) - max(px, b[0])
            if overlap > 0.5 * min(pw, b[2]):
                x0, y0 = min(px, b[0]), min(py, b[1])
                x1, y1 = max(px + pw, b[0] + b[2]), max(py + ph, b[1] + b[3])
                merged[-1] = (x0, y0, x1 - x0, y1 - y0)
                continue
        merged.append(b)
    if not merged:
        return []
    # drop specks far outside the text band (background noise)
    tall = max(b[3] for b in merged)
    bottom = max(b[1] + b[3] for b in merged if b[3] > 0.6 * tall)
    top = min(b[1] for b in merged if b[3] > 0.6 * tall)
    return [b for b in merged if b[1] + b[3] >= top and b[1] <= bottom + 2]


def normalise(bw, box):
    x, y, w, h = box
    return cv2.resize(bw[y:y + h, x:x + w], GLYPH_SIZE, interpolation=cv2.INTER_AREA)


class GlyphReader:
    def __init__(self, glyph_dir, invert=False, min_similarity=0.80):
        self.dir = glyph_dir
        self.invert = invert
        self.min_similarity = min_similarity
        self.samples = []   # (char, aspect, image)
        self.reload()

    def reload(self):
        self.samples = []
        os.makedirs(self.dir, exist_ok=True)
        rev = {v: k for k, v in SAFE_NAMES.items()}
        for f in os.listdir(self.dir):
            if not f.endswith(".png"):
                continue
            stem = f[:-4].split("_")[0]
            char = rev.get(stem, stem)
            img = cv2.imread(os.path.join(self.dir, f), cv2.IMREAD_GRAYSCALE)
            if img is not None:
                h, w = img.shape
                self.samples.append((char, w / h, cv2.resize(img, GLYPH_SIZE)))

    def save(self, char, glyph_img):
        name = SAFE_NAMES.get(char, char)
        i = 0
        while os.path.exists(os.path.join(self.dir, f"{name}_{i}.png")):
            i += 1
        cv2.imwrite(os.path.join(self.dir, f"{name}_{i}.png"), glyph_img)

    def classify(self, bw, box):
        """(char, similarity) of the best stored glyph, or (None, 0)."""
        g = normalise(bw, box)
        aspect = box[2] / box[3]
        best, best_s = None, 0.0
        for char, a, img in self.samples:
            s = 1.0 - np.mean(cv2.absdiff(g, img)) / 255.0
            s -= min(abs(aspect - a), 1.0) * 0.15   # '1' vs '7' etc. differ in shape ratio
            if s > best_s:
                best, best_s = char, s
        return best, best_s

    def read_text(self, img_bgr):
        """Return (text, details). Small glyphs are separators, written as '.'."""
        bw = binarize(img_bgr, self.invert)
        boxes = segment(bw)
        if not boxes:
            return "", []
        tall = max(b[3] for b in boxes)
        out, details = [], []
        for b in boxes:
            if b[3] < 0.45 * tall:          # '.' or ',' - decided later by parse_amount
                out.append(".")
                details.append((".", 1.0))
                continue
            ch, s = self.classify(bw, b)
            if ch is None or s < self.min_similarity:
                details.append(("?", s))
                out.append("?")
            else:
                details.append((ch, s))
                out.append(ch)
        return "".join(out), details


SUFFIX = {"K": 1e3, "M": 1e6, "B": 1e9}


def parse_amount(text: str) -> float:
    """'41.6M' -> 41_600_000, '12.345.678' (from commas) -> 12_345_678, '40M' -> 40e6."""
    t = str(text).strip().upper().replace(" ", "")
    if not t or "?" in t:
        raise ValueError(f"Unreadable amount: {text!r}")
    mult = 1.0
    if t[-1] in SUFFIX:
        mult = SUFFIX[t[-1]]
        t = t[:-1].replace(",", ".")
        if t.count(".") > 1:
            raise ValueError(f"Bad amount: {text!r}")
    else:
        # no suffix: any separators are thousands separators
        t = re.sub(r"[.,]", "", t)
    if not re.fullmatch(r"\d+(\.\d+)?", t):
        raise ValueError(f"Bad amount: {text!r}")
    return float(t) * mult


def fmt_amount(v: float) -> str:
    return f"{v / 1e6:.2f}M"
