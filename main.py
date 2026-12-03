"""RaidBot: daily rewards + Demon Lord Clan Boss for Raid: Shadow Legends.

Double-click start.bat for the menu, or use commands:
  python main.py                         menu (opens setup on first run)
  python main.py setup                   setup wizard / tutorial
  python main.py run                     all accounts
      --account NAME                     one account
      --task daily_rewards|clan_boss     one routine
      --clan-boss yes|no                 override the Clan Boss setting for this run
      --unattended                       don't ask questions (scheduled runs)
  python main.py teach                   teach reward buttons (badges, Collect, X, avoid)
  python main.py scan [--image FILE]     show what it recognises on screen
  python main.py record ROUTE            (re)record one route, e.g. daily_rewards, cb_fight
  python main.py play ROUTE              replay one route to check it
  python main.py routes                  list recorded routes
  python main.py capture NAME            (re)capture one button template
  python main.py test NAME               how well a template matches right now
  python main.py screenshot              save a game screenshot to logs/
  python main.py region | teach-digits | read-damage   [--image FILE]   damage reading tools
  python main.py tally show | set ACCOUNT DIFFICULTY 25M | reset ACCOUNT DIFFICULTY
"""
import argparse
import logging
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from raidbot import ui, configgen, tools                      # noqa: E402
from raidbot.ocr import parse_amount, fmt_amount               # noqa: E402
from raidbot.runner import Paths, build, make_reader, make_tally, run_bot   # noqa: E402

P = Paths(HERE)


def setup_logging(verbose=False):
    os.makedirs(P.logs, exist_ok=True)
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        handlers=[logging.StreamHandler(sys.stdout),
                  logging.FileHandler(os.path.join(P.logs, "raidbot.log"), encoding="utf-8")])


def frame_from(cfg, image=None):
    import cv2
    if image:
        img = cv2.imread(image)
        if img is None:
            sys.exit(f"Can't open {image}")
        return img
    win, vis = build(cfg, P)
    return tools.grab_live(win, vis)


def damage_crop(cfg, frame, name):
    regions = tools.load_regions(P.regions)
    if name not in regions:
        sys.exit(f"Region '{name}' not set. Run: python main.py region {name}")
    x, y, w, h = regions[name]
    return frame[y:y + h, x:x + w]


# ---- commands --------------------------------------------------------------
def cmd_run(a, cfg):
    cb = {"yes": True, "no": False}.get(a.clan_boss) if a.clan_boss else None
    run_bot(cfg, P, account=a.account, task=a.task, clan_boss=cb, unattended=a.unattended)


def cmd_setup(a, cfg):
    from raidbot.wizard import Wizard
    Wizard(HERE).run()


def cmd_teach_buttons(a, cfg):
    from raidbot.wizard import Wizard
    Wizard(HERE).step_targets()


def cmd_scan(a, cfg):
    from raidbot.wizard import Wizard
    import cv2
    img = cv2.imread(a.image) if a.image else None
    if a.image and img is None:
        sys.exit(f"Can't open {a.image}")
    Wizard(HERE).scan(image=img)


def cmd_record(a, cfg):
    from raidbot import routes
    from raidbot.recorder import record_route
    if not routes.valid_name(a.name):
        sys.exit(f"Unknown route {a.name!r}. Routes: daily_rewards, cb_open_<difficulty>, "
                 "cb_fight, cb_return, switch_<account>")
    win, _ = build(cfg, P)
    print(f"Recording {routes.title(a.name)}. Start from the screen this route starts on.")
    n = record_route(win, P.routes, a.name, screen=a.name.startswith("switch_"),
                     snap_size=cfg["settings"].get("snapshot_size", (90, 60)))
    print(f"Saved {n} steps." if n else "Nothing recorded.")


def cmd_play(a, cfg):
    from raidbot.runner import play_route
    play_route(cfg, P, a.name)
    print("Done.")


def cmd_routes(a, cfg):
    from raidbot import routes
    names = routes.names(P.routes)
    if not names:
        print("No routes recorded yet. Run: python main.py setup")
    for n in names:
        r = routes.load(P.routes, n)
        print(f"  {n:<26} {len(r.steps):>3} steps   {routes.title(n)}")


