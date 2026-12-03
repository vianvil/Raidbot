"""Records a route while you play: clicks, drags and scrolls in the game window.

A background thread keeps grabbing the game window, so each step gets a snapshot of
the spot as it looked just BEFORE you clicked. That snapshot is what the bot waits
for on replay.
"""
import collections
import queue
import threading
import time

import cv2
import numpy as np

from . import routes

CLICK_MOVE = 12       # px: more movement than this between press and release = a drag
SCROLL_MERGE = 1.5    # s: wheel turns closer together than this become one scroll step
SCROLL_NEAR = 40      # px: ...if they're at about the same spot


class _Grabber(threading.Thread):
    def __init__(self, rect):
        super().__init__(daemon=True)
        self.rect = rect
        self.frames = collections.deque(maxlen=40)
        self.running = True

    def run(self):
        import mss
        x, y, w, h = self.rect
        with mss.mss() as s:
            while self.running:
                t = time.time()
                self.frames.append((t, np.array(s.grab({"left": x, "top": y, "width": w, "height": h}))))
                time.sleep(0.02)

    def before(self, t):
        """The newest frame grabbed before time t, as BGR."""
        frames = list(self.frames)
        best = None
        for ts, img in frames:
            if ts > t:
                break
            best = img
        if best is None and frames:
            best = frames[0][1]
        return None if best is None else cv2.cvtColor(best, cv2.COLOR_BGRA2BGR)


