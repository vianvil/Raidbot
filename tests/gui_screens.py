import tempfile
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import sys, os, tempfile, logging, threading, time
sys.path.insert(0, ROOT)
import cv2, numpy as np, mss
import tkinter as tk
import raidbot.app as A
from raidbot import routes, tools, configgen
from raidbot.runner import Paths, make_targets, make_tally
SHOTS = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
os.makedirs(SHOTS, exist_ok=True)
F = cv2.FONT_HERSHEY_SIMPLEX

# ---------- a fake game screen ----------
def game_frame():
    img = np.random.RandomState(3).randint(25, 55, (720, 1280, 3)).astype(np.uint8)
    cv2.putText(img, "HOME", (30, 50), F, 1.2, (255, 255, 255), 3)
    cv2.rectangle(img, (240, 110), (1040, 640), (40, 34, 30), -1)
    def button(x, y, text, col, tcol=(255, 255, 255)):
        (tw, th), _ = cv2.getTextSize(text, F, 0.9, 2)
        cv2.rectangle(img, (x, y), (x + tw + 30, y + th + 26), col, -1)
        cv2.putText(img, text, (x + 15, y + th + 13), F, 0.9, tcol, 2, cv2.LINE_AA)
    button(320, 250, "COLLECT", (60, 170, 60)); button(620, 250, "COLLECT", (110, 110, 110), (200, 200, 200))
    button(320, 400, "GET", (40, 140, 220)); button(620, 400, "GET", (40, 140, 220))
    pts = np.array([[715, 420], [725, 410], [735, 420], [725, 432]]); cv2.fillPoly(img, [pts], (200, 60, 230))
    cv2.putText(img, "50", (742, 428), F, 0.6, (255, 255, 255), 2)
    cv2.line(img, (995, 125), (1020, 150), (230, 230, 230), 4); cv2.line(img, (1020, 125), (995, 150), (230, 230, 230), 4)
    cv2.circle(img, (520, 160), 11, (30, 30, 230), -1); cv2.putText(img, "!", (516, 167), F, 0.6, (255, 255, 255), 2)
    cv2.putText(img, "41.600.512", (500, 560), F, 1.4, (255, 255, 255), 3)
    return img
FRAME = game_frame()

import types
from raidbot import window as W
_wins = [(1, "RaidBot - File Explorer", "explorer.exe"), (2, "RaidBot", "raidbot"), (4, "Plarium Play", "plariumplay.exe"),
         (5, "Raid: Shadow Legends", "raid.exe")]
W._windows = lambda: [(h, t) for h, t, _ in _wins]
W.process_name = lambda h: {h: e for h, _, e in _wins}[h]
W.window_size = lambda h: (1280, 720) if h == 5 else (900, 600)
class FakeWin:
    found_title = None
    def hwnd(self): return types.SimpleNamespace(value=5)
    def exists(self): return True
    def prepare(self): pass
    def client_rect(self): return (0, 0, 1280, 720)
class FakeVis:
    def grab(self): return FRAME.copy()
    threshold = 0.85
    def match(self, name, frame=None): return (70, 35, 0.97) if name == "home_marker" else (None, None, 0.0)
    def template(self, name): return FRAME[20:50, 25:110]
A.build = lambda cfg, P: (FakeWin(), FakeVis())
A.forget_saved_logins = lambda names: 2   # pretend an old version had saved two passwords
A.messagebox.showinfo = lambda *a, **k: print("INFO:", a[1][:90])

# ---------- a data folder with some setup done ----------
root = tempfile.mkdtemp(); P = Paths(root)
cfg, _ = configgen.load(P.config)
cfg["accounts"] = [
    {"name": "main", "login": "email", "email": "me@example.com", "daily_rewards": True, "clan_boss": True,
     "cb_difficulty": "nightmare", "cb_target": "40M"},
    {"name": "alt1", "login": "email", "email": "alt@example.com", "daily_rewards": True, "clan_boss": True,
     "cb_difficulty": "ultra_nightmare"}]
