import tempfile
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import sys, os, tempfile, logging, random
sys.path.insert(0, ROOT)
logging.basicConfig(level=logging.INFO, format="%(message)s")
import cv2, numpy as np
import raidbot.runner as R
from raidbot import configgen
from raidbot.targets import draw_scan
R.time.sleep = lambda s: None
W, H = 960, 540
F = cv2.FONT_HERSHEY_SIMPLEX

def button(img, x, y, text, kind):
    col = {"collect": (60, 170, 60), "grey": (110, 110, 110), "get": (40, 140, 220)}[kind]
    tcol = (200, 200, 200) if kind == "grey" else (255, 255, 255)
    (tw, th), _ = cv2.getTextSize(text, F, 0.7, 2)
    cv2.rectangle(img, (x, y), (x + tw + 24, y + th + 20), col, -1)
    cv2.putText(img, text, (x + 12, y + th + 10), F, 0.7, tcol, 2, cv2.LINE_AA)
    return (x, y, x + tw + 24, y + th + 20)

def gem(img, x, y):
    pts = np.array([[x, y + 8], [x + 8, y], [x + 16, y + 8], [x + 8, y + 18]])
    cv2.fillPoly(img, [pts], (200, 60, 230)); cv2.putText(img, "50", (x + 20, y + 15), F, 0.5, (255, 255, 255), 1)

def badge(img, x, y):
    cv2.circle(img, (x, y), 9, (30, 30, 230), -1); cv2.putText(img, "!", (x - 3, y + 6), F, 0.5, (255, 255, 255), 2)

class Game:
    def __init__(self, seed, windows):
        rnd = random.Random(seed)
        self.rnd, self.open, self.violations, self.log = rnd, None, [], []
        spots = rnd.sample([(x, y) for x in range(60, 860, 110) for y in (120, 260, 400)], len(windows))
        self.icons = [{"x": x, "y": y, "win": w} for (x, y), w in zip(spots, windows)]
        self.bg = np.random.RandomState(seed).randint(20, 60, (H, W, 3)).astype(np.uint8)
    def has_rewards(self, w):
        return any(b["kind"] in ("collect", "get") and not b["taken"] and not b["gem"] for t in w["tabs"] for b in t["buttons"])
    def frame(self):
        img = self.bg.copy()
        cv2.putText(img, "HOME", (20, 30), F, 0.8, (255, 255, 255), 2)
        for ic in self.icons:
            cv2.rectangle(img, (ic["x"], ic["y"]), (ic["x"] + 60, ic["y"] + 60), (90, 70, 40), -1)
            if self.has_rewards(ic["win"]): badge(img, ic["x"] + 58, ic["y"] + 2)
        self.hit = []
        if self.open:
            w = self.open
            cv2.rectangle(img, (150, 60), (810, 500), (35, 30, 30), -1)
            cv2.line(img, (780, 72), (798, 90), (230, 230, 230), 3); cv2.line(img, (798, 72), (780, 90), (230, 230, 230), 3)
            self.hit.append(((772, 64, 806, 98), ("close",)))
            for i, t in enumerate(w["tabs"]):
                x0 = 170 + i * 110
                cv2.rectangle(img, (x0, 100), (x0 + 100, 130), (80, 80, 80) if i != w["cur"] else (130, 110, 60), -1)
                cv2.putText(img, f"TAB{i+1}", (x0 + 20, 122), F, 0.5, (255, 255, 255), 1)
                if i != w["cur"] and any(b["kind"] in ("collect", "get") and not b["taken"] and not b["gem"] for b in t["buttons"]):
                    badge(img, x0 + 96, 102)
                self.hit.append(((x0, 100, x0 + 100, 130), ("tab", i)))
            for b in w["tabs"][w["cur"]]["buttons"]:
                if b["taken"]: continue
                text = "COLLECT" if b["kind"] in ("collect", "grey") else "GET"
                box = button(img, b["x"], b["y"], text, b["kind"])
                if b.get("gem"): gem(img, box[2] + 8, b["y"] + 8)
                self.hit.append((box, ("btn", b)))
        return img
    def click(self, pos):
        x, y = pos
        if self.open:
            self.frame()
            for (x0, y0, x1, y1), what in self.hit:
                if x0 <= x <= x1 and y0 <= y <= y1:
                    if what[0] == "close": self.open = None
                    elif what[0] == "tab": self.open["cur"] = what[1]
                    else:
                        b = what[1]
                        if b.get("gem"): self.violations.append("pressed a paid GET!")
                        if b["kind"] in ("collect", "get") and not b.get("gem"): b["taken"] = True
                    return
            return
        for ic in self.icons:
            if ic["x"] <= x <= ic["x"] + 60 and ic["y"] <= y <= ic["y"] + 60:
                self.open = ic["win"]; self.open["cur"] = 0; self.log.append((self.icons.index(ic), self.has_rewards(ic["win"]))); return