def _crop(frame, x, y, w, h):
    H, W = frame.shape[:2]
    w, h = min(w, W), min(h, H)
    x0 = min(max(0, x - w // 2), max(0, W - w))
    y0 = min(max(0, y - h // 2), max(0, H - h))
    return frame[y0:y0 + h, x0:x0 + w].copy(), (x - x0, y - y0)


def detail(img):
    """How much there is to recognise in a crop: the share of pixels on an edge."""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    return float((cv2.Canny(g, 60, 160) > 0).mean())


MIN_DETAIL = 0.012


def runner_up(frame, crop, at):
    """Best match for crop anywhere in frame except where it came from (0-1)."""
    from .vision import Vision
    res = Vision.score_map(crop, frame).copy()
    h, w = crop.shape[:2]
    x0, y0 = at
    res[max(0, y0 - h // 2):y0 + h // 2 + 1, max(0, x0 - w // 2):x0 + w // 2 + 1] = 0
    return float(res.max()) if res.size else 0.0


UNIQUE_BELOW = 0.72       # another spot scoring this high could be mistaken for it on replay


def crop_around(frame, x, y, size):
    """A crop around (x, y), shifted to stay inside the frame. Starts at size=(w, h) and grows
    while the spot is too plain to recognise later (the middle of a big button) or looks like
    somewhere else on screen (the "RE" of NIGHTMARE vs the "RD" of HARD). Wider first, since
    button text runs sideways. Returns (crop, (x, y) of the point inside the crop)."""
    w, h = size
    best = None
    for kw, kh in ((1, 1), (1.6, 1), (2.2, 1), (3, 1), (3, 1.6), (3.5, 2.2), (4, 3)):
        crop, off = _crop(frame, x, y, int(w * kw), int(h * kh))
        best = (crop, off)
        if detail(crop) < MIN_DETAIL:
            continue
        try:
            if runner_up(frame, crop, (x - off[0], y - off[1])) < UNIQUE_BELOW:
                break
        except cv2.error:
            break
    return best


class Session:
    """Turns raw mouse/key events into route steps. Kept separate from the
    listeners so it can be tested without a real mouse."""

    def __init__(self, rect, grabber, snap_size=(90, 60), log=print):
        self.cx, self.cy, self.cw, self.ch = rect
        self.grab = grabber
        self.snap_size = tuple(snap_size)
        self.log = log
        self.steps, self.snaps = [], {}
        self.press = None
        self._n = 0

    def inside(self, x, y):
        return self.cx <= x < self.cx + self.cw and self.cy <= y < self.cy + self.ch

    def _add(self, step, frame=None):
        if frame is not None:
            img, off = crop_around(frame, step["x"], step["y"], self.snap_size)
            self._n += 1
            fname = f"s{self._n:03d}.png"
            self.snaps[fname] = img
            step["snap"], step["off"] = fname, list(off)
        self.steps.append(step)
        self.log(f"    {len(self.steps)}. {routes.describe(step)}")

    def handle(self, ev):
        """Process one event. Returns False when recording should stop."""
        kind, t = ev[0], ev[1]
        if kind == "stop":
            return False
        if kind == "undo":
            if self.steps:
                s = self.steps.pop()
                self.snaps.pop(s.get("snap"), None)
                self.log(f"    undone: {routes.describe(s)}")
            return True
        x, y = ev[2], ev[3]
        if kind == "press":
            self.press = (t, x, y, self.grab.before(t)) if self.inside(x, y) else None
        elif kind == "release" and self.press:
            t0, x0, y0, frame = self.press
            self.press = None
            lx, ly = x0 - self.cx, y0 - self.cy
            if abs(x - x0) + abs(y - y0) <= CLICK_MOVE:
                self._add({"type": "click", "x": lx, "y": ly}, frame)
            else:
                self._add({"type": "drag", "x": lx, "y": ly, "x2": x - self.cx, "y2": y - self.cy,
                           "dur": round(min(2.0, max(0.2, t - t0)), 2)}, frame)
        elif kind == "scroll" and self.inside(x, y):
            lx, ly, dy = x - self.cx, y - self.cy, ev[4]
            last = self.steps[-1] if self.steps else None
            if last and last["type"] == "scroll" and t - last.get("_t", 0) < SCROLL_MERGE and \
                    abs(last["x"] - lx) + abs(last["y"] - ly) < SCROLL_NEAR:
                last["dy"] += dy
                last["_t"] = t
                self.log(f"       ...now {routes.describe(last)}")
            else:
                self._add({"type": "scroll", "x": lx, "y": ly, "dy": dy, "_t": t}, self.grab.before(t))
        return True

    def result(self):
        steps = [{k: v for k, v in s.items() if k != "_t"} for s in self.steps]
        snaps = {s["snap"]: self.snaps[s["snap"]] for s in steps if s.get("snap")}
        return steps, snaps


def screen_rect():
    """(left, top, width, height) of the whole desktop, all monitors."""
    import mss
    with mss.mss() as s:
        m = s.monitors[0]
    return m["left"], m["top"], m["width"], m["height"]


def record_route(win, root, name, screen=False, snap_size=(90, 60), log=print):
    """Record until F8. Returns the number of steps saved (0 = nothing saved).

    screen=False records clicks inside the game window only (positions relative to it).
    screen=True records clicks anywhere on the desktop, e.g. in Plarium Play."""
    from pynput import mouse, keyboard

    if screen:
        rect = screen_rect()
    else:
        win.prepare()
        rect = win.client_rect()
    grab = _Grabber(rect)
    grab.start()
    time.sleep(0.5)
    q = queue.Queue()

    def on_click(x, y, button, pressed):
        if button == mouse.Button.left:
            q.put(("press" if pressed else "release", time.time(), x, y))

    def on_scroll(x, y, dx, dy):
        q.put(("scroll", time.time(), x, y, dy))

    keys = {keyboard.Key.f8: "stop", keyboard.Key.f9: "undo"}

    def on_press(key):
        if key in keys:
            q.put((keys[key], time.time()))

    sess = Session(rect, grab, snap_size, log)
    ml = mouse.Listener(on_click=on_click, on_scroll=on_scroll)
    kl = keyboard.Listener(on_press=on_press)
    ml.start()
    kl.start()
    log("  ● Recording.  F9 = undo last step,  F8 = stop")
    try:
        while sess.handle(q.get()):
            pass
    finally:
        ml.stop()
        kl.stop()
        grab.running = False
    steps, snaps = sess.result()
    if steps:
        routes.save(root, name, rect[2:], steps, snaps, space="screen" if screen else "game")
    return len(steps)