def cmd_capture(a, cfg):
    win, vis = build(cfg, P)
    frame = tools.grab_live(win, vis)
    box = tools.select_box(frame, f"{a.name}: drag a box, Enter to save, C to cancel")
    if box:
        print("Saved", tools.save_template(P.templates, a.name, frame, box))


def cmd_test(a, cfg):
    import cv2
    win, vis = build(cfg, P)
    frame = tools.grab_live(win, vis)
    x, y, score = vis.match(a.name, frame)
    if x is None:
        sys.exit(f"Template '{a.name}' not captured.")
    th = cfg["settings"]["match_threshold"]
    print(f"{a.name}: score {score:.3f} (needs {th}) -> {'FOUND' if score >= th else 'not found'}")
    h, w = vis.template(a.name).shape[:2]
    cv2.rectangle(frame, (x - w // 2, y - h // 2), (x + w // 2, y + h // 2),
                  (0, 255, 0) if score >= th else (0, 0, 255), 2)
    cv2.imshow("Best match (any key to close)", frame)
    cv2.waitKey(0)
    cv2.destroyAllWindows()


def cmd_screenshot(a, cfg):
    import cv2
    path = os.path.join(P.logs, f"screen_{time.strftime('%Y%m%d_%H%M%S')}.png")
    cv2.imwrite(path, frame_from(cfg))
    print("Saved", path)


def cmd_region(a, cfg):
    frame = frame_from(cfg, a.image)
    box = tools.select_box(frame, "Damage number: drag a box, Enter to save")
    if box:
        tools.save_region(P.regions, a.name, box)
        print(f"Saved {a.name} = {list(box)}")


def cmd_teach(a, cfg):
    reader = make_reader(cfg, P)
    n = tools.teach(reader, damage_crop(cfg, frame_from(cfg, a.image), a.name), ask_all=a.all)
    miss = tools.missing_digits(reader)
    print(f"Learned {n}. " + (f"Still unseen digits: {' '.join(miss)}" if miss else "All digits known."))


def cmd_read(a, cfg):
    reader = make_reader(cfg, P)
    text, value = tools.read_preview(reader, damage_crop(cfg, frame_from(cfg, a.image), a.name))
    print(f"Read {text!r} -> {tools.describe_value(value)}" +
          ("" if value is not None else "  ('?' = unknown character: run teach-digits)"))


def cmd_tally(a, cfg):
    t = make_tally(cfg, P)
    if a.action == "show":
        print(f"Clan Boss day (resets {cfg['clan_boss']['reset_utc_hour']:02d}:00 UTC): {t.period()}")
        for acc in cfg["accounts"]:
            if not acc.get("clan_boss"):
                print(f"  {acc['name']:<28} Clan Boss off")
                continue
            key = f"{acc['name']}:{acc.get('cb_difficulty')}"
            target = configgen.account_target(cfg, acc)
            dmg = t.get(key)
            done = target and dmg > parse_amount(target)
            print(f"  {key:<28} {fmt_amount(dmg):>9} / {target or 'no limit':<8} "
                  f"{t.battles(key)} battle(s){'  ✔ top chest' if done else ''}")
        return
    if not a.account or not a.difficulty:
        sys.exit("Usage: python main.py tally set|reset ACCOUNT DIFFICULTY [AMOUNT]")
    key = f"{a.account}:{a.difficulty}"
    t.set(key, parse_amount(a.amount) if a.action == "set" and a.amount else 0)
    print(f"{key} = {fmt_amount(t.get(key))}")


# ---- menu ------------------------------------------------------------------
def menu(cfg):
    from raidbot.wizard import Wizard, needs_setup
    if needs_setup(HERE):
        ui.header("Welcome to RaidBot")
        ui.info("It looks like this is your first time. The setup wizard will walk you through everything.")
        if ui.yes_no("Start setup now?", True):
            Wizard(HERE).run()
        cfg, _ = configgen.load(P.config)
    while True:
        cb = cfg["clan_boss"]["mode"]
        ui.header("RaidBot")
        ui.info(f"  Accounts: {', '.join(a['name'] for a in cfg['accounts'])}"
                f"   |   Demon Lord Clan Boss: {cb}")
        choice = ui.choose("What would you like to do?", [
            ("run", "Run now (all accounts)"),
            ("run_cb", "Run now: rewards + Clan Boss"),
            ("run_nocb", "Run now: rewards only, skip Clan Boss"),
            ("one", "Run one account"),
            ("tally", "Show today's Clan Boss damage"),
            ("teach", "Teach a new button (a new Collect, X or badge style)"),
            ("scan", "Show what the bot recognises on screen"),
            ("setup", "Setup wizard / tutorial"),
            ("quit", "Quit"),
        ], "run")
        try:
            if choice == "quit":
                return
            if choice == "setup":
                Wizard(HERE).run()
                cfg, _ = configgen.load(P.config)
            elif choice == "teach":
                Wizard(HERE).step_targets()
            elif choice == "scan":
                Wizard(HERE).scan()
            elif choice == "tally":
                cmd_tally(argparse.Namespace(action="show", account=None, difficulty=None, amount=None), cfg)
            elif choice in ("run", "run_cb", "run_nocb"):
                ui.tip("Hands off the mouse. Move it to the top-left corner to stop.")
                run_bot(cfg, P, clan_boss={"run_cb": True, "run_nocb": False}.get(choice))
            elif choice == "one":
                name = ui.choose("Which account?", [(a["name"], a["name"]) for a in cfg["accounts"]])
                ui.tip("Hands off the mouse. Move it to the top-left corner to stop.")
                run_bot(cfg, P, account=name)
        except KeyboardInterrupt:
            print()
            ui.warn("Stopped.")
        except Exception as e:   # pyautogui.FailSafeException lands here too
            ui.warn(f"Stopped: {e}")
        ui.pause("Press Enter to return to the menu")


def main():
    if os.name != "nt":
        sys.exit("RaidBot runs on Windows.")
    from raidbot.window import make_dpi_aware
    make_dpi_aware()
    for d in (P.templates, P.targets, P.routes, P.glyphs, P.logs):
        os.makedirs(d, exist_ok=True)

    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd")
    r = sub.add_parser("run")
    r.add_argument("--account")
    r.add_argument("--task")
    r.add_argument("--clan-boss", choices=["yes", "no"])
    r.add_argument("--unattended", action="store_true")
    sub.add_parser("setup")
    for name in ("capture", "test", "record", "play"):
        sub.add_parser(name).add_argument("name")
    sub.add_parser("screenshot")
    sub.add_parser("routes")
    sub.add_parser("teach")
    sub.add_parser("scan").add_argument("--image")
    for name in ("region", "teach-digits", "read-damage"):
        sp = sub.add_parser(name)
        sp.add_argument("name", nargs="?", default="cb_damage_region")
        sp.add_argument("--image")
        if name == "teach-digits":
            sp.add_argument("--all", action="store_true")
    t = sub.add_parser("tally")
    t.add_argument("action", choices=["show", "set", "reset"])
    t.add_argument("account", nargs="?")
    t.add_argument("difficulty", nargs="?")
    t.add_argument("amount", nargs="?")
    a = p.parse_args()

    cfg, existed = configgen.load(P.config)
    if not existed:
        configgen.save(P.config, cfg)
    setup_logging(a.verbose)
    if not a.cmd:
        return menu(cfg)
    {"run": cmd_run, "setup": cmd_setup, "capture": cmd_capture, "test": cmd_test,
     "screenshot": cmd_screenshot, "region": cmd_region,
     "teach-digits": cmd_teach, "read-damage": cmd_read, "tally": cmd_tally,
     "record": cmd_record, "teach": cmd_teach_buttons, "scan": cmd_scan, "play": cmd_play, "routes": cmd_routes}[a.cmd](a, cfg)


if __name__ == "__main__":
    main()
