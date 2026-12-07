import tempfile
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import sys, os, tempfile, logging
sys.path.insert(0, ROOT)
logging.basicConfig(level=logging.INFO, format="%(message)s")
import numpy as np, cv2
import raidbot.runner as R
from raidbot import routes, configgen, tools
R.time.sleep = lambda s: None
d = tempfile.mkdtemp(); P = R.Paths(d)
c = lambda tag: {"type": "click", "x": 1, "y": 1, "tag": tag}
routes.save(P.routes, "cb_open_nightmare", (640, 360), [c("battle_menu"), c("cb_tile"), c("nm_tile")], {})
routes.save(P.routes, "cb_fight", (640, 360), [c("battle_btn"), c("start_btn")], {})
routes.save(P.routes, "cb_return", (640, 360), [c("return_btn")], {})
tools.save_region(P.regions, "cb_damage_region", (0, 0, 1, 1))
os.makedirs(P.templates); cv2.imwrite(os.path.join(P.templates, "cb_results.png"), np.zeros((5, 5, 3), np.uint8))

def run(keys, dmgs, target):
    # screen -> {visible tag: next screen}
    FLOW = {"home": {"battle_menu": "battle"}, "battle": {"cb_tile": "cb"}, "cb": {"nm_tile": "diff"},
            "diff": {"battle_btn": "team"}, "team": {"start_btn": "fight"}, "results": {"return_btn": "diff"},
            "nokeys": {}}
    st = {"screen": "home", "keys": keys, "dmg": iter(dmgs)}
    class Win:
        def client_rect(self): return (0, 0, 640, 360)
    class V:
        def grab(s): return np.zeros((2, 2, 3), np.uint8)
        def has(s, n): return n in ("cb_results", "home_marker", "popup_close")
        def find(s, n, frame=None):
            if n == "home_marker": return (1, 1) if st["screen"] == "home" else None
            if n == "cb_results": return (1, 1) if st["screen"] == "results" else None
            if n == "popup_close": return (1, 1) if st["screen"] == "nokeys" else None
        def find_any(s, names, frame=None):
            for n in names:
                if s.find(n): return n, (1, 1)
            return None, None
        def wait(s, names, timeout, interval=1):
            if st["screen"] == "fight": st["screen"] = "results"
            return s.find_any(names)
        def click_at(s, pos):
            if st["screen"] == "nokeys": st["screen"] = "diff2"
    v = V(); cfg, _ = configgen.load(os.path.join(d, "c.yaml"))
    bot = R.Bot(cfg, P, Win(), v); bot.snap = lambda l, v=None: None
    def locate(route, step, timeout, popups=True, vis=None):
        return (1, 1) if step["tag"] in FLOW.get(st["screen"], {}) else None
    def act(step, pos, vis=None):
        nxt = FLOW[st["screen"]][step["tag"]]
        if step["tag"] == "battle_btn" and st["keys"] == 0: nxt = "nokeys"
        if step["tag"] == "start_btn": st["keys"] -= 1
        st["screen"] = nxt
    bot.locate, bot.act = locate, act
    bot.read_damage = lambda region: next(st["dmg"])
    # going home from difficulty page / no-keys popup
    orig_go_home = bot.go_home
    def go_home(tries=10):
        if st["screen"] in ("diff", "diff2", "nokeys"): st["screen"] = "home"
        return orig_go_home(tries)
    bot.go_home = go_home
    bot.tally = R.Tally(os.path.join(d, f"t{keys}{target}.json"))
    acc = dict(cfg["accounts"][0], cb_target=target)
    bot.clan_boss(acc)
    return st["screen"], bot.tally.battles("main:nightmare"), bot.tally.get("main:nightmare")

print("-- top chest case --");   r = run(6, [15e6, 14e6, 13e6, 9e6], "40M"); print(r); assert r == ("home", 3, 42e6)
print("-- out of keys case --"); r = run(2, [10e6, 10e6, 10e6], "40M"); print(r); assert r == ("home", 2, 20e6)
print("ALL OK")
