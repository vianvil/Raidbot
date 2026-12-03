"""Reusable "look for this anywhere" buttons, for sweeping up rewards.

Four groups, each holding as many samples as you like:
  badge    notification dots / '!' marking something new (opened from the home screen)
  collect  Collect, Claim, Collect all, Get, Free, OK, Tap to continue...
  close    X buttons that close a window
  avoid    things meaning "this costs something" (gem icon, price, Buy). A collect
           button next to one of these is never pressed.

Every sample is searched for over the whole screen, so where it appears doesn't matter.
"""
import os
from collections import namedtuple

import cv2
import numpy as np

GROUPS = {
    "badge": ("Notification badges",
              "The red dot / '!' that marks something new on an icon or tab. Box just the dot."),
    "collect": ("Collect buttons",
                "Any button that picks up a reward: Collect, Claim, Collect all, Get, Free, OK,\n"
                "Tap to continue... Box the WORD on the button, not the whole button."),
    "close": ("Close buttons", "The X (or similar) that closes a window or popup."),
    "avoid": ("Never press near",
              "Anything that means 'this costs something': the gem icon, a price, a Buy label.\n"
              "The bot won't press a Collect-type button that has one of these next to it."),
}
COLOR_GROUPS = {"badge"}        # matched in colour (a red dot is all about the red)
REQUIRED = ("badge", "collect", "close")

Hit = namedtuple("Hit", "group name x y w h score")


def centre(h):
    return h.x + h.w // 2, h.y + h.h // 2


def near(h, others, dist=25):
    cx, cy = centre(h)
    for o in others:
        ox, oy = centre(o) if isinstance(o, Hit) else o
        if abs(cx - ox) <= dist and abs(cy - oy) <= dist:
            return True
    return False


def _nms(hits, limit=60):
    """Keep the best hit where several overlap."""
    kept = []
    for h in sorted(hits, key=lambda h: -h.score):
        cx, cy = centre(h)
        if any(k.x - 2 <= cx <= k.x + k.w + 2 and k.y - 2 <= cy <= k.y + k.h + 2 for k in kept):
            continue
        kept.append(h)
        if len(kept) >= limit:
            break
    return kept


def _saturation(img):
    return float(cv2.cvtColor(img, cv2.COLOR_BGR2HSV)[:, :, 1].mean())


def looks_disabled(sample, region):
    """A colourful sample matched against a grey region = a greyed-out button."""
    if region.size == 0:
        return False
    s = _saturation(sample)
    return s > 50 and _saturation(region) < 0.45 * s


class TargetLibrary:
    def __init__(self, root, threshold=0.82, scales=(0.9, 1.0, 1.1)):
        self.root = root
        self.threshold = threshold
        self.scales = tuple(scales)
        self._cache = {}

    def folder(self, group):
        return os.path.join(self.root, group)

    def samples(self, group):
        """[(name, image)] for a group."""
        if group not in self._cache:
            out, d = [], self.folder(group)
            if os.path.isdir(d):
                for f in sorted(os.listdir(d)):
                    if f.endswith(".png"):
                        img = cv2.imread(os.path.join(d, f))
                        if img is not None:
                            out.append((f[:-4], img))
            self._cache[group] = out
        return self._cache[group]

    def sample(self, group, name):
        return dict(self.samples(group)).get(name)

    def count(self, group):
        return len(self.samples(group))

    def add(self, group, img):
        d = self.folder(group)
        os.makedirs(d, exist_ok=True)
        i = 1
        while os.path.exists(os.path.join(d, f"{group}_{i}.png")):
            i += 1
        path = os.path.join(d, f"{group}_{i}.png")
        cv2.imwrite(path, img)
        self._cache.pop(group, None)
        return path

    def missing(self):
        return [g for g in REQUIRED if not self.count(g)]

    # ---- searching ---------------------------------------------------------
    def find(self, group, frame, _gray=None):
        """Every place any sample of `group` appears, best first."""
        color = group in COLOR_GROUPS
        hay = frame if color else (_gray if _gray is not None else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
        H, W = hay.shape[:2]
        hits = []
        for name, img in self.samples(group):
            base = img if color else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            for s in self.scales:
                t = base if s == 1 else cv2.resize(base, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
                th, tw = t.shape[:2]
                if th < 4 or tw < 4 or th > H or tw > W:
                    continue
                res = cv2.matchTemplate(hay, t, cv2.TM_CCOEFF_NORMED)
                res[~np.isfinite(res)] = 0
                ys, xs = np.where(res >= self.threshold)
                if len(ys) > 300:
                    top = np.argsort(res[ys, xs])[-300:]
                    ys, xs = ys[top], xs[top]
                hits += [Hit(group, name, int(x), int(y), tw, th, float(res[y, x])) for y, x in zip(ys, xs)]
        return _nms(hits)

    def collectable(self, frame):
        """(press, skipped): collect buttons that are safe to press, and the rest with a reason."""
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        avoid = self.find("avoid", frame, gray) if self.count("avoid") else []
        press, skipped = [], []
        for h in self.find("collect", frame, gray):
            region = frame[h.y:h.y + h.h, h.x:h.x + h.w]
            if looks_disabled(self.sample("collect", h.name), region):
                skipped.append((h, "greyed out"))
                continue
            # look for an 'avoid' sign beside or under the button
            x0, x1 = h.x - h.w, h.x + 2 * h.w
            y0, y1 = h.y - h.h, h.y + 2 * h.h
            if any(x0 <= centre(a)[0] <= x1 and y0 <= centre(a)[1] <= y1 for a in avoid):
                skipped.append((h, "costs something"))
                continue
            press.append(h)
        return press, skipped

    def scan(self, frame):
        """Everything it can see, for the 'show me' view."""
        press, skipped = self.collectable(frame)
        return {"press": press, "skipped": skipped,
                "badge": self.find("badge", frame), "close": self.find("close", frame),
                "avoid": self.find("avoid", frame)}


COLOURS = {"press": (60, 220, 60), "badge": (60, 60, 255), "close": (255, 160, 40),
           "avoid": (200, 0, 200), "skipped": (150, 150, 150)}


def draw_scan(frame, found):
    """A copy of the frame with every found target boxed and labelled."""
    out = frame.copy()

    def box(h, colour, label):
        cv2.rectangle(out, (h.x, h.y), (h.x + h.w, h.y + h.h), colour, 2)
        org = (h.x, max(14, h.y - 5))
        cv2.putText(out, label, org, cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 3, cv2.LINE_AA)   # outline
        cv2.putText(out, label, org, cv2.FONT_HERSHEY_SIMPLEX, 0.5, colour, 1, cv2.LINE_AA)

    for g in ("avoid", "close", "badge"):
        for h in found[g]:
            box(h, COLOURS[g], g)
    for h in found["press"]:
        box(h, COLOURS["press"], "collect")
    for h, why in found["skipped"]:
        box(h, COLOURS["skipped"], f"skip: {why}")
    return out
