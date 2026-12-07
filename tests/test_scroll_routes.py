import tempfile
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
"""Record and replay: home -> Battle -> drag the map to Clan Boss -> Demon Lord -> wheel down to Nightmare.
The fake game reacts to the same mouse events the recorder hears (press/release/scroll)."""
import sys, os, tempfile, logging
sys.path.insert(0, ROOT)
logging.basicConfig(level=logging.INFO, format="%(message)s")
import cv2, numpy as np
import raidbot.runner as R
from raidbot import routes, configgen
from raidbot.recorder import Session
from raidbot.vision import Vision
import fakeclock, raidbot.vision
fakeclock.install(R, raidbot.vision)
F = cv2.FONT_HERSHEY_SIMPLEX
W, H, CX, CY = 1280, 720, 200, 100            # game area on screen
MAP = ["CAMPAIGN", "DUNGEONS", "FACTION WARS", "ARENA", "CLAN BOSS", "DOOM TOWER", "CURSED CITY"]
DIFFS = ["EASY", "NORMAL", "HARD", "BRUTAL", "NIGHTMARE", "ULTRA-NIGHTMARE"]
NOTCH = 60                                    # px the difficulty list moves per wheel notch

class Game:
    def __init__(s, map_x=0, list_y=0, drag_gain=1.0, wheel_gain=1.0):
        s.page, s.map_x, s.list_y = "home", map_x, list_y
        s.drag_gain, s.wheel_gain = drag_gain, wheel_gain
        s.picked = None
    def tiles(s):
        if s.page == "home":
            return [("BATTLE", 1100, 640, 150, 60)]
        if s.page == "map":
            return [(n, 150 + i * 420 - s.map_x, 360, 360, 300) for i, n in enumerate(MAP)
                    if -360 < 150 + i * 420 - s.map_x < W]
        if s.page == "cb":
            return [("DEMON LORD", 500, 360, 300, 220)]
        if s.page == "dl":
            return [(d, 40, 140 + i * 130 - s.list_y, 330, 100) for i, d in enumerate(DIFFS)
                    if 90 <= 140 + i * 130 - s.list_y <= H - 100] + [("BATTLE", 1000, 620, 200, 70)]
        return []
    def render(s):
        img = np.random.RandomState(5).randint(15, 45, (H, W, 3)).astype(np.uint8)
        cv2.putText(img, s.page.upper(), (20, 40), F, 1, (200, 200, 200), 2)
        if s.page == "dl":
            cv2.rectangle(img, (30, 90), (380, H - 10), (50, 40, 35), 2)
        for i, (n, x, y, w, h) in enumerate(s.tiles()):
            col = ((70 + 37 * len(n)) % 200 + 40, (30 * len(n)) % 160 + 60, 120)
            cv2.rectangle(img, (x, y), (x + w, y + h), col, -1)
            cv2.putText(img, n, (x + 12, y + h // 2 + 8), F, 0.75, (255, 255, 255), 2)
        return img
    def hit(s, x, y):
        for n, tx, ty, w, h in s.tiles():
            if tx <= x < tx + w and ty <= y < ty + h:
                return n
    def click(s, x, y):
        n = s.hit(x, y)
        nxt = {("home", "BATTLE"): "map", ("map", "CLAN BOSS"): "cb", ("cb", "DEMON LORD"): "dl"}.get((s.page, n))
        if nxt: s.page = nxt
        elif s.page == "dl" and n in DIFFS: s.picked = n
        elif s.page == "dl" and n == "BATTLE" and s.picked: s.page = "battle:" + s.picked
    def drag(s, x0, y0, x1, y1):
        if s.page == "map":
            s.map_x = int(min(max(0, s.map_x - (x1 - x0) * s.drag_gain), 150 + 7 * 420 - W + 40))
    def scroll(s, x, y, notches):
        if s.page == "dl" and 30 <= x <= 380:
            s.list_y = int(min(max(0, s.list_y - notches * NOTCH * s.wheel_gain), 130 * 6 + 140 - H + 120))

# ---------------- record, like a person would ----------------
game = Game()
class Grab:
    def before(self, t): return game.render()
sess = Session((CX, CY, W, H), Grab(), (90, 60), log=print)
t = [0.0]
def ev(kind, x=None, y=None, dy=None, dt=0.3):
    t[0] += dt
    e = (kind, t[0]) + (() if x is None else (CX + x, CY + y)) + (() if dy is None else (dy,))
    sess.handle(e)
def click(name):
    n, x, y, w, h = next(tl for tl in game.tiles() if tl[0] == name)
    ev("press", x + w // 2, y + h // 2); ev("release", x + w // 2, y + h // 2, dt=0.08); game.click(x + w // 2, y + h // 2)
def drag(x0, y0, x1, y1):
    ev("press", x0, y0); ev("release", x1, y1, dt=0.6); game.drag(x0, y0, x1, y1)
def wheel(x, y, notches):
    for _ in range(abs(notches)):          # Windows reports one event per notch, ~0.1 s apart
        ev("scroll", x, y, dy=-1 if notches < 0 else 1, dt=0.1); game.scroll(x, y, -1 if notches < 0 else 1)

print("== recording")
click("BATTLE")
assert "CLAN BOSS" not in [x[0] for x in game.tiles()], "Clan Boss must start off screen"
drag(1100, 300, 300, 300)                  # swipe the map left
drag(1100, 300, 500, 300)                  # and again
click("CLAN BOSS"); click("DEMON LORD")
assert "NIGHTMARE" not in [x[0] for x in game.tiles()], "Nightmare must start below the fold"
wheel(200, 400, -2); wheel(200, 400, -1)   # three notches, with a tiny pause between
click("NIGHTMARE")
ev("stop")
steps, snaps = sess.result()
print([s["type"] + (f"({s['dy']})" if s["type"] == "scroll" else "") for s in steps])
assert [s["type"] for s in steps] == ["click", "drag", "drag", "click", "click", "scroll", "click"], steps
assert steps[5]["dy"] == -3, "three wheel notches should merge into one scroll step"
d = tempfile.mkdtemp(); P = R.Paths(d)
routes.save(P.routes, "cb_open_nightmare", (W, H), steps, snaps)

# ---------------- replay against fresh games ----------------
class Vis:
    threshold = 0.85
    match_image = staticmethod(Vision.match_image)
    def __init__(s, g): s.g = g
    def grab(s): return s.g.render()
    def click_at(s, p): s.g.click(*p)
    def drag(s, a, b, dur): s.g.drag(a[0], a[1], b[0], b[1])
    def scroll(s, p, n): s.g.scroll(p[0], p[1], n)
    def match(s, name, frame=None): return None, None, 0.0
    def has(s, name): return False
    def find_any(s, names, frame=None): return None, None
class Win:
    def client_rect(s): return (CX, CY, W, H)
cfg, _ = configgen.load(os.path.join(d, "c.yaml"))
cfg["settings"]["click_pause"] = 0; cfg["settings"]["step_timeout"] = 0.3
def replay(label, **kw):
    g = Game(**kw)
    bot = R.Bot(cfg, P, Win(), Vis(g)); bot.snap = lambda *a, **k: None
    try:
        bot.play("cb_open_nightmare")
        ok = g.picked == "NIGHTMARE"
        err = "" if ok else f"ended on {g.page}, picked {g.picked}"
    except Exception as e:
        ok, err = False, str(e)
    print(f"  {'PASS' if ok else 'FAIL'}  {label}  {err}")
    return ok
print("== replay")
res = {
 "same as recorded": replay("same as recorded"),
 "map drags 20% further": replay("map drags 20% further (momentum)", drag_gain=1.2),
 "map drags 25% less": replay("map drags 25% less", drag_gain=0.75),
 "wheel moves 1/3 less": replay("wheel moves a third less", wheel_gain=0.67),
 "map remembered far right": replay("game remembered the map scrolled right", map_x=1500),
 "map remembered middle": replay("game remembered the map half way", map_x=700),
 "list remembered at bottom": replay("game remembered the difficulty list at the bottom", list_y=400),
 "drag barely moves": replay("map drags less than half as far", drag_gain=0.45),
 "drag very weak": replay("map drags under a third as far", drag_gain=0.3),
 "drag doubles": replay("map drags twice as far", drag_gain=2.0),
 "wheel barely moves": replay("wheel moves only 15% as far", wheel_gain=0.15),
 "wheel 2.5x": replay("wheel moves 2.5x as far", wheel_gain=2.5),
 "both off": replay("map remembered half way AND wheel weak", map_x=900, wheel_gain=0.2),
}
print("ALL PASS" if all(res.values()) else "SOME FAILED")
sys.exit(0 if all(res.values()) else 1)
