import tempfile
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import sys, os, tempfile, logging
sys.path.insert(0, ROOT)
logging.basicConfig(level=logging.INFO, format="%(message)s")
import cv2, numpy as np
import raidbot.runner as R
from raidbot import routes, configgen
from raidbot.recorder import Session
R.time.sleep = lambda s: None

W, H, CX, CY = 640, 360, 100, 50          # game window at screen (100, 50)
def screen(name, shift=(0, 0)):
    img = np.random.RandomState(7).randint(0, 50, (H, W, 3)).astype(np.uint8)
    dx, dy = shift
    layout = {"home":    [("REWARDS", 260, 200)],
              "rewards": [("CLAIM", 420, 300), ("X", 540, 50)],
              "list":    [("ITEM 9", 300, 250), ("X", 540, 50)]}[name]
    for txt, x, y in layout:
        cv2.rectangle(img, (x - 10 + dx, y - 30 + dy), (x + 110 + dx, y + 10 + dy), (40, 90, 160), -1)
        cv2.putText(img, txt, (x + dx, y + dy), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
    return img

# ---------- record ----------
class G:  # fake grabber: returns whatever screen is "on" when asked
    cur = "home"
    def before(self, t): return screen(self.cur)
g = G(); logs = []
s = Session((CX, CY, W, H), g, (90, 60), log=logs.append)
ev = lambda *a: s.handle(a)
ev("press", 1, 5, 5); ev("release", 1.1, 5, 5)                    # outside game: ignored
ev("press", 2, CX+310, CY+190); ev("release", 2.1, CX+310, CY+190)   # REWARDS
g.cur = "rewards"
ev("press", 3, CX+470, CY+290); ev("release", 3.1, CX+470, CY+290)   # CLAIM
ev("press", 4, CX+50, CY+50); ev("release", 4.1, CX+50, CY+50)       # misclick...
ev("undo", 4.2)                                                       # ...undone
ev("scroll", 5, CX+300, CY+200, -1); ev("scroll", 5.3, CX+305, CY+202, -2)  # merged: -3
g.cur = "list"
ev("press", 6, CX+350, CY+240); ev("release", 6.6, CX+350, CY+140)  # drag up
ev("press", 7, CX+555, CY+40); ev("release", 7.1, CX+555, CY+40)     # X
assert ev("stop", 8) is False
steps, snaps = s.result()
print("\n".join(logs))
assert [st["type"] for st in steps] == ["click", "click", "scroll", "drag", "click"], steps
assert steps[2]["dy"] == -3 and steps[3]["dur"] == 0.6
d = tempfile.mkdtemp(); P = R.Paths(d)
routes.save(P.routes, "daily_rewards", (W, H), steps, snaps)
r = routes.load(P.routes, "daily_rewards"); assert len(r.steps) == 5 and r.snap(r.steps[0]).shape == (60, 90, 3)
print("record OK")

# ---------- replay with everything shifted by (15, 8) ----------
SH = (15, 8)
class Win:
    def client_rect(self): return (CX, CY, W, H)
class FakeVis:
    def __init__(s): s.cur, s.actions, s.skip_claim = "home", [], False
    def grab(s):
        img = screen(s.cur, SH)
        if s.skip_claim and s.cur == "rewards":
            img[260:320, 400:560] = 0                                   # CLAIM already collected
        return img
    match_image = staticmethod(R.Vision.match_image)
    def has(s, n): return False
    def find(s, n, frame=None): return None
    def find_any(s, names, frame=None): return None, None
    def click_at(s, pos):
        s.actions.append(("click", pos))
        x, y = pos
        if s.cur == "home" and abs(x - 325) < 15: s.cur = "rewards"
        elif s.cur == "rewards" and abs(x - 485) < 15: s.cur = "list"   # claim leads on
    def scroll(s, pos, n): s.actions.append(("scroll", pos, n))
    def drag(s, a, b, dur): s.actions.append(("drag", a, b, dur))
cfg, _ = configgen.load(os.path.join(d, "c.yaml"))
v = FakeVis(); bot = R.Bot(cfg, P, Win(), v)
bot.play("daily_rewards")
for a in v.actions: print("  ", a)
assert v.actions[0] == ("click", (325, 198))                 # 310+15, 190+8
assert v.actions[1] == ("click", (485, 298))
assert v.actions[3] == ("drag", (365, 248), (365, 148), 0.6)
assert v.actions[4] == ("click", (570, 48))
print("replay OK (followed the shifted buttons)")

# soft: claim missing -> skipped, rest continues
v2 = FakeVis(); v2.skip_claim = True; bot2 = R.Bot(cfg, P, Win(), v2)
v2.click_at = (lambda orig: (lambda pos: (orig(pos), setattr(v2, "cur", "list") if v2.cur == "rewards" and pos[0] > 550 else None)))(v2.click_at)
bot2.play("daily_rewards", soft=True)
print("soft actions:", [a[0] for a in v2.actions])
assert ("click", (485, 298)) not in v2.actions

# strict: missing step raises RouteMiss with its index
v3 = FakeVis(); v3.skip_claim = True; bot3 = R.Bot(cfg, P, Win(), v3); bot3.timeout = 0
bot3.snap = lambda l, v=None: None
try: bot3.play("daily_rewards"); raise SystemExit("should have failed")
except R.RouteMiss as e: print("strict miss OK:", e.index, "-", e)

# size mismatch is caught
class Win2:
    def client_rect(self): return (0, 0, 1280, 720)
try: R.Bot(cfg, P, Win2(), FakeVis()).play("daily_rewards"); raise SystemExit("no")
except R.StepFailed as e: print("size check OK:", e)
print("ALL OK")
