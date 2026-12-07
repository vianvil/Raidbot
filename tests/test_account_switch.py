import tempfile
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
# Account switch: record a screen-wide route with Session, replay it against a fake "desktop"
# where the launcher is shifted, then check wait_for_game / current account bookkeeping.
import os, sys, tempfile, numpy as np, cv2
sys.path.insert(0, ROOT)
from raidbot import routes, configgen, runner as R
from raidbot.recorder import Session
F = cv2.FONT_HERSHEY_SIMPLEX
def desktop(dx=0, page=0):
    img = np.random.RandomState(1).randint(20, 60, (1080, 1920, 3)).astype(np.uint8)
    cv2.rectangle(img, (300 + dx, 200), (1100 + dx, 800), (60, 50, 45), -1)
    if page == 0: cv2.putText(img, "PROFILE", (900 + dx, 260), F, 1, (255, 255, 255), 2)
    if page == 1: cv2.putText(img, "alt1  Lv 60", (400 + dx, 500), F, 1, (230, 230, 120), 2)
    if page == 2: cv2.putText(img, "PLAY", (600 + dx, 720), F, 1.5, (255, 255, 255), 3)
    return img
class G:
    def __init__(s): s.f = None
    def before(s, t): return s.f
g = G(); s = Session((0, 0, 1920, 1080), g, (90, 60), log=print)
for page, (x, y) in enumerate([(950, 250), (480, 490), (650, 710)]):
    g.f = desktop(0, page); s.handle(("press", 1, x, y)); s.handle(("release", 1.05, x, y))
steps, snaps = s.result()
d = tempfile.mkdtemp(); P = R.Paths(d); os.makedirs(P.state, exist_ok=True)
routes.save(P.routes, "switch_alt1", (1920, 1080), steps, snaps, space="screen")
assert routes.load(P.routes, "switch_alt1").space == "screen" and routes.title("switch_alt1") == "Switch to alt1"
cfg, _ = configgen.load(os.path.join(d, "c.yaml")); cfg["settings"]["click_pause"] = 0
st = {"page": 0, "clicks": []}
from raidbot.vision import Vision
class SV:  # the whole desktop, launcher moved 70 px right
    match_image = staticmethod(Vision.match_image)
    threshold = 0.8
    def grab(self): return desktop(70, st["page"])
    def click_at(self, p): st["clicks"].append(p); st["page"] += 1
class Win:
    def exists(self): return st["page"] >= 3
    def prepare(self): pass
    def client_rect(self): return (0, 0, 1280, 720)
bot = R.Bot(cfg, P, Win(), SV()); bot._screen_vis = SV()
bot.wait_home = lambda t: True; R.time.sleep = lambda x: None
R.save_current_account(P, "main")
assert bot.switch_to({"name": "alt1"}) is True
print("clicks", st["clicks"]); assert [c[0] for c in st["clicks"]] == [1020, 550, 720]
assert R.load_current_account(P) == "alt1"
assert bot.switch_to({"name": "alt1"}) is True and len(st["clicks"]) == 3   # already there
assert bot.switch_to({"name": "alt2"}) is False                              # not recorded: skipped
print("ALL OK")