os.makedirs(P.templates); configgen.save(P.config, cfg)
tools.save_template(P.templates, "home_marker", FRAME, (25, 20, 110, 40))
lib = make_targets(cfg, P)
lib.add("collect", FRAME[258:290, 330:470]); lib.add("collect", FRAME[408:440, 330:395])
lib.add("close", FRAME[118:158, 988:1028]); lib.add("badge", FRAME[146:174, 506:534])
routes.save(P.routes, "switch_main", (1920, 1080), [{"type": "click", "x": 5, "y": 5}], {}, space="screen")
routes.save(P.routes, "cb_open_nightmare", (1280, 720), [{"type": "click", "x": 5, "y": 5}], {})
tools.save_region(P.regions, "cb_damage_region", (490, 520, 260, 55))
t = make_tally(cfg, P); t.add("main:nightmare", 23.4e6); t.add("main:nightmare", 19.1e6)

app = A.App(root)
app.geometry("1040x720+20+20")
log = logging.getLogger("raidbot")
for m in ["---- Running everything ----", "== main ==", "  rewards: sweeping", "    pressed collect_1",
          "    pressed collect_2", "  rewards: 2 button(s) pressed", "  Demon Lord Nightmare: 0.00M so far today, stopping above 40M",
          "    fight 1: 23.40M, today 23.40M", "    fight 2: 19.10M, today 42.50M", "    top chest reached"]:
    log.info(m)
log.warning("  How to switch to alt1 hasn't been recorded (Accounts tab). Skipped.")
import yaml; print("stripped:", all("email" not in a and "login" not in a for a in yaml.safe_load(open(P.config))["accounts"]))
print("forgot:", app.forgot, os.path.exists(os.path.join(P.state, "logins_forgotten")))

def shoot(w, name):
    w.update(); time.sleep(0.15); w.update()
    x, y, ww, hh = w.winfo_rootx(), w.winfo_rooty(), w.winfo_width(), w.winfo_height()
    with mss.mss() as s:
        img = np.array(s.grab({"left": x, "top": y, "width": ww, "height": hh}))
    cv2.imwrite(os.path.join(SHOTS, name + ".png"), cv2.cvtColor(img, cv2.COLOR_BGRA2BGR))
    print("shot", name, ww, hh)

def top():
    tops = [c for c in app.winfo_children() if isinstance(c, tk.Toplevel)]
    return tops[-1] if tops else None

steps = []
def step(fn): steps.append(fn); return fn
def run_steps(i=0):
    if i >= len(steps):
        print("ALL STEPS DONE"); app.destroy(); return
    try:
        steps[i]()
    except Exception as e:
        import traceback; traceback.print_exc(); print("STEP FAILED", i)
    app.after(500, run_steps, i + 1)

for key in ["run", "setup", "accounts", "buttons", "cb", "settings", "debug"]:
    step(lambda key=key: (app.nb.select(app.tabs[key]), app.after(1, lambda: None), shoot(app, "tab_" + key)))

@step
def account_dialog():
    def later():
        d = top(); shoot(d, "dlg_account"); d.v["name"].set("bad name"); d._save(); shoot(d, "dlg_account_error"); d.destroy()
    app.after(700, later); app.acc_tree.selection_set("main"); app.edit_account()

@step
def box_select():
    def later():
        d = top()
        c = d.c
        c.event_generate("<ButtonPress-1>", x=int(320 * d.s), y=int(255 * d.s))
        c.event_generate("<B1-Motion>", x=int(470 * d.s), y=int(292 * d.s))
        shoot(d, "dlg_boxselect"); d._save()
    app.after(1500, later)
    app.grab_game(lambda fr: app.add_sample("collect", fr))
    # grab_game returns immediately; keep the event loop busy until the dialog is done
    end = time.time() + 4
    while time.time() < end: app.update(); time.sleep(0.02)
    shoot(app, "tab_buttons_after_add")

@step
def scan_view():
    def later(): d = top(); shoot(d, "dlg_scan"); d.destroy()
    app.after(800, later); app.show_scan(FRAME)

@step
def digits():
    import shutil; shutil.rmtree(P.glyphs, ignore_errors=True)
    def later():
        d = top(); shoot(d, "dlg_digits")
        for k in "41600512": 
            if d.winfo_exists() and d.todo: d._answer(k)
    app.after(800, later)
    from raidbot.runner import make_reader
    reader = make_reader(cfg, P)
    A.DigitTeacher(app, reader, FRAME[520:575, 490:750])
    print("digits now read:", tools.read_preview(reader, FRAME[520:575, 490:750]))

