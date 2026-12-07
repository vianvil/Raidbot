import tempfile
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import sys, os, tempfile; sys.path.insert(0, ROOT)
from raidbot import window as W, configgen
wins = [(1, "RaidBot - File Explorer", "explorer.exe"), (2, "RaidBot", "raidbot"), (3, "raid tips - Google Chrome", "chrome.exe"),
        (4, "Plarium Play", "plariumplay.exe"), (5, "Raid: Shadow Legends", "raid.exe")]
W._windows = lambda: [(h, t) for h, t, _ in wins]
W.process_name = lambda h: {h: e for h, _, e in wins}[h]
W.window_size = lambda h: (1280, 720)
assert W.game_window_titles() == ["Raid: Shadow Legends"], W.game_window_titles()
g = W.GameWindow("RaidBot - File Explorer", 1280, 720)          # the bad saved setting
assert g.hwnd().value == 5 and g.found_title == "Raid: Shadow Legends"
assert W.GameWindow("Raid: Shadow Legends", 1280, 720).hwnd().value == 5
wins.pop()                                                       # game closed
try: W.GameWindow("RaidBot - File Explorer", 1280, 720)._need(); raise SystemExit("should fail")
except RuntimeError as e: print("msg:", e)
assert W.GameWindow("Raid: Shadow Legends", 1280, 720).hwnd() is None
d = tempfile.mkdtemp(); p = os.path.join(d, "config.yaml")
open(p, "w").write("game:\n  window_title: RaidBot - File Explorer\n")
assert configgen.load(p)[0]["game"]["window_title"] == "Raid: Shadow Legends"
print("ALL OK")
