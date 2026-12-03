"""Capture helpers: screen grabs, box selection, templates, regions and digit teaching."""
import json
import os
import time

import cv2

from .ocr import binarize, segment, parse_amount, fmt_amount

DIGITS = "0123456789"
TEACH_KEYS = set("0123456789MKB")


def grab_live(win, vis, delay=0):
    win.prepare()
    time.sleep(delay or 0.3)
    return vis.grab()


def select_box(frame, title):
    """Let the user drag a box. Returns (x, y, w, h) in frame pixels, or None."""
    h, w = frame.shape[:2]
    scale = min(1.0, 1600 / w, 900 / h)
    view = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else frame
    cv2.namedWindow(title, cv2.WINDOW_AUTOSIZE)
    try:
        cv2.setWindowProperty(title, cv2.WND_PROP_TOPMOST, 1)
    except cv2.error:
        pass
    x, y, bw, bh = cv2.selectROI(title, view, showCrosshair=True, fromCenter=False)
    cv2.destroyWindow(title)
    cv2.waitKey(1)
    if not bw or not bh:
        return None
    return tuple(int(round(v / scale)) for v in (x, y, bw, bh))


def save_template(templates_dir, name, frame, box):
    os.makedirs(templates_dir, exist_ok=True)
    x, y, w, h = box
    path = os.path.join(templates_dir, name + ".png")
    cv2.imwrite(path, frame[y:y + h, x:x + w])
    return path


def load_regions(path):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_region(path, name, box):
    regions = load_regions(path)
    regions[name] = [int(v) for v in box]
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(regions, f, indent=2)


# ---- digit teaching ------------------------------------------------------
def _ask_char(bw, boxes, i, guess):
    """Show the number zoomed with box i outlined; return the key pressed, None (skip) or 'quit'."""
    f = max(1.0, 160 / bw.shape[0])
    view = cv2.cvtColor(bw, cv2.COLOR_GRAY2BGR)
    view = cv2.resize(view, None, fx=f, fy=f, interpolation=cv2.INTER_NEAREST)
    x, y, w, h = boxes[i]
    cv2.rectangle(view, (int(x * f) - 3, int(y * f) - 3), (int((x + w) * f) + 3, int((y + h) * f) + 3),
                  (0, 0, 255), 2)
    title = "Which character is in the red box? 0-9 / M / K / B, Space = skip, Esc = stop"
    cv2.imshow(title, view)
    print(f"    character {i + 1}: best guess {guess}")
    while True:
        k = cv2.waitKey(0) & 0xFF
        if k == 27:
            return "quit"
        if k == 32:
            return None
        ch = chr(k).upper()
        if ch in TEACH_KEYS:
            return ch


def teach(reader, crop, ask_all=False, log=print):
    """Ask about each unknown (or every, with ask_all) character and store it. Returns count learned."""
    bw = binarize(crop, reader.invert)
    boxes = segment(bw)
    if not boxes:
        log("No characters found in the damage box. Re-mark it, or flip ocr.invert in config.yaml.")
        return 0
    tall = max(b[3] for b in boxes)
    learned = 0
    for i, b in enumerate(boxes):
        if b[3] < 0.45 * tall:            # separators are handled automatically
            continue
        ch, s = reader.classify(bw, b) if reader.samples else (None, 0.0)
        if not ask_all and ch is not None and s >= reader.min_similarity:
            continue
        key = _ask_char(bw, boxes, i, f"{ch} ({s:.2f})" if ch else "none")
        if key == "quit":
            break
        if key is None:
            continue
        x, y, w, h = b
        reader.save(key, bw[y:y + h, x:x + w])
        reader.reload()
        learned += 1
    cv2.destroyAllWindows()
    cv2.waitKey(1)
    return learned


def missing_digits(reader):
    known = {c for c, _, _ in reader.samples}
    return [d for d in DIGITS if d not in known]


def read_preview(reader, crop):
    text, _ = reader.read_text(crop)
    try:
        return text, parse_amount(text)
    except ValueError:
        return text, None


def describe_value(value):
    return "unreadable" if value is None else f"{fmt_amount(value)} ({value:,.0f})"
