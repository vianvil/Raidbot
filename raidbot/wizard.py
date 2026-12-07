"""Interactive first-time setup / tutorial. Run with: python main.py setup"""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone, timedelta

from . import ui, configgen, catalog, tools, routes
from .configgen import DIFFICULTIES, DIFFICULTY_LABELS, DEFAULT_TARGETS
from .ocr import parse_amount
from .runner import build, make_reader, run_bot, Paths

TASK_NAME = "RaidBot Daily"


class Wizard:
    def __init__(self, root):
        self.p = Paths(root)
        self.cfg, _ = configgen.load(self.p.config)
        self.state_path = os.path.join(root, "state", "setup.json")
        self.state = {}
        if os.path.exists(self.state_path):
            with open(self.state_path, encoding="utf-8") as f:
                self.state = json.load(f)
        self.steps = [
            ("welcome", "Welcome and system check", self.step_welcome),
            ("game", "Game window", self.step_game),
            ("accounts", "Your accounts", self.step_accounts),
            ("cb_opts", "Demon Lord Clan Boss options", self.step_cb),
            ("templates", "Home screen basics (2-3 quick captures)", self.step_templates),
            ("targets", "Teach it what rewards look like (badges, Collect, X)", self.step_targets),
            ("routes", "Show the bot your Clan Boss / account routes (record once)", self.step_routes),
            ("damage", "Clan Boss damage reading", self.step_damage),
            ("test", "Test run", self.step_test),
            ("schedule", "Run automatically every day", self.step_schedule),
        ]

    # ---- persistence ----------------------------------------------------
    def save_cfg(self):
        configgen.save(self.p.config, self.cfg)

    def mark(self, key, value=True):
        self.state[key] = value
        os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(self.state, f, indent=2)

    # ---- status ---------------------------------------------------------
    def uses_cb(self):
        return self.cfg["clan_boss"]["mode"] != "never" and any(a.get("clan_boss") for a in self.cfg["accounts"])

    def missing_templates(self, include_situational=False):
        out = []
        for s in catalog.needed(self.cfg):
            for it in s["items"]:
                if (include_situational or not it["situational"]) and \
                        not os.path.exists(os.path.join(self.p.templates, it["name"] + ".png")):
                    out.append(it["name"])
        return out

    def status(self, key):
        """(done: bool|None, note). None = not needed."""
        if key == "templates":
            m = self.missing_templates()
            return (not m, f"{len(m)} still needed" if m else "all required captured")
        if key == "routes":
            if not self.uses_cb():
                return None, "not needed (Clan Boss off)"
            from . import cbbuttons
            gone = cbbuttons.missing(self.cfg, self.p.templates)
            if not gone:
                return True, "all buttons captured"
            m = [n for n, _, done in self.routes_needed() if not done]
            if not m and self.cfg["clan_boss"].get("method") == "routes":
                return True, "using recorded routes"
            return False, f"{len(gone)} button(s) still to capture"
        if key == "targets":
            if not any(a.get("daily_rewards", True) for a in self.cfg["accounts"]):
                return None, "not needed (daily rewards off)"
            from .runner import make_targets
            lib = make_targets(self.cfg, self.p)
            m = lib.missing()
            counts = ", ".join(f"{lib.count(g)} {g}" for g in ("badge", "collect", "close", "avoid"))
            return (not m, f"still need: {', '.join(m)}" if m else counts)
        if key == "damage":
            if not self.uses_cb():
                return None, "not needed (Clan Boss off)"
            regions = tools.load_regions(self.p.regions)
            miss = tools.missing_digits(make_reader(self.cfg, self.p))
            if "cb_damage_region" not in regions:
                return False, "damage box not marked"
            if miss:
                return False, f"digits still to learn: {' '.join(miss)}"
            return True, "ready"
        if key == "accounts" and self.state.get("accounts"):
            missing = [n for _, n, done in self.switch_needed() if not done]
            if missing:
                return False, f"switch not recorded for: {', '.join(missing)}"
            return True, f"{len(self.cfg['accounts'])} account(s)"
        return bool(self.state.get(key)), ""

    def switch_needed(self):
        """[(route name, account, recorded?)]: with several accounts, each needs a recorded switch."""
        accs = self.cfg["accounts"]
        if len(accs) < 2:
            return []
        return [(routes.switch_name(a["name"]), a["name"], routes.has(self.p.routes, routes.switch_name(a["name"])))
                for a in accs]

    # ---- menu -----------------------------------------------------------
    def run(self):
        ui.header("RaidBot setup")
        if not self.state:
            ui.info("This walks you through everything once: about 15 minutes, mostly playing each\n"
                    "routine once while the bot watches. You can stop at any point, and the wizard\n"
                    "picks up where you left off next time.")
        while True:
            ui.sub("Setup steps")
            nxt = None
            for i, (key, title, _) in enumerate(self.steps, 1):
                done, note = self.status(key)
                icon = ui.OK if done else (f"{ui.DIM}–{ui.X}" if done is None else ui.TODO)
                if done is False and nxt is None:
                    nxt = i
                print(f"  {icon} {i}) {title}" + (f"  {ui.DIM}{note}{ui.X}" if note else ""))
            if nxt is None:
                ui.good("Setup complete! Run the bot with start.bat (or: python main.py run).")
            prompt = f"Step number, Enter = {'step ' + str(nxt) if nxt else 'quit'}, Q = quit"
            raw = input(f"{ui.B}?{ui.X} {prompt}: ").strip().lower()
            if raw == "q" or (not raw and nxt is None):
                return
            idx = (nxt if not raw else int(raw)) if (not raw or raw.isdigit()) else None
            if idx and 1 <= idx <= len(self.steps):
                key, title, fn = self.steps[idx - 1]
                ui.header(f"Step {idx}: {title}")
                try:
                    fn()
                except KeyboardInterrupt:
                    print()
                    ui.warn("Step interrupted. Back to the menu.")

    # ---- steps ----------------------------------------------------------
    def step_welcome(self):
        ui.info("RaidBot plays the game the way you would: it looks at the screen and clicks\n"
                "with your mouse. It can:\n"
                "  • log in to each of your accounts in turn\n"
                "  • collect daily login, playtime, inbox and free Market rewards\n"
                "  • fight the Demon Lord Clan Boss (optional) and stop once you reach the\n"
                "    top-chest damage for your difficulty")
        ui.sub("Before you start")
        ui.warn("Plarium's terms don't allow automation tools, and accounts can be banned for using them.")
        ui.tip("While it runs, the bot uses your real mouse. Don't use the PC at the same time.")
        ui.tip("To stop it instantly: move the mouse to the top-left corner of the screen.")
        ui.sub("System check")
        ok = True
        if os.name != "nt":
            ui.warn("This isn't Windows. The bot only works on Windows.")
            ok = False
        if sys.version_info < (3, 10):
            ui.warn(f"Python {sys.version.split()[0]}: please use 3.10 or newer.")
            ok = False
        else:
            ui.good(f"Python {sys.version.split()[0]}")
        for mod, pkg in [("cv2", "opencv-python"), ("mss", "mss"), ("pyautogui", "pyautogui"), ("pynput", "pynput"),
                         ("yaml", "PyYAML"), ("numpy", "numpy")]:
            try:
                __import__(mod)
                ui.good(pkg)
            except ImportError:
                ui.warn(f"{pkg} missing: run start.bat, or: pip install -r requirements.txt")
                ok = False
        ui.tip("Windows display scaling (125%, 150%...) is handled automatically.")
        if ok:
            self.mark("welcome")
            ui.good("All good.")

    def step_game(self):
        from .window import game_window_titles
        g = self.cfg["game"]
        ui.info("Start Raid: Shadow Legends now (through Plarium Play), in WINDOWED mode,\n"
                "not fullscreen. Change it in the game's settings if needed.")
        ui.pause("Press Enter once the game is open")
        titles = game_window_titles()
        if g["window_title"] in titles:
            ui.good(f"Found the game window: '{g['window_title']}'")
        elif titles:
            g["window_title"] = ui.choose("Which window is the game?", [(t, t) for t in titles], titles[0])
        else:
            ui.warn("The game window wasn't found (folders or browser tabs named Raid don't count).")
            g["window_title"] = ui.ask("Type the game window's exact title", g["window_title"])

        ui.sub("Window size")
        ui.info("The bot keeps the game at one fixed size so buttons always look the same.\n"
                "Choose a size that fits comfortably on your screen.")
        size = ui.choose("Game size", [((1280, 720), "1280 x 720 (recommended)"),
                                       ((1600, 900), "1600 x 900"), ((1920, 1080), "1920 x 1080 (needs a large monitor)")],
                         (g["width"], g["height"]))
        if (g["width"], g["height"]) != size and os.listdir(self.p.templates) and \
                any(f.endswith(".png") for f in os.listdir(self.p.templates)):
            ui.warn("You already captured templates at the old size. They'll need recapturing.")
        g["width"], g["height"] = size
        try:
            win, _ = build(self.cfg, self.p)
            win.prepare()
            ui.good(f"Game window resized to {size[0]}x{size[1]}.")
        except Exception as e:
            ui.warn(f"Couldn't resize the window: {e}")

        ui.sub("Starting the game automatically (optional)")
        default_pp = os.path.expandvars(r"%LOCALAPPDATA%\PlariumPlay\PlariumPlay.exe")
        if os.path.exists(default_pp):
            ui.good(f"Found Plarium Play: {default_pp}")
            suggestion = f'"{default_pp}" --args -gameid=101 -tray-start'
        else:
            suggestion = ""
        ui.tip("For scheduled runs the bot can start the game itself. The easiest way is to right-click\n"
               "  your Raid desktop shortcut → Properties and copy the 'Target' field.")
        if ui.yes_no("Let the bot start the game when it isn't running?", bool(suggestion)):
            g["launch_command"] = ui.ask("Launch command", g.get("launch_command") or suggestion)
        else:
            g["launch_command"] = ""
        g["close_when_done"] = ui.yes_no("Close the game when the bot finishes?", g.get("close_when_done", False))
        self.save_cfg()
        self.mark("game")

    def step_accounts(self):
        accs = []
        ui.info("Add each account the bot should handle, starting with the one the game is\n"
                "logged in to right now.")
        old = {a["name"]: a for a in self.cfg["accounts"]}
        n = int(ui.ask("How many accounts?", str(max(1, len(self.cfg["accounts"]))),
                       lambda v: None if v.isdigit() and 1 <= int(v) <= 20 else "Enter 1-20"))
        for i in range(n):
            prev = list(old.values())[i] if i < len(old) else {}
            ui.sub(f"Account {i + 1} of {n}" + ("  (the one logged in now)" if i == 0 else ""))
            name = ui.ask("Short name (e.g. main, alt1)", prev.get("name", "main" if i == 0 else f"alt{i}"),
                          lambda v: None if v and " " not in v and v not in [a["name"] for a in accs]
                          else "One word, unique")
            acc = {"name": name}
            acc["daily_rewards"] = ui.yes_no("Collect daily rewards on this account?", prev.get("daily_rewards", True))
            acc["clan_boss"] = ui.yes_no("Fight the Demon Lord Clan Boss on this account?", prev.get("clan_boss", True))
            if acc["clan_boss"]:
                acc["cb_difficulty"] = ui.choose(
                    "Which difficulty?", [(d, DIFFICULTY_LABELS[d]) for d in DIFFICULTIES],
                    prev.get("cb_difficulty", "nightmare"))
                default_t = DEFAULT_TARGETS.get(acc["cb_difficulty"], "")
                ui.tip(f"Top chest threshold for {DIFFICULTY_LABELS[acc['cb_difficulty']]}: "
                       f"{default_t or 'not preset'}. The bot stops once your damage is above it.")
                t = ui.ask("Stop above how much damage? (e.g. 40M, 0 = no limit, fight until out of keys)",
                           prev.get("cb_target") or default_t or "0",
                           lambda v: None if _amount_ok(v) else "Like 40M or 72.5M, or 0")
                if t != default_t:
                    acc["cb_target"] = t
            else:
                acc["cb_difficulty"] = prev.get("cb_difficulty", "nightmare")
            if prev.get("extra_tasks"):
                acc["extra_tasks"] = prev["extra_tasks"]
            accs.append(acc)
        self.cfg["accounts"] = accs
        self.cfg["start_account"] = accs[0]["name"]
        from .runner import save_current_account
        save_current_account(self.p, accs[0]["name"])
        if any(a.get("clan_boss") for a in accs):
            ui.tip("Set up and SAVE your Clan Boss team on each account by hand once. The bot\n"
                   "  presses Start with whatever team the game remembers.")
        if len(accs) > 1:
            ui.tip("Add each account to Plarium Play (logged in), then record how to switch to each\n"
                   "  one in the routes step. No logins are saved by RaidBot.")
        self.save_cfg()
        self.mark("accounts")
        ui.good("Accounts saved.")

    def step_cb(self):
        cb = self.cfg["clan_boss"]
        ui.info("Choose when the bot fights the Demon Lord. Accounts set to 'no' in the\n"
                "previous step never fight it, whatever you pick here.")
        cb["mode"] = ui.choose("Run the Demon Lord Clan Boss...", [
            ("always", "Every run"),
            ("ask", "Ask me at the start of each run"),
            ("never", "Never (rewards only)"),
        ], cb["mode"])
        if cb["mode"] == "ask":
            cb["ask_timeout"] = int(ui.ask("Seconds to wait for an answer", cb["ask_timeout"],
                                           lambda v: None if v.isdigit() else "A number"))
            cb["unattended_default"] = ui.yes_no(
                "If nobody answers (e.g. scheduled runs), fight anyway?", cb["unattended_default"])
        ui.tip("You can always override for one run: start.bat run --clan-boss yes|no")
        self.save_cfg()
        self.mark("cb_opts")

    def step_templates(self):
        win, vis = build(self.cfg, self.p)
        ui.info("A couple of single captures so the bot can always find its way home.\n"
                "Everything else is recorded in the next step. For each one:\n"
                "  1. Open the right screen in the game\n"
                "  2. Come back here and press Enter (or T to capture in 5 seconds)\n"
                "  3. A screenshot opens: drag a TIGHT box around it and press Enter\n"
                "Tips: crop text or icons, and leave out glows, timers and numbers that change.\n"
                "      After each capture, click back into this window.")
        sections = catalog.needed(self.cfg)
        menu = [(s["id"], f"{s['title']}  ({self._count(s)})") for s in sections] + \
               [("missing", "Only the ones still missing"), ("back", "Back")]
        while True:
            sel = ui.choose("Which group?", menu, "missing" if self.missing_templates(True) else "back")
            if sel == "back":
                break
            groups = sections if sel == "missing" else [s for s in sections if s["id"] == sel]
            for s in groups:
                items = [it for it in s["items"]
                         if sel != "missing" or not vis.has(it["name"])]
                if not items:
                    continue
                ui.sub(s["title"])
                ui.info(s["goto"])
                if not self._capture_items(win, vis, items):
                    break
            if not self.missing_templates():
                ui.good("All required buttons captured.")
                self.mark("templates")

    def _count(self, s):
        have = sum(os.path.exists(os.path.join(self.p.templates, it["name"] + ".png")) for it in s["items"])
        return f"{have}/{len(s['items'])}"

    def _capture_items(self, win, vis, items):
        for i, it in enumerate(items, 1):
            name, exists = it["name"], vis.has(it["name"])
            print(f"\n  {ui.B}[{i}/{len(items)}] {name}{ui.X}" +
                  (f" {ui.DIM}(optional, only shows sometimes){ui.X}" if it["situational"] else "") +
                  (f" {ui.G}(captured){ui.X}" if exists else ""))
            print(f"  {it['what']}")
            while True:
                opts = "Enter=keep, R=recapture" if exists else "Enter=capture, T=capture in 5s"
                raw = input(f"  {ui.B}?{ui.X} {opts}, S=skip, Q=stop: ").strip().lower()
                if raw == "q":
                    return False
                if raw == "s" or (exists and raw == ""):
                    break
                delay = 5 if raw == "t" else 0
                if exists and raw not in ("r", "t"):
                    continue
                if delay:
                    print("  Switch to the game. Capturing in 5 seconds...")
                try:
                    frame = tools.grab_live(win, vis, delay)
                except Exception as e:
                    ui.warn(f"Couldn't capture the game: {e}")
                    break
                box = tools.select_box(frame, f"{name}: drag a box, Enter to save, C to cancel")
                if not box:
                    ui.warn("Cancelled.")
                    continue
                tools.save_template(self.p.templates, name, frame, box)
                vis.forget(name)
                if box[2] < 12 or box[3] < 8:
                    ui.warn("That's very small. A slightly bigger box matches more reliably.")
                ui.good(f"Saved {name} ({box[2]}x{box[3]})")
                break
        return True

    # ---- reward targets -------------------------------------------------------
    def step_targets(self):
        from .runner import make_targets
        from .targets import GROUPS
        lib = make_targets(self.cfg, self.p)
        win, vis = build(self.cfg, self.p)
        ui.info("Rewards move around with every event, so the bot doesn't follow a fixed path.\n"
                "It opens anything with a notification badge, presses every Collect-type button\n"
                "it can see, wherever it is, then closes the window. If there's nothing, it does nothing.\n\n"
                "Teach it what those look like. A few samples of each kind is ideal, since events use\n"
                "different buttons. You can add more any time: main menu → 'Teach a new button'.")
        ui.tip("Use 'Show me what you see' to check: green = it will press, grey = it will skip.")
        while True:
            menu = [(g, f"{GROUPS[g][0]}  ({lib.count(g)} taught)" + ("  optional" if g == "avoid" else ""))
                    for g in GROUPS]
            menu += [("scan", "Show me what you see right now"), ("back", "Back")]
            nxt = next((g for g in ("badge", "collect", "close") if not lib.count(g)), "scan")
            sel = ui.choose("What next?", menu, nxt)
            if sel == "back":
                break
            if sel == "scan":
                self.scan(win, vis, lib)
            else:
                self._teach_group(win, vis, lib, sel)
        if not lib.missing():
            self.mark("targets")

    def _teach_group(self, win, vis, lib, group):
        from .targets import GROUPS
        ui.sub(GROUPS[group][0])
        ui.info(GROUPS[group][1])
        ui.tip("Open a screen where one is showing. Box it TIGHTLY, just the word or icon.\n"
               "  Each new look (different colour or event style) is worth its own sample.")
        while True:
            raw = input(f"  {ui.B}?{ui.X} Enter = capture, T = capture in 5s, D = done: ").strip().lower()
            if raw == "d":
                return
            try:
                frame = tools.grab_live(win, vis, 5 if raw == "t" else 0)
            except Exception as e:
                ui.warn(f"Couldn't capture the game: {e}")
                return
            box = tools.select_box(frame, f"{GROUPS[group][0]}: drag a box, Enter to save, C to cancel")
            if not box:
                ui.warn("Cancelled.")
                continue
            x, y, w, h = box
            lib.add(group, frame[y:y + h, x:x + w])
            if w < 12 or h < 8:
                ui.warn("That's very small. A slightly bigger box matches more reliably.")
            ui.good(f"Saved. It now finds {len(lib.find(group, frame))} on this screen.")

    def scan(self, win=None, vis=None, lib=None, image=None):
        """Box everything the bot recognises on the current screen (or an image file)."""
        import cv2
        from .runner import make_targets
        from .targets import draw_scan
        lib = lib or make_targets(self.cfg, self.p)
        if image is not None:
            frame = image
        else:
            if win is None:
                win, vis = build(self.cfg, self.p)
            frame = tools.grab_live(win, vis)
        found = lib.scan(frame)
        ui.info(f"  {ui.G}{len(found['press'])} to press{ui.X}, {len(found['skipped'])} skipped, "
                f"{len(found['badge'])} badge(s), {len(found['close'])} close button(s), "
                f"{len(found['avoid'])} 'avoid' sign(s)")
        for h, why in found["skipped"]:
            ui.info(f"    skipped {h.name} at ({h.x}, {h.y}): {why}")
        cv2.imshow("What RaidBot sees (any key to close)", draw_scan(frame, found))
        cv2.waitKey(0)
        cv2.destroyAllWindows()
        cv2.waitKey(1)

    # ---- routes ------------------------------------------------------------
    def cb_diffs(self):
        used = {a.get("cb_difficulty", "nightmare") for a in self.cfg["accounts"] if a.get("clan_boss")}
        return [d for d in DIFFICULTIES if d in used]

    def routes_needed(self):
        """[(menu key, title, recorded?)] for everything this setup uses."""
        R, out = self.p.routes, []
        if self.uses_cb():
            for d in self.cb_diffs():
                out.append((f"cb_open_{d}", routes.title(f"cb_open_{d}"), routes.has(R, f"cb_open_{d}")))
            out.append(("cb_fight", "Demon Lord: one fight (Battle, Start, results screen, back)",
                        routes.has(R, "cb_fight") and routes.has(R, "cb_return") and
                        os.path.exists(os.path.join(self.p.templates, "cb_results.png"))))
        return out

    def _record(self, win, name, how, screen=False):
        from .recorder import record_route
        from .window import focus_console
        ui.sub(f"Recording: {routes.title(name)}")
        ui.info(how)
        ui.pause("Press Enter to start recording" + ("" if screen else ". The game comes to the front"))
        try:
            n = record_route(win, self.p.routes, name, screen=screen,
                             snap_size=self.cfg["settings"].get("snapshot_size", (90, 60)), log=print)
        finally:
            focus_console()
        if n:
            ui.good(f"Saved {n} steps.")
        else:
            ui.warn("Nothing was recorded, so nothing was saved.")
        return n

    def step_routes(self):
        win, vis = build(self.cfg, self.p)
        ui.info("You'll play each routine once while the bot watches. While recording:\n"
                "  • click, drag and scroll in the game as you normally would: each one is saved\n"
                "  • wait for each screen to finish loading before you click\n"
                "  • F9 undoes the last step if you misclick, F8 stops the recording\n"
                "Clicks outside the game window are ignored. Recording again replaces the old one.")
        while True:
            todo = self.routes_needed() + [(k, f"Switch to {n} (in Plarium Play)", d)
                                           for k, n, d in self.switch_needed()]
            menu = [(k, f"{t}" + (f"  {ui.G}(recorded){ui.X}" if done else "")) for k, t, done in todo]
            nxt = next((k for k, _, done in todo if not done), "back")
            sel = ui.choose("Which one?", menu + [("back", "Back")], nxt)
            if sel == "back":
                break
            if sel.startswith("cb_open_"):
                self._record(win, sel,
                             f"Start on the home screen. Go to the Demon Lord "
                             f"{DIFFICULTY_LABELS[sel[8:]]} page: the one with the Battle button.\n"
                             "Press F8 once you're there. Don't press Battle.")
            elif sel == "cb_fight":
                self._record_fight(win, vis)
            elif sel.startswith("switch_"):
                self._record_switch(win, sel[7:])
        if not [k for k, _, done in self.routes_needed() if not done]:
            ui.good("All routes recorded.")
            self.mark("routes")

    def _record_fight(self, win, vis):
        ui.tip("Set up and SAVE your Clan Boss team, and turn Auto on, before this.")
        if not self._record(win, "cb_fight",
                            "Start on the Demon Lord page with the Battle button.\n"
                            "Press Battle, then Start, and press F8 right after clicking Start."):
            return
        ui.info("\nLet the fight play out and stay on the results screen when it ends.")
        ui.pause("Press Enter once you're on the results screen")
        frame = tools.grab_live(win, vis)
        ui.info("Drag a box around something that's ALWAYS on the results screen, like its title.\n"
                "Not the damage number.")
        box = tools.select_box(frame, "Results screen marker: drag a box, Enter to save")
        if box:
            tools.save_template(self.p.templates, "cb_results", frame, box)
            vis.forget("cb_results")
            ui.good("Saved the results-screen marker.")
        if self.status("damage")[0] is False and ui.yes_no("Set up damage reading now, while you're here?", True):
            self.step_damage()
        self._record(win, "cb_return",
                     "Now from the results screen, click back to the Demon Lord page with the Battle\n"
                     "button, then press F8.")

    def _record_switch(self, win, account):
        from .runner import save_current_account
        if self._record(win, routes.switch_name(account), routes.switch_how(account), screen=True):
            save_current_account(self.p, account)

    def step_damage(self):
        if not self.uses_cb():
            ui.info("Clan Boss is off, so damage reading isn't needed. Skipping.")
            return
        win, vis = build(self.cfg, self.p)
        reader = make_reader(self.cfg, self.p)
        ui.info("The bot reads your damage from the Clan Boss results screen after each fight\n"
                "and adds it up, so it can stop at the top chest.\n\n"
                "Fight the Demon Lord once by hand and STAY on the results screen.")
        while True:
            if not ui.yes_no("Are you on a Clan Boss results screen now?", True):
                ui.info("No problem. Come back to this step after your next fight.")
                return
            frame = tools.grab_live(win, vis)
            regions = tools.load_regions(self.p.regions)
            if "cb_damage_region" not in regions or ui.yes_no("Re-mark the damage box?", False):
                ui.info("Drag a box around the damage NUMBER only, not the label, with a little\n"
                        "margin so longer numbers still fit.")
                box = tools.select_box(frame, "Damage number: drag a box, Enter to save")
                if not box:
                    ui.warn("Cancelled.")
                    return
                tools.save_region(self.p.regions, "cb_damage_region", box)
                regions["cb_damage_region"] = list(box)
                ui.good("Damage box saved.")
            x, y, w, h = regions["cb_damage_region"]
            crop = frame[y:y + h, x:x + w]
            ui.info("A zoomed view will highlight each character it doesn't know yet.\n"
                    "Press that character's key (0-9, M, K). Click the zoomed window first so it gets your keypresses.")
            n = tools.teach(reader, crop, log=print)
            text, value = tools.read_preview(reader, crop)
            ui.info(f"  It reads: {ui.B}{text}{ui.X} → {tools.describe_value(value)}")
            if value is None or not ui.yes_no("Is that the damage shown in the game?", True):
                ui.info("Let's go through every character again.")
                tools.teach(reader, crop, ask_all=True, log=print)
                text, value = tools.read_preview(reader, crop)
                ui.info(f"  Now it reads: {ui.B}{text}{ui.X} → {tools.describe_value(value)}")
                if value is None:
                    if ui.yes_no("Still wrong. Flip the text-colour setting (ocr.invert) and retry?", True):
                        self.cfg["ocr"]["invert"] = not self.cfg["ocr"]["invert"]
                        self.save_cfg()
                        reader = make_reader(self.cfg, self.p)
                    continue
            miss = tools.missing_digits(reader)
            if not miss:
                ui.good("All digits 0-9 learned. Damage reading is ready.")
                self.mark("damage")
                return
            ui.info(f"Digits it hasn't seen yet: {' '.join(miss)}. They'll show up in other fights.")
            if not ui.yes_no("Teach from another results screen now?", False):
                ui.tip("Come back to this step after your next fight. Until all digits are known,\n"
                       "  the bot will stop the Clan Boss safely if it meets an unknown digit.")
                return

    def step_test(self):
        ui.info("Let's check it works while you watch. Keep your hands off the mouse.\n"
                "Abort any time by moving the mouse to the top-left corner of the screen.")
        win, vis = build(self.cfg, self.p)
        while True:
            choice = ui.choose("What to test?", [
                ("home", "Can it find the home screen? (safe, no clicks unless popups are open)"),
                ("daily", "Sweep up daily rewards on the current account"),
                ("scan", "Show what it recognises on screen right now"),
                ("cb", "Fight the Demon Lord ONCE (uses a key)"),
                ("route", "Replay one recorded route"),
                ("done", "Done testing"),
            ], "home")
            if choice == "done":
                self.mark("test")
                return
            try:
                if choice == "scan":
                    self.scan(win, vis)
                    continue
                if choice == "route":
                    from .runner import play_route
                    have = [n for n in routes.names(self.p.routes) if n != "account_switch"]   # old style
                    if not have:
                        ui.warn("No routes recorded yet (step 7).")
                        continue
                    name = ui.choose("Which route? Start on the screen it starts from.",
                                     [(n, routes.title(n)) for n in have])
                    play_route(self.cfg, self.p, name)
                    ui.good("Route finished.")
                    continue
                if choice == "home":
                    win.prepare()
                    pos = vis.find(self.cfg["settings"]["home_marker"])
                    _, _, score = vis.match(self.cfg["settings"]["home_marker"])
                    if pos:
                        ui.good(f"Home screen recognised (match {score:.2f}).")
                    else:
                        ui.warn(f"Home screen NOT recognised (best match {score:.2f}). Make sure you're on\n"
                                "     the home screen, then recapture home_marker in step 5.")
                elif choice == "daily":
                    run_bot(self.cfg, self.p, account=self.cfg["start_account"], task="daily_rewards")
                elif choice == "cb":
                    if not self.uses_cb():
                        ui.warn("Clan Boss is turned off in your settings.")
                        continue
                    run_bot(self.cfg, self.p, account=self.cfg["start_account"], task="clan_boss", max_battles=1)
            except Exception as e:
                ui.warn(f"Test stopped: {e}")
                ui.tip("Screenshots of failed steps are saved in the logs folder. If a route went\n"
                       "  wrong, re-record it in step 7, or teach a missing button in step 6.")

    def step_schedule(self):
        reset_local = (datetime.now(timezone.utc).replace(hour=10, minute=20, second=0, microsecond=0)
                       ).astimezone()
        ui.info("Windows Task Scheduler can start the bot every day. Pick a time after the\n"
                f"daily Clan Boss reset (10:00 UTC = {reset_local - timedelta(minutes=20):%H:%M} your time),\n"
                "when you're logged in but not using the PC.")
        ui.tip("The PC must be on and logged in; the bot needs your desktop to click on.")
        if not ui.yes_no("Create a daily scheduled task?", True):
            if self._task_exists() and ui.yes_no("Remove the existing scheduled task?", False):
                subprocess.run(["schtasks", "/Delete", "/F", "/TN", TASK_NAME])
            self.mark("schedule")
            return
        t = ui.ask("Time (24h HH:MM)", f"{reset_local:%H:%M}",
                   lambda v: None if _time_ok(v) else "Like 04:30 or 21:15")
        bat = os.path.join(self.p.root, "run_daily.bat")
        r = subprocess.run(["schtasks", "/Create", "/F", "/SC", "DAILY", "/TN", TASK_NAME,
                            "/TR", f'"{bat}"', "/ST", t, "/IT"], capture_output=True, text=True)
        if r.returncode == 0:
            ui.good(f"Scheduled '{TASK_NAME}' daily at {t}.")
            if not self.cfg["game"].get("launch_command"):
                ui.warn("No launch command is set, so the game must already be open at that time.\n"
                        "     Set one in step 2 to have the bot start it.")
            self.mark("schedule")
        else:
            ui.warn("Couldn't create the task: " + (r.stderr or r.stdout).strip())

    def _task_exists(self):
        try:
            return subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME],
                                  capture_output=True).returncode == 0
        except Exception:
            return False


def _amount_ok(v):
    try:
        parse_amount(v)
        return True
    except ValueError:
        return False


def _time_ok(v):
    try:
        datetime.strptime(v, "%H:%M")
        return True
    except ValueError:
        return False


def needs_setup(root):
    return not os.path.exists(os.path.join(root, "config.yaml")) or \
        not os.path.exists(os.path.join(root, "templates", "home_marker.png"))