def B(kind, x, y, gem=False): return {"kind": kind, "x": x, "y": y, "taken": False, "gem": gem}
def win(*tabs): return {"tabs": [{"buttons": list(t)} for t in tabs], "cur": 0}

class Win:
    def client_rect(self): return (0, 0, W, H)
class V:
    def __init__(s, g): s.g = g
    def grab(s): return s.g.frame()
    def has(s, n): return n == "home_marker"
    def find(s, n, frame=None): return (1, 1) if n == "home_marker" and s.g.open is None else None
    def find_any(s, names, frame=None): return None, None
    def click_at(s, pos): s.g.click(pos)

d = tempfile.mkdtemp(); P = R.Paths(d)
cfg, _ = configgen.load(os.path.join(d, "c.yaml"))

# ---------- teach from layout A ----------
A = Game(1, [win([B("collect", 200, 200), B("get", 200, 300), B("grey", 400, 200), B("get", 400, 300, gem=True)])])
lib = R.make_targets(cfg, P)
f = A.frame(); ic = A.icons[0]
lib.add("badge", f[ic["y"] - 10:ic["y"] + 14, ic["x"] + 46:ic["x"] + 70])
A.click((ic["x"] + 20, ic["y"] + 20)); f = A.frame()
lib.add("collect", f[208:228, 210:300])     # the word COLLECT
lib.add("collect", f[308:328, 210:250])     # the word GET
lib.add("close", f[66:96, 774:804])
lib.add("avoid", f[305:330, 475:495])       # gem icon
found = lib.scan(f)
print("layout A scan:", len(found["press"]), "press,", [w for _, w in found["skipped"]], "skipped")
cv2.imwrite(os.path.join(tempfile.gettempdir(), "raidbot_scan.png"), draw_scan(f, found))
assert len(found["press"]) == 2 and sorted(w for _, w in found["skipped"]) == ["costs something", "greyed out"]

# ---------- sweep a different "event" layout ----------
G = Game(7, [
    win([B("collect", 520, 380), B("collect", 230, 160)]),                        # two collects, odd spots
    win([B("get", 600, 250, gem=True), B("grey", 250, 400)], [B("collect", 300, 300)]),  # reward hidden on tab 2
    win([B("get", 330, 220)]),                                                     # a free GET
    win([B("grey", 300, 300)]),                                                    # nothing to collect: no badge
])
bot = R.Bot(cfg, P, Win(), V(G)); bot.snap = lambda l: None
bot.daily_rewards({"name": "main"})
left = [b for ic in G.icons for t in ic["win"]["tabs"] for b in t["buttons"] if b["kind"] in ("collect", "get") and not b["gem"] and not b["taken"]]
print("opens (icon, had rewards):", G.log); print("windows opened:", len(G.log), "| left uncollected:", len(left), "| violations:", G.violations, "| back home:", G.open is None, "| clicks used:", 80 - bot.budget)
assert not left and not G.violations and G.open is None and len(G.log) == 3

# ---------- nothing to collect at all ----------
E = Game(3, [win([B("grey", 300, 300)])])
bot = R.Bot(cfg, P, Win(), V(E)); bot.daily_rewards({"name": "main"})
assert E.log == [] and E.open is None
print("empty day: opened nothing, pressed nothing")
print("ALL OK")
