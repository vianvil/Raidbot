"""Screenshots of the game and finding captured buttons in them."""
import os
import threading
import time

import cv2
import numpy as np

STOP = threading.Event()        # set by the app's Stop button / F10 to end a run


class Stopped(Exception):
    pass


def check_stop():
    if STOP.is_set():
        raise Stopped("Stopped by you.")


class Vision:
    def __init__(self, templates_dir, win, threshold=0.85):
        self.dir = templates_dir
        self.win = win
        self.threshold = threshold
        self._cache = {}

    # ---- templates ------------------------------------------------------
    def path(self, name):
        return os.path.join(self.dir, name + ".png")

    def has(self, name):
        return os.path.exists(self.path(name))

    def template(self, name):
        if name not in self._cache:
            self._cache[name] = cv2.imread(self.path(name)) if self.has(name) else None
        return self._cache[name]

    def forget(self, name):
        self._cache.pop(name, None)

    # ---- screen ---------------------------------------------------------
    def grab(self):
        check_stop()
        import mss
        x, y, w, h = self.win.client_rect()
        with mss.mss() as s:
            img = np.array(s.grab({"left": x, "top": y, "width": w, "height": h}))
        return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)

    _last = (None, None)

    @staticmethod
    def _frame_edges(frame):
        """Outlines of a screenshot, kept for the next lookup in the same screenshot."""
        old, edges = Vision._last
        if old is not frame:
            edges = Vision._edges(frame)
            Vision._last = (frame, edges)
        return edges

    @staticmethod
    def _edges(img):
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        g = cv2.GaussianBlur(g, (3, 3), 0)
        m = cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))
        return cv2.GaussianBlur(m, (5, 5), 0)          # a little blur so 1-2 px shifts still match

    @staticmethod
    def score_map(img, frame):
        """How well img matches at every spot of frame (0-1), colour and outlines together."""
        if float(img.std()) < 6:
            # Nearly one flat colour: shape-based matching means nothing here, so compare colours directly.
            res = cv2.matchTemplate(frame, img, cv2.TM_SQDIFF)
            return np.clip(1.0 - np.sqrt(res / img.size) / 40.0, 0, 1)
        res = cv2.matchTemplate(frame, img, cv2.TM_CCOEFF_NORMED)
        # Also compare outlines (edges, lettering). Buttons that share a shape and colour, like
        # HARD and NIGHTMARE, only differ there; plain colour matching would mix them up.
        # Outlines from the inside of the box only: the box's border is usually just the button's
        # edge, which look-alike buttons share. The inside (lettering, icons) tells them apart.
        h, w = img.shape[:2]
        my, mx = (h // 8, w // 8) if min(h, w) >= 48 else (0, 0)
        inner = Vision._edges(img)[my:h - my, mx:w - mx]
        ge = cv2.matchTemplate(Vision._frame_edges(frame), inner, cv2.TM_CCOEFF_NORMED)
        ge = ge[my:my + res.shape[0], mx:mx + res.shape[1]]
        return np.nan_to_num((res + ge) / 2, nan=0.0, posinf=0.0, neginf=0.0)

    @staticmethod
    def match_image(img, frame):
        """((left, top), score) of the best place `img` appears in `frame`."""
        if img is None or img.shape[0] > frame.shape[0] or img.shape[1] > frame.shape[1]:
            return (0, 0), 0.0
        _, score, _, loc = cv2.minMaxLoc(Vision.score_map(img, frame))
        # Same shapes but clearly different colours (e.g. a red tile vs a blue one) isn't a match.
        h, w = img.shape[:2]
        x, y = loc
        diff = float(np.abs(frame[y:y + h, x:x + w].astype(np.int16) - img.astype(np.int16)).mean())
        if diff > 45:
            score *= 0.5
        return loc, float(score)

    def match(self, name, frame=None):
        """(centre_x, centre_y, score) of the best match; x is None if not captured."""
        t = self.template(name)
        if t is None:
            return None, None, 0.0
        if frame is None:
            frame = self.grab()
        (x, y), score = self.match_image(t, frame)
        h, w = t.shape[:2]
        return x + w // 2, y + h // 2, score

    def find(self, name, frame=None, threshold=None):
        x, y, score = self.match(name, frame)
        return (x, y) if x is not None and score >= (threshold or self.threshold) else None

    def find_any(self, names, frame=None):
        """First of `names` visible in one screenshot: (name, (x, y)) or (None, None)."""
        names = [n for n in names if self.has(n)]
        if not names:
            return None, None
        if frame is None:
            frame = self.grab()
        for n in names:
            pos = self.find(n, frame)
            if pos:
                return n, pos
        return None, None

    def wait(self, names, timeout, interval=1.0):
        """Look for any of `names` until `timeout` seconds pass (always checks once)."""
        end = time.time() + timeout
        while True:
            name, pos = self.find_any(names)
            if pos or time.time() >= end:
                return name, pos
            time.sleep(interval)

    # ---- input (positions are inside the game window) ----------------------
    def to_screen(self, pos):
        x, y, _, _ = self.win.client_rect()
        return int(x + pos[0]), int(y + pos[1])

    def click_at(self, pos):
        check_stop()
        import pyautogui
        pyautogui.click(*self.to_screen(pos))

    def drag(self, start, end, duration):
        check_stop()
        import pyautogui
        pyautogui.moveTo(*self.to_screen(start))
        pyautogui.mouseDown()
        pyautogui.moveTo(*self.to_screen(end), duration=duration)   # games need the in-between moves
        pyautogui.mouseUp()

    def scroll(self, pos, notches):
        check_stop()
        import ctypes
        import pyautogui
        pyautogui.moveTo(*self.to_screen(pos))
        # pyautogui's scroll uses raw wheel units on Windows; one notch is 120.
        ctypes.windll.user32.mouse_event(0x0800, 0, 0, int(round(notches * 120)), 0)
