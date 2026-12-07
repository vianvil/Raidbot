import tempfile
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
"""Demon Lord by image recognition, against a fake game. Buttons are captured as boxes on screenshots."""
import sys, os, tempfile, logging
sys.path.insert(0, ROOT)
logging.basicConfig(level=logging.INFO, format="%(message)s")
import cv2, numpy as np
import raidbot.runner as R
from raidbot import configgen, tools, cbbuttons
from raidbot.vision import Vision
import fakeclock, raidbot.vision
fakeclock.install(R, raidbot.vision)
F = cv2.FONT_HERSHEY_SIMPLEX
W, H = 1280, 720
MAP = ["CAMPAIGN", "DUNGEONS", "FACTION WARS", "ARENA", "CLAN BOSS", "DOOM TOWER", "CURSED CITY"]
DIFFS = ["EASY", "NORMAL", "HARD", "BRUTAL", "NIGHTMARE", "ULTRA-NIGHTMARE"]

class Game:
    def __init__(s, map_x=0, list_y=0, keys=3, wheel_gain=1.0, drag_gain=1.0, deaf=0, popup_after_keys=True):
        s.page, s.map_x, s.list_y, s.keys = "home", map_x, list_y, keys
        s.wheel_gain, s.drag_gain, s.deaf = wheel_gain, drag_gain, deaf   # deaf: ignore this many clicks
        s.picked, s.fights, s.popup = None, [], False
        s.popup_after_keys = popup_after_keys
    def tiles(s):
        p = s.page
        if s.popup:
            return [("NO KEYS LEFT", 440, 260, 400, 120), ("X", 860, 230, 50, 50)]
        if p == "home":
            return [("HOME", 20, 15, 120, 40), ("BATTLE", 1100, 640, 150, 60)]
        if p == "map":
            return [("<", 15, 15, 50, 40)] + [(n, 150 + i * 420 - s.map_x, 360, 360, 300) for i, n in enumerate(MAP)
                    if -360 < 150 + i * 420 - s.map_x < W]
        if p == "cb":
            return [("<", 15, 15, 50, 40), ("DEMON LORD", 500, 360, 300, 220)]
        if p == "dl":
            return [("<", 15, 15, 50, 40)] + [(d, 40, 140 + i * 130 - s.list_y, 330, 100) for i, d in enumerate(DIFFS)
                    if 90 <= 140 + i * 130 - s.list_y <= H - 100] + [("FIGHT", 1000, 620, 200, 70)]
        if p == "team":
            return [("<", 15, 15, 50, 40), ("START", 1050, 630, 180, 70)]
        if p == "results":
            return [("VICTORY", 520, 60, 240, 60), ("RETURN", 80, 630, 200, 60)]
        return []
    def render(s):
        img = np.random.RandomState(5).randint(15, 45, (H, W, 3)).astype(np.uint8)
        for n, x, y, w, h in s.tiles():
            col = ((70 + 37 * len(n)) % 200 + 40, (30 * len(n)) % 160 + 60, 120)
            cv2.rectangle(img, (x, y), (x + w, y + h), col, -1)
            cv2.putText(img, n, (x + 12, y + h // 2 + 8), F, 0.75, (255, 255, 255), 2)
        if s.page == "dl" and s.picked:
            cv2.putText(img, "SELECTED: " + s.picked, (600, 120), F, 0.7, (255, 255, 0), 2)
        return img
    def click(s, x, y):
        if s.deaf > 0:
            s.deaf -= 1; return
        hit = next((n for n, tx, ty, w, h in s.tiles() if tx <= x < tx + w and ty <= y < ty + h), None)
        if s.popup:
            if hit == "X": s.popup = False
            return
        p = s.page
        if hit == "<": s.page = {"map": "home", "cb": "map", "dl": "cb", "team": "dl"}[p]
        elif (p, hit) == ("home", "BATTLE"): s.page = "map"
        elif (p, hit) == ("map", "CLAN BOSS"): s.page = "cb"
        elif (p, hit) == ("cb", "DEMON LORD"): s.page = "dl"
        elif p == "dl" and hit in DIFFS: s.picked = hit
        elif (p, hit) == ("dl", "FIGHT"):
            if s.keys > 0: s.page = "team"
            elif s.popup_after_keys: s.popup = True
        elif (p, hit) == ("team", "START"):
            s.keys -= 1; s.fights.append(s.picked); s.page = "results"
        elif (p, hit) == ("results", "RETURN"): s.page = "dl"
    def drag(s, a, b):
        if s.page == "map":
            s.map_x = int(min(max(0, s.map_x - (b[0] - a[0]) * s.drag_gain), 150 + 7 * 420 - W + 40))
        if s.page == "dl" and 30 <= a[0] <= 380:
            s.list_y = int(min(max(0, s.list_y - (b[1] - a[1]) * s.drag_gain), 130 * 6 + 140 - H + 120))
    def scroll(s, p, n):
        if s.page == "dl" and 30 <= p[0] <= 380:
            s.list_y = int(min(max(0, s.list_y - n * 60 * s.wheel_gain), 130 * 6 + 140 - H + 120))

class Win:
    def client_rect(s): return (0, 0, W, H)
    def prepare(s): pass
class GVis(Vision):
    def __init__(s, root, game):
        super().__init__(root, Win(), 0.85); s.g = game
    def grab(s): return s.g.render()
    def click_at(s, p): s.g.click(*p)
    def drag(s, a, b, d): s.g.drag(a, b)
    def scroll(s, p, n): s.g.scroll(p, n)

# ---- capture the buttons, like a person drawing boxes on screenshots ----
d = tempfile.mkdtemp(); P = R.Paths(d); os.makedirs(P.templates)
cfg, _ = configgen.load(os.path.join(d, "c.yaml"))
cfg["settings"].update(click_pause=0, step_timeout=0.2)
cfg["accounts"][0]["cb_difficulty"] = "nightmare"
def capture(name, game, tile, pad=4):
    f = game.render()
    n, x, y, w, h = next(t for t in game.tiles() if t[0] == tile)
    box = (max(0, x - pad), max(0, y - pad), w + 2 * pad, h + 2 * pad)
    tools.save_template(P.templates, name, f, box); cbbuttons.save_pos(P.templates, name, box, (W, H))
cap = Game()
capture("home_marker", cap, "HOME"); capture("cb_btn_battle", cap, "BATTLE")
cap.page = "map"; capture("back_button", cap, "<"); cap.map_x = 1400; capture("cb_btn_clan_boss", cap, "CLAN BOSS")
cap.page = "cb"; capture("cb_btn_demon_lord", cap, "DEMON LORD")
cap.page = "dl"; cap.list_y = 400; capture("cb_diff_nightmare", cap, "NIGHTMARE"); capture("cb_btn_fight", cap, "FIGHT")
cap.page = "team"; capture("cb_btn_start", cap, "START")
cap.page = "results"; capture("cb_results", cap, "VICTORY"); capture("cb_btn_leave", cap, "RETURN")
cap.page = "home"; cap.popup = True; capture("popup_close", cap, "X")
assert not cbbuttons.missing(cfg, P.templates), cbbuttons.missing(cfg, P.templates)
assert cbbuttons.method(cfg, P.templates, P.routes, "nightmare") == "buttons"

# ultra-nightmare look-alike check (what the Capture dialog warns about)
from raidbot.recorder import runner_up
cap.popup = False; cap.page = "dl"; cap.list_y = 400; f = cap.render()
n, x, y, w, h = next(t for t in cap.tiles() if t[0] == "NIGHTMARE")
word = f[y + 30:y + 62, x + 8:x + 150]
print("box round just the word NIGHTMARE -> look-alike score", round(runner_up(f, word, (x + 8, y + 30)), 2),
      "| whole button ->", round(runner_up(f, f[y - 4:y + h + 4, x - 4:x + w + 4], (x - 4, y - 4)), 2))

def run(label, **kw):
    g = Game(**kw)
    bot = R.Bot(cfg, P, Win(), GVis(P.templates, g)); bot.snap = lambda *a, **k: None
    try:
        bot.clan_boss(cfg["accounts"][0])
        ok = g.fights == ["NIGHTMARE"] * min(kw.get("keys", 3), 10) and g.page == "home"
        err = "" if ok else f"fights={g.fights} page={g.page}"
    except Exception as e:
        ok, err = False, f"{type(e).__name__}: {e} (fights={g.fights}, page={g.page})"
    print(f"  {'PASS' if ok else 'FAIL'}  {label}  {err}")
    return ok

print("== runs")
res = [run("normal: 3 keys"),
       run("map starts at the left, Clan Boss off screen", map_x=0),
       run("map remembered far right", map_x=1850),
       run("difficulty list at top, Nightmare below the fold", list_y=0),
       run("weak mouse wheel", list_y=0, wheel_gain=0.3),
       run("game ignores the first 2 clicks (busy)", deaf=2),
       run("no keys at all", keys=0),
       run("1 key", keys=1)]

print("== button check")
def check(game):
    bot = R.Bot(cfg, P, Win(), GVis(P.templates, game)); bot.snap = lambda *a, **k: None
    return bot.check_buttons(["nightmare"])
r = check(Game(map_x=0, list_y=0))
for n, v in r.items(): print("   ", n, v[0], v[2])
want_ok = ["cb_btn_battle", "cb_btn_clan_boss", "cb_btn_demon_lord", "cb_diff_nightmare", "cb_btn_fight"]
ok1 = all(r[n][0] == "ok" for n in want_ok)
# fight-only buttons: remembered from the real runs above
ok2 = all(r[n][0] == "unchecked" and "last fight" in r[n][2] for n in ("cb_btn_start", "cb_results", "cb_btn_leave"))
print(f"  {'PASS' if ok1 and ok2 else 'FAIL'}  everything found; fight-only buttons show their last fight")
res.append(ok1 and ok2)

# a game update changes the Demon Lord tile: the check must say so, and stop at that point
class Updated(Game):
    def tiles(s):
        return [(("DEMON LORD II" if t[0] == "DEMON LORD" else t[0]),) + tuple(t[1:]) for t in super().tiles()]
r = check(Updated())
ok3 = r["cb_btn_demon_lord"][0] == "missing" and r["cb_btn_battle"][0] == "ok"
print(f"  {'PASS' if ok3 else 'FAIL'}  changed button reported: {r['cb_btn_demon_lord'][2]}")
res.append(ok3)

# a slight change (the button got a bit darker): still found, but flagged as weak
class Dimmer(Game):
    def render(s):
        img = super().render()
        if s.page == "cb":
            img[360:580, 500:800] = (img[360:580, 500:800] * 0.55).astype(img.dtype)
            cv2.putText(img, "NEW", (520, 400), F, 0.6, (255, 255, 255), 1)
        return img
r = check(Dimmer())
print("   demon lord after dimming:", r["cb_btn_demon_lord"])
ok4 = r["cb_btn_demon_lord"][0] in ("weak", "missing")
print(f"  {'PASS' if ok4 else 'FAIL'}  changed look flagged ({r['cb_btn_demon_lord'][0]})")
res.append(ok4)
cfg["settings"]["button_threshold"] = 0.97      # now a perfect match only just passes
r = check(Game())
ok5 = r["cb_btn_battle"][0] == "weak" and "capture it again soon" in r["cb_btn_battle"][2]
print(f"  {'PASS' if ok5 else 'FAIL'}  only-just matches flagged as weak: {r['cb_btn_battle'][2]}")
cfg["settings"]["button_threshold"] = 0.88
res.append(ok5)
print("ALL PASS" if all(res) else "SOME FAILED")
sys.exit(0 if all(res) else 1)