@step
def record():
    import raidbot.recorder as R
    def fake_record(win, root_, name, screen=False, snap_size=None, log=print):
        print("record", name, "screen=", screen)
        for i, m in enumerate(["    1. click at (612, 640)", "    2. click at (1105, 610)", "    3. scroll down 3 at (640, 400)",
                               "    4. click at (880, 455)"]):
            time.sleep(0.4); log(m)
        time.sleep(1.2); return 4
    R.record_route = fake_record
    def mid():
        d = top(); d._start()
        app.after(1300, lambda: shoot(top(), "dlg_record_live"))
        app.after(3200, lambda: (shoot(top(), "dlg_record_done"), top().destroy()))
    app.after(700, mid)
    A.RecordDialog(app, "cb_open_ultra_nightmare", "Start on the home screen. Go to the Demon Lord Ultra-Nightmare page: the one with the Battle button.\nPress F8 once you're there. Don't press Battle.")

@step
def record_switch():
    def mid():
        d = top(); shoot(d, "dlg_switch"); d._start()
        app.after(3200, lambda: (top().destroy(), shoot(app, "tab_accounts_after_switch")))
    app.after(700, mid)
    app.nb.select(app.tabs["accounts"]); app.acc_tree.selection_set("alt1"); app.record_switch()
    print("current account now:", A.load_current_account(P))

@step
def debug_bits():
    def later(): d = top(); shoot(d, "dlg_debug_view"); d.destroy()
    app.after(800, later); app.debug_view(FRAME)
    A.messagebox.askyesno = lambda *a, **k: False
    app.debug_report()
    import zipfile, glob
    z = glob.glob(os.path.join(P.logs, "debug_report_*.zip"))[0]
    print("report:", sorted(zipfile.ZipFile(z).namelist()))
    print(open(os.path.join(P.logs, "debug.log")).read().count("\n"), "debug.log lines")

@step
def cb_capture():
    def later():
        d = top(); c = d.c
        c.event_generate("<ButtonPress-1>", x=int(1100 * d.s), y=int(640 * d.s))
        c.event_generate("<B1-Motion>", x=int(1250 * d.s), y=int(700 * d.s))
        for _ in range(5): d._nudge((1, 0), True)
        shoot(d, "dlg_cb_capture"); d._save()
    app.after(1200, later)
    app.capture_cb_button("cb_btn_battle", "Battle (home screen)", "On the HOME screen: box the Battle button that opens the map.")
    end = time.time() + 3.5
    while time.time() < end: app.update(); time.sleep(0.02)
    print("captured:", os.path.exists(os.path.join(P.templates, "cb_btn_battle.png")), os.path.exists(os.path.join(P.templates, "cb_btn_battle.json")))
    app.nb.select(app.tabs["cb"]); shoot(app, "tab_cb_after")

@step
def button_check_window():
    def later(): d = top(); shoot(d, "dlg_button_check"); d.destroy()
    app.after(800, later)
    app.show_button_check({
        "cb_btn_battle": ("ok", 0.99, "found (0.99)"),
        "cb_btn_clan_boss": ("ok", 0.97, "found (0.97)"),
        "cb_btn_demon_lord": ("missing", 0.43, "not found (best 0.43, needs 0.88): capture it again"),
        "cb_diff_nightmare": ("weak", 0.90, "found, but only just (0.90): capture it again soon"),
        "cb_btn_fight": ("ok", 1.0, "found (1.00)"),
        "cb_btn_start": ("unchecked", 1.0, "only shows up during a fight; last fight 2026-12-07 15:36: 1.00"),
        "cb_results": ("unchecked", 0.0, "only shows up during a fight"),
        "cb_btn_leave": ("unchecked", 0.0, "only shows up during a fight")})

@step
def busy_state():
    def work(): 
        for _ in range(30):
            time.sleep(0.1)
            if A.STOP.is_set(): raise A.Stopped("Stopped by you.")
    app.background("Running everything...", work)
    app.after(600, lambda: shoot(app, "run_busy"))
    app.after(900, app.stop_run)
    end = time.time() + 2.5
    while time.time() < end: app.update(); time.sleep(0.02)
    shoot(app, "run_stopped")

app.after(800, run_steps)
app.mainloop()
