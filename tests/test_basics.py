import tempfile
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import sys, os, tempfile, ast, cv2, numpy as np
sys.path.insert(0, ROOT)
from raidbot import configgen, catalog, tools, runner, ui, wizard
from raidbot.ocr import GlyphReader, binarize, segment, parse_amount
from raidbot.tally import Tally
from raidbot.vision import Vision

# 1. every name main.py / wizard.py use from our modules exists
mods = {"ui": ui, "configgen": configgen, "tools": tools, "catalog": catalog, "runner": runner}
for f in ["main.py", "raidbot/wizard.py"]:
    tree = ast.parse(open(os.path.join(ROOT, f)).read())
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in mods:
            assert hasattr(mods[n.value.id], n.attr), (f, n.value.id, n.attr)
        if isinstance(n, ast.ImportFrom) and n.module and n.module.split(".")[-1] in mods:
            for a in n.names: assert hasattr(mods[n.module.split(".")[-1]], a.name), (f, n.module, a.name)
print("interfaces OK")

# 2. config round trip + targets
d = tempfile.mkdtemp(); p = os.path.join(d, "c.yaml")
cfg, existed = configgen.load(p); assert not existed
cfg["accounts"].append({"name": "alt1", "login": "email", "clan_boss": True, "cb_difficulty": "ultra_nightmare", "cb_target": "72.5M"})
configgen.save(p, cfg); cfg2, existed = configgen.load(p); assert existed and cfg2 == cfg
assert configgen.account_target(cfg, cfg["accounts"][0]) == ""
assert configgen.account_target(cfg, cfg["accounts"][1]) == "72.5M"
print("config OK")

# 3. catalog covers what's needed
secs = catalog.needed(cfg); names = [i["name"] for s in secs for i in s["items"]]
assert names == ["home_marker", "back_button", "popup_close"]
print("catalog OK:", len(names), "buttons in", [s["id"] for s in secs])

# 4. tally
t = Tally(os.path.join(d, "t.json"))
t.add("main:nightmare", 12e6); assert t.add("main:nightmare", 30e6) == 42e6 and t.battles("main:nightmare") == 2
t.set("main:nightmare", 0); assert t.get("main:nightmare") == 0 and t.battles("main:nightmare") == 0
print("tally OK, period", t.period())

# 5. digit reading: render digits, teach one sample of each, read a number back
def render(text):
    img = np.zeros((40, 260, 3), np.uint8)
    cv2.putText(img, text, (5, 30), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
    return img
r = GlyphReader(os.path.join(d, "glyphs"))
for s in ["0123456789", "M"]:
    bw = binarize(render(s)); boxes = segment(bw)
    assert len(boxes) == len(s), (s, len(boxes))
    for ch, (x, y, w, h) in zip(s, boxes): r.save(ch, bw[y:y+h, x:x+w])
r.reload(); assert tools.missing_digits(r) == []
for txt, want in [("41,600,512", 41600512), ("38.4M", 38.4e6)]:
    got = tools.read_preview(r, render(txt)); print("  read", got); assert got[1] == want
print("ocr OK")

# 6. button matching on a synthetic screen
class W:  # fake window
    def client_rect(self): return (0, 0, 640, 360)
tdir = os.path.join(d, "tpl"); os.makedirs(tdir)
screen = np.random.RandomState(1).randint(0, 60, (360, 640, 3)).astype(np.uint8)
cv2.putText(screen, "BATTLE", (400, 300), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 200, 255), 2)
tools.save_template(tdir, "battle_button", screen, (395, 270, 120, 40))
v = Vision(tdir, W())
x, y, s = v.match("battle_button", screen); assert (x, y) == (455, 290) and s > 0.99
assert v.find("battle_button", np.zeros_like(screen)) is None
assert v.find_any(["nope", "battle_button"], screen)[0] == "battle_button"
print("vision OK")

# 7. clan boss decision
c = configgen.DEFAULT
assert runner.decide_cb(cfg, None, None, True) is True
assert runner.decide_cb(cfg, False, "clan_boss", True) is False
cfg["clan_boss"]["mode"] = "ask"; assert runner.decide_cb(cfg, None, None, True) is True
print("ALL OK")
