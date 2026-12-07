"""The routines: account switching, daily rewards, Demon Lord Clan Boss, and the run loop.

Navigation is done by replaying the routes you recorded (see recorder.py). Before each
step the bot waits for that step's snapshot to appear, then clicks where it found it.
"""
import logging
import json
import os
import time

from . import configgen, routes, tools, ui
from .ocr import GlyphReader, parse_amount, fmt_amount
from .tally import Tally
from .targets import TargetLibrary, centre, near
from .vision import Vision, Stopped
from .window import GameWindow

log = logging.getLogger("raidbot")
SERVICE = "RaidBot"
TASKS = ("daily_rewards", "clan_boss")


class Paths:
    def __init__(self, root):
        j = os.path.join
        self.root = root
        self.config = j(root, "config.yaml")
        self.templates = j(root, "templates")
        self.targets = j(self.templates, "targets")
        self.routes = j(root, "recordings")
        self.glyphs = j(root, "glyphs")
        self.logs = j(root, "logs")
        self.state = j(root, "state")
        self.regions = j(self.state, "regions.json")
        self.tally = j(self.state, "tally.json")
        self.current = j(self.state, "current_account.txt")
        self.health = j(self.state, "button_health.json")


# ---- small helpers used by main.py and the wizard -------------------------
def forget_saved_logins(names):
    """Delete passwords that older RaidBot versions kept in Windows Credential Manager."""
    try:
        import keyring
    except ImportError:
        return 0
    n = 0
    for name in names:
        try:
            if keyring.get_password(SERVICE, name):
                keyring.delete_password(SERVICE, name)
                n += 1
        except Exception:
            pass
    return n


class ScreenWin:
    """Stands in for the game window when a route works across the whole desktop."""
    def client_rect(self):
        from .recorder import screen_rect
        return screen_rect()


def save_current_account(P, name):
    os.makedirs(P.state, exist_ok=True)
    with open(P.current, "w", encoding="utf-8") as f:
        f.write(name or "")


def load_current_account(P):
    try:
        with open(P.current, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return None


def build(cfg, P):
    g = cfg["game"]
    win = GameWindow(g["window_title"], g["width"], g["height"],
                     g.get("launch_command", ""), g.get("launch_wait", 180))
    return win, Vision(P.templates, win, cfg["settings"]["match_threshold"])


def make_reader(cfg, P):
    return GlyphReader(P.glyphs, invert=cfg["ocr"]["invert"], min_similarity=cfg["ocr"]["min_similarity"])


def make_tally(cfg, P):
    return Tally(P.tally, cfg["clan_boss"]["reset_utc_hour"])


def make_targets(cfg, P):
    r = cfg["rewards"]
    return TargetLibrary(P.targets, r.get("threshold", 0.82), r.get("scales", (0.9, 1.0, 1.1)))


class StepFailed(Exception):
    pass


class ButtonMissing(StepFailed):
    """A captured button never showed up on screen."""
    def __init__(self, name, msg):
        super().__init__(msg)
        self.name = name


class RouteMiss(StepFailed):
    """A route step's snapshot never showed up. `index` is the 0-based step."""
    def __init__(self, route, index, msg):
        super().__init__(msg)
        self.route, self.index = route, index


# ---- the bot ----------------------------------------------------------------
class Bot:
    def __init__(self, cfg, P, win, vis):
        self.cfg, self.P, self.win, self.vis = cfg, P, win, vis
        s = cfg["settings"]
        self.pause = float(s.get("click_pause", 1.0))
        self.timeout = float(s.get("step_timeout", 20))
        self.soft_timeout = float(s.get("optional_step_timeout", 4))
        self.route_threshold = float(s.get("route_threshold", 0.80))
        self.switch_timeout = float(s.get("switch_step_timeout", 60))
        self.button_threshold = float(s.get("button_threshold", 0.88))
        self.seen = {}           # button -> (found?, score), for the button check and button_health.json
        self.home = s["home_marker"]
        self.reader = make_reader(cfg, P)
        self.tally = make_tally(cfg, P)
        self.targets = make_targets(cfg, P)

    # basics
    def closer(self, frame):
        """Where to click to close whatever is open: a taught X, else popup_close / back arrow."""
        xs = self.targets.find("close", frame) if self.targets.count("close") else []
        if xs:
            return centre(max(xs, key=lambda h: h.score))
        return self.vis.find_any(["popup_close", "back_button"], frame)[1]
    def snap(self, label, vis=None):
        """Save a screenshot to logs/ so a failed step can be looked at later."""
        try:
            import cv2
            os.makedirs(self.P.logs, exist_ok=True)
            path = os.path.join(self.P.logs, f"fail_{time.strftime('%Y%m%d_%H%M%S')}_{label}.png")
            cv2.imwrite(path, (vis or self.vis).grab())
            log.info("  screenshot saved: %s", path)
        except Exception:
            pass

    def wait_home(self, timeout):
        """Wait for the home screen, closing popups on the way."""
        end = time.time() + timeout
        while time.time() < end:
            frame = self.vis.grab()
            if self.vis.find(self.home, frame):
                return True
            pos = self.closer(frame)
            if pos:
                self.vis.click_at(pos)
                time.sleep(self.pause)
            else:
                time.sleep(2)
        return False

    def go_home(self, tries=10):
        for _ in range(tries):
            frame = self.vis.grab()
            if self.vis.find(self.home, frame):
                return
            if self.vis.has("cb_results") and self.vis.find("cb_results", frame) and \
                    self.vis.has("cb_btn_leave") and self.vis.find("cb_btn_leave", frame):
                self.vis.click_at(self.vis.find("cb_btn_leave", frame))
                time.sleep(self.pause)
                continue
            if self.vis.has("cb_results") and self.vis.find("cb_results", frame) and \
                    routes.has(self.P.routes, "cb_return"):
                try:
                    self.play("cb_return")
                except StepFailed:
                    pass
                continue
            pos = self.closer(frame)
            if pos:
                self.vis.click_at(pos)
                time.sleep(self.pause)
            else:
                time.sleep(2)
        self.snap("not_home")
        raise StepFailed("Couldn't get back to the home screen.")

    # route playback
    @property
    def screen_vis(self):
        if not hasattr(self, "_screen_vis"):
            self._screen_vis = Vision(self.P.templates, ScreenWin(), self.vis.threshold)
        return self._screen_vis

    def locate(self, route, step, timeout, popups=True, vis=None):
        """Where to act for this step now: (x, y) on the route's surface, or None."""
        vis = vis or self.vis
        img = route.snap(step)
        if img is None:
            return step["x"], step["y"]
        end = time.time() + timeout
        while True:
            frame = vis.grab()
            (x, y), score = vis.match_image(img, frame)
            if score >= self.route_threshold:
                ox, oy = step.get("off", (img.shape[1] // 2, img.shape[0] // 2))
                return x + ox, y + oy
            if time.time() >= end:
                log.debug("    best match %.2f for %s", score, routes.describe(step))
                return None
            pos = self.closer(frame) if popups else None
            if pos:
                vis.click_at(pos)
                time.sleep(self.pause)
            else:
                time.sleep(0.5)

    def play(self, name, soft=False, start=0):
        """Replay a recorded route. soft=True skips steps that don't show up
        (for rewards that may already be collected) instead of stopping."""
        route = routes.load(self.P.routes, name)
        screen = route.space == "screen"
        vis = self.screen_vis if screen else self.vis
        if not screen:
            size = tuple(self.win.client_rect()[2:])
            if route.size and tuple(route.size) != size:
                raise StepFailed(f"Route '{name}' was recorded with the game at {route.size[0]}x{route.size[1]}, "
                                 f"but it's {size[0]}x{size[1]} now. Re-record it, or change the size back.")
        log.info("  route: %s", routes.title(name))
        for i in range(start, len(route.steps)):
            st = route.steps[i]
            if st["type"] not in ("click", "scroll", "drag"):
                continue                           # e.g. typing steps from old recordings
            moving = st["type"] in ("scroll", "drag")
            if moving:
                timeout = min(self.timeout, 5)      # its snapshot may have scrolled away; then use the spot
            elif screen:
                timeout = self.switch_timeout       # launcher windows can be slow to show
            else:
                timeout = self.soft_timeout if soft else self.timeout
            # Never press X / back while scrolling: on the Battle map "back" would leave the page.
            after_move = i > 0 and route.steps[i - 1]["type"] in ("scroll", "drag")
            if st["type"] == "click" and after_move and not soft:
                # Right after scrolling: look without closing anything, then scroll more to find it.
                pos = self.locate(route, st, min(timeout, 4), popups=False, vis=vis)
                if pos is None:
                    pos = self.seek(route, i, vis)
            else:
                pos = self.locate(route, st, timeout, popups=not (soft or screen or moving), vis=vis)
            if pos is None:
                if moving:
                    pos = (st["x"], st["y"])       # scrolling / dragging at the recorded spot is harmless
                elif soft:
                    log.info("    step %d not on screen, skipped", i + 1)
                    continue
                else:
                    self.snap(f"{name}_step{i + 1}", vis)
                    raise RouteMiss(name, i, f"Step {i + 1} of '{routes.title(name)}' "
                                             f"({routes.describe(st)}) never appeared on screen.")
            self.act(st, pos, vis)
            time.sleep(self.pause)

    def seek(self, route, i, vis, more=3, back=10):
        """Step i's button isn't on screen. If the steps just before it scrolled or dragged, the
        game may have moved a different amount (or started somewhere else): repeat that scrolling
        a few times, then go back the other way in half-size moves (so it can't jump past the
        button), looking for it after every move."""
        moves = []
        for st in reversed(route.steps[:i]):
            if st["type"] not in ("scroll", "drag"):
                break
            moves.insert(0, st)
        if not moves:
            return None
        step = route.steps[i]
        log.info("    step %d not on screen after scrolling; scrolling more to find it", i + 1)
        for direction, tries in ((1, more), (-1, back)):
            for _ in range(tries):
                for mv in (moves if direction > 0 else [self._reverse(m, 0.5) for m in reversed(moves)]):
                    self.act(mv, (mv["x"], mv["y"]), vis)
                    time.sleep(self.pause)
                    pos = self.locate(route, step, 1.5, popups=False, vis=vis)   # look after every move
                    if pos is not None:
                        log.info("    found it")
                        return pos
        return None

    @staticmethod
    def _reverse(mv, scale=1.0):
        """The same scroll or drag the other way, optionally shorter."""
        if mv["type"] == "scroll":
            n = -mv["dy"] * scale
            return dict(mv, dy=(1 if n > 0 else -1) * max(1, round(abs(n))))
        x, y = mv["x2"], mv["y2"]
        return dict(mv, x=x, y=y, x2=round(x + (mv["x"] - x) * scale), y2=round(y + (mv["y"] - y) * scale))

    def act(self, st, pos, vis=None):
        vis = vis or self.vis
        if st["type"] == "click":
            vis.click_at(pos)
        elif st["type"] == "scroll":
            vis.scroll(pos, st["dy"])
        elif st["type"] == "drag":
            dx, dy = pos[0] - st["x"], pos[1] - st["y"]
            vis.drag(pos, (st["x2"] + dx, st["y2"] + dy), st.get("dur", 0.5))

    # accounts: replay the clicks you recorded for switching in Plarium Play
    def switch_to(self, acc):
        name = acc["name"]
        if load_current_account(self.P) == name:
            return True
        route = routes.switch_name(name)
        if not routes.has(self.P.routes, route):
            log.warning("  How to switch to %s hasn't been recorded (Accounts tab). Skipped.", name)
            return False
        log.info("  switching to %s", name)
        save_current_account(self.P, "")          # unknown until the switch completes
        self.play(route)
        self.wait_for_game(name)
        return True

    def wait_for_game(self, name):
        """After a switch: wait for the game window (it may restart), then its home screen."""
        wait = float(self.cfg["game"].get("launch_wait", 180))
        end = time.time() + wait
        while not self.win.exists():
            if time.time() >= end:
                raise StepFailed(f"The game didn't open after switching to {name}.")
            time.sleep(2)
        time.sleep(3)
        self.win.prepare()
        if not self.wait_home(max(30.0, end - time.time())):
            self.snap("switch")
            raise StepFailed(f"Switched to {name}, but the game's home screen never appeared.")
        save_current_account(self.P, name)
        log.info("  now on %s", name)

    # buttons found by image recognition (Demon Lord)
    def find_button(self, name, frame=None):
        """A captured Demon Lord button on screen, matched strictly (look-alikes such as Ultra-Nightmare
        vs Nightmare or two similar map tiles mustn't pass)."""
        x, y, score = self.vis.match(name, frame)
        found = x is not None and score >= self.button_threshold
        was = self.seen.get(name)
        if found or not (was and was[0]):
            self.seen[name] = (found, score if not was or found else max(score, was[1]))
        return (x, y) if found else None

    def save_health(self):
        """Remember how well each button matched when it was found, to spot drift after game updates."""
        found = {n: sc for n, (ok, sc) in self.seen.items() if ok}
        if not found:
            return
        data = load_health(self.P)
        when = time.strftime("%Y-%m-%d %H:%M")
        for n, sc in found.items():
            data[n] = {"score": round(sc, 3), "when": when}
        try:
            os.makedirs(os.path.dirname(self.P.health), exist_ok=True)
            with open(self.P.health, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=1)
        except OSError:
            pass

    def check_buttons(self, diffs):
        """Walk to each Demon Lord page (no fight) and see how well every button matches.
        Returns {button: (status, score, note)}; status is ok / weak / missing / unchecked."""
        from . import cbbuttons
        self.seen = {}
        problems = []
        for d in diffs:
            try:
                self.open_demon_lord(d)
            except ButtonMissing as e:
                problems.append(e.name)
                log.warning("  check: %s", e)
            except StepFailed as e:
                log.warning("  check: %s", e)
                break
        try:
            self.go_home()
        except StepFailed:
            pass
        self.save_health()
        old = load_health(self.P)
        out = {}
        for name, title, _ in cbbuttons.buttons(diffs):
            if not self.vis.has(name):
                out[name] = ("missing", 0.0, "not captured yet")
            elif name in self.seen:
                ok, sc = self.seen[name]
                if not ok:
                    out[name] = ("missing", sc, f"not found (best {sc:.2f}, needs {self.button_threshold:.2f}): "
                                                "capture it again")
                elif sc < self.button_threshold + 0.04:
                    out[name] = ("weak", sc, f"found, but only just ({sc:.2f}): capture it again soon")
                else:
                    out[name] = ("ok", sc, f"found ({sc:.2f})")
            else:
                h = old.get(name)
                note = "only shows up during a fight"
                if h:
                    note += f"; last fight {h['when']}: {h['score']:.2f}"
                    if h["score"] < self.button_threshold + 0.04:
                        out[name] = ("weak", h["score"], note + " (only just: capture it again soon)")
                        continue
                out[name] = ("unchecked", h["score"] if h else 0.0, note)
        return out

    def wait_button(self, names, timeout):
        end = time.time() + timeout
        while True:
            frame = self.vis.grab()
            for n in names:
                pos = self.find_button(n, frame)
                if pos:
                    return n, pos
            if time.time() >= end:
                return None, None
            time.sleep(0.5)

    def press(self, name, timeout=None, hunt=None, then=None, then_timeout=8, tries=3, stays=False):
        """Find a captured button and click its middle.
        hunt: 'wheel' or 'drag' = if it isn't on screen, scroll around to find it (that kind first).
        then: what should appear after the click. Without `then`, the button going away counts as
        success (the screen moved on). If neither happens the game was busy, so click again.
        stays: the button stays on screen after a click (a difficulty you pick), so just click once.
        Returns True if the click worked, False if the button went away but `then` never came."""
        title = name.replace("cb_btn_", "").replace("cb_diff_", "").replace("_", " ")
        _, pos = self.wait_button([name], self.timeout if timeout is None else timeout)
        if pos is None and hunt:
            pos = self.hunt(name, hunt)
        if pos is None:
            self.snap(f"missing_{name}")
            raise ButtonMissing(name, f"Couldn't find the '{title}' button on screen. If the game looks "
                                      "different now, capture it again (Clan Boss tab, then Find to check).")
        for attempt in range(tries):
            log.debug("    press %s at %s", name, pos)
            self.vis.click_at(pos)
            time.sleep(self.pause)
            if stays:
                return True
            end = time.time() + then_timeout
            while True:
                frame = self.vis.grab()
                if then and any(self.find_button(n, frame) for n in then):
                    return True
                still = self.find_button(name, frame)
                if not then and not still:
                    return True
                if time.time() >= end:
                    break
                time.sleep(0.5)
            if not still:
                return False             # it went away, but what should come next didn't
            pos = still
            log.info("    the game didn't react; pressing %s again", title)
        return False

    def hunt(self, name, prefer="drag", per_way=4):
        """Scroll / drag around where the button was captured until it shows up. Returns its spot or None."""
        from . import cbbuttons
        W, H = self.win.client_rect()[2:]
        x, y = cbbuttons.load_pos(self.P.templates, name) or (W // 2, H // 2)
        x, y = min(max(x, 40), W - 40), min(max(y, 40), H - 40)
        dx, dy = int(W * 0.18), int(H * 0.18)
        cx = min(max(x, dx + 10), W - dx - 10)
        cy = min(max(y, dy + 10), H - dy - 10)
        wheel = [("scroll", -2)] * per_way + [("scroll", 2)] * (per_way * 2)
        sideways = [("drag", (W // 2 + dx, y), (W // 2 - dx, y))] * per_way + \
                   [("drag", (W // 2 - dx, y), (W // 2 + dx, y))] * (per_way * 2)
        updown = [("drag", (x, cy + dy), (x, cy - dy))] * per_way + \
                 [("drag", (x, cy - dy), (x, cy + dy))] * (per_way * 2)
        plan = (wheel + updown + sideways) if prefer == "wheel" else (sideways + wheel + updown)
        log.info("    %s isn't on screen; scrolling to find it", name.replace("cb_btn_", "").replace("cb_diff_", ""))
        for mv in plan:
            if mv[0] == "scroll":
                self.vis.scroll((x, y), mv[1])
            else:
                self.vis.drag(mv[1], mv[2], 0.5)
            time.sleep(max(self.pause, 0.6))          # let the scrolling settle
            pos = self.find_button(name)
            if pos is not None:
                log.info("    found it")
                return pos
        return None

    def open_demon_lord(self, diff):
        """Home -> Battle -> Clan Boss -> Demon Lord, with the difficulty picked, ready for Battle."""
        self.go_home()
        self.press("cb_btn_battle")
        self.press("cb_btn_clan_boss", hunt="drag")
        self.press("cb_btn_demon_lord")
        self.press(f"cb_diff_{diff}", hunt="wheel", stays=True)
        if not self.wait_button(["cb_btn_fight"], self.timeout)[1]:
            raise ButtonMissing("cb_btn_fight", "The Demon Lord page's Battle button didn't show up.")

    def clan_boss_buttons(self, diff, key, limit, region, cap):
        cb = self.cfg["clan_boss"]
        self.open_demon_lord(diff)
        fought = 0
        while fought < cap:
            self.press(f"cb_diff_{diff}", hunt="wheel", stays=True)   # make sure the right difficulty is picked
            if not self.press("cb_btn_fight", then=["cb_btn_start"], then_timeout=10):
                log.info("    couldn't start a fight: probably out of keys")
                break
            self.press("cb_btn_start")
            name, _ = self.vis.wait(["cb_results"], float(cb.get("battle_timeout", 900)), interval=5)
            if not name:
                self.snap("battle")
                raise StepFailed("The fight didn't finish in time.")
            self.seen["cb_results"] = (True, self.vis.match("cb_results")[2])
            fought += 1
            done = self._count_damage(key, limit, region, fought)
            if done or fought >= cap:
                break
            try:
                if not self.press("cb_btn_leave", then=["cb_btn_fight"], then_timeout=15):
                    raise ButtonMissing("cb_btn_fight", "not back on the Demon Lord page")
            except ButtonMissing:
                log.info("    going back to the Demon Lord page the long way")
                self.open_demon_lord(diff)
        self.save_health()
        self.go_home()

    def _count_damage(self, key, limit, region, fought):
        """Read and add up this fight's damage. True = stop fighting on this account."""
        dmg = self.read_damage(region) if region else None
        if dmg is None:
            if limit:
                self.snap("damage")
                log.warning("    Couldn't read the damage. Stopping Clan Boss on this account to be safe "
                            "(teach the digits on the Clan Boss tab).")
                return True
            log.info("    fight %d done (damage not tracked)", fought)
            return False
        total = self.tally.add(key, dmg)
        log.info("    fight %d: %s, today %s", fought, fmt_amount(dmg), fmt_amount(total))
        if limit and total > limit:
            log.info("    top chest reached")
            return True
        return False

    # daily rewards: sweep up whatever is there, wherever it is
    def daily_rewards(self, acc):
        if self.targets.count("collect"):
            self.sweep_rewards()
        elif routes.has(self.P.routes, "daily_rewards"):     # older setups that recorded a route
            self.go_home()
            self.play("daily_rewards", soft=True)
            self.go_home()
        else:
            log.info("  rewards: no Collect buttons taught yet (setup step 6), skipped")

    def badge_point(self, h):
        dx, dy = self.cfg["rewards"].get("badge_click_offset", (-12, 12))
        x, y = centre(h)
        return x + dx, y + dy

    def sweep_rewards(self):
        r = self.cfg["rewards"]
        self.budget = int(r.get("max_clicks", 80))
        self.pressed = 0
        log.info("  rewards: sweeping")
        self.go_home()
        self.collect_here(open_tabs=False)          # anything waiting on the home screen itself
        self.go_home()
        opened = []                                  # [[(x, y), visits]] badges opened from home
        for _ in range(int(r.get("max_windows", 15))):
            if self.budget <= 0:
                log.info("    click limit reached (rewards.max_clicks)")
                break
            frame = self.vis.grab()
            badges = sorted(self.targets.find("badge", frame), key=lambda h: (h.y // 20, h.x))
            todo = None
            for b in badges:
                rec = next((o for o in opened if near(b, [o[0]])), None)
                if rec is None or rec[1] < 2:        # each badge at most twice per run
                    todo, rec_ = b, rec
                    break
            if todo is None:
                break
            if rec_ is None:
                opened.append([centre(todo), 1])
            else:
                rec_[1] += 1
            self.vis.click_at(self.badge_point(todo))
            self.budget -= 1
            time.sleep(self.pause + 1)
            if self.vis.find(self.home, self.vis.grab()):
                continue                             # nothing opened; try the next badge
            self.collect_here(open_tabs=True)
            self.go_home()
        log.info("  rewards: %d button(s) pressed", self.pressed)

    def collect_here(self, open_tabs):
        """Press every safe Collect-type button on the current screen until none are left.
        With open_tabs, also visit tabs that carry a badge."""
        dead, clicks, tabs, idle = [], {}, [], 0
        while self.budget > 0 and idle < 2:
            frame = self.vis.grab()
            press, _ = self.targets.collectable(frame)
            press = [h for h in press if not near(h, dead)]
            if press:
                h = min(press, key=lambda h: (h.y // 20, h.x))
                key = (centre(h)[0] // 20, centre(h)[1] // 20)
                clicks[key] = clicks.get(key, 0) + 1
                if clicks[key] > 3:                  # pressed 3 times and still there: leave it
                    dead.append(h)
                    continue
                self.vis.click_at(centre(h))
                self.budget -= 1
                time.sleep(self.pause)
                if _changed(frame, self.vis.grab(), h):
                    self.pressed += 1
                    log.info("    pressed %s", h.name)
                else:
                    dead.append(h)                   # nothing happened: a dead button
                idle = 0
                continue
            if open_tabs:
                new = [b for b in self.targets.find("badge", frame) if not near(b, tabs)]
                if new:
                    tabs.append(new[0])
                    self.vis.click_at(self.badge_point(new[0]))
                    self.budget -= 1
                    time.sleep(self.pause + 0.5)
                    dead, clicks, idle = [], {}, 0
                    continue
            idle += 1
            time.sleep(1)

    # clan boss
    def read_damage(self, region):
        """Read the results-screen damage, waiting for the count-up animation to settle."""
        x, y, w, h = region
        last = None
        for _ in range(6):
            crop = self.vis.grab()[y:y + h, x:x + w]
            _, value = tools.read_preview(self.reader, crop)
            if value is not None and value == last:
                return value
            last = value
            time.sleep(1)
        return last

    def clan_boss(self, acc, max_battles=None):
        cb = self.cfg["clan_boss"]
        diff = acc.get("cb_difficulty", "nightmare")
        key = f"{acc['name']}:{diff}"
        target = configgen.account_target(self.cfg, acc)
        limit = parse_amount(target) if target else None
        total = self.tally.get(key)
        log.info("  Demon Lord %s: %s so far today%s", configgen.DIFFICULTY_LABELS.get(diff, diff),
                 fmt_amount(total), f", stopping above {target}" if target else "")
        if limit and total > limit:
            log.info("    top chest already reached")
            return
        region = tools.load_regions(self.P.regions).get("cb_damage_region")
        if limit and not region:
            log.warning("    No damage box marked, so the bot can't tell when the top chest is reached. "
                        "Skipping. (Setup step 8.)")
            return
        if not self.vis.has("cb_results"):
            raise StepFailed("The results-screen marker hasn't been captured (setup step 7, Demon Lord fight).")

        cap = int(max_battles or cb.get("max_battles", 10))
        from . import cbbuttons
        if cbbuttons.method(self.cfg, self.P.templates, self.P.routes, diff) == "buttons":
            gone = cbbuttons.missing(self.cfg, self.P.templates, [diff])
            if gone:
                raise StepFailed("These Demon Lord buttons haven't been captured yet (Clan Boss tab): "
                                 + ", ".join(gone))
            return self.clan_boss_buttons(diff, key, limit, region, cap)
        self.go_home()
        self.play(f"cb_open_{diff}")
        fought = 0
        while fought < cap:
            try:
                self.play("cb_fight")
            except RouteMiss as e:
                if e.index == 0:
                    raise
                log.info("    couldn't start a fight: probably out of keys")
                break
            name, _ = self.vis.wait(["cb_results"], float(cb.get("battle_timeout", 900)), interval=5)
            if not name:
                self.snap("battle")
                raise StepFailed("The fight didn't finish in time.")
            fought += 1
            dmg = self.read_damage(region) if region else None
            done = False
            if dmg is None:
                if limit:
                    self.snap("damage")
                    log.warning("    Couldn't read the damage. Stopping Clan Boss on this account to be safe "
                                "(teach the digits: python main.py teach-digits).")
                    done = True
                else:
                    log.info("    fight %d done (damage not tracked)", fought)
            else:
                total = self.tally.add(key, dmg)
                log.info("    fight %d: %s, today %s", fought, fmt_amount(dmg), fmt_amount(total))
                if limit and total > limit:
                    log.info("    top chest reached")
                    done = True
            self.play("cb_return")
            if done:
                break
        self.go_home()


def load_health(P):
    try:
        with open(P.health, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def check_buttons(cfg, P):
    """Entry point for the app: build a bot and run the button check."""
    from . import cbbuttons
    win, vis = build(cfg, P)
    if not win.exists():
        raise StepFailed("The game isn't open. Start it, then check again.")
    win.prepare()
    bot = Bot(cfg, P, win, vis)
    return bot.check_buttons(cbbuttons.diffs_in_use(cfg))


def _changed(before, after, h, pad=12):
    """Did the screen around a pressed button change?"""
    import cv2
    y0, x0 = max(0, h.y - pad), max(0, h.x - pad)
    a = before[y0:h.y + h.h + pad, x0:h.x + h.w + pad]
    b = after[y0:h.y + h.h + pad, x0:h.x + h.w + pad]
    return a.shape != b.shape or float(cv2.absdiff(a, b).mean()) > 8


# ---- entry point --------------------------------------------------------------
def decide_cb(cfg, clan_boss, task, unattended):
    if clan_boss is not None:
        return clan_boss
    if task == "clan_boss":
        return True
    if not any(a.get("clan_boss") for a in cfg["accounts"]):
        return False
    cb = cfg["clan_boss"]
    if cb["mode"] in ("always", "never"):
        return cb["mode"] == "always"
    if unattended:
        return bool(cb["unattended_default"])
    return ui.yes_no_timeout("Fight the Demon Lord Clan Boss this run?",
                             int(cb["ask_timeout"]), bool(cb["unattended_default"]))


def run_bot(cfg, P, account=None, task=None, clan_boss=None, unattended=False, max_battles=None):
    import pyautogui
    pyautogui.FAILSAFE = True                      # mouse to top-left corner = stop
    if task not in (None,) + TASKS:
        raise ValueError(f"Unknown task {task!r}. Use one of: {', '.join(TASKS)}")
    accs = cfg["accounts"]
    if account:
        accs = [a for a in accs if a["name"] == account]
        if not accs:
            raise ValueError(f"No account named {account!r} in config.yaml")
    want_cb = decide_cb(cfg, clan_boss, task, unattended)

    win, vis = build(cfg, P)
    bot = Bot(cfg, P, win, vis)
    if not win.exists():
        log.info("Starting the game...")
        win.launch()
        win.prepare()
        if not bot.wait_home(cfg["game"].get("launch_wait", 180)):
            raise RuntimeError("The game started but the home screen never appeared.")
    win.prepare()

    current = load_current_account(P)
    accs = sorted(accs, key=lambda a: a["name"] != current)   # logged-in account first
    results = []
    for acc in accs:
        log.info("== %s ==", acc["name"])
        try:
            if not bot.switch_to(acc):
                results.append((acc["name"], "skipped"))
                continue
            if acc.get("daily_rewards", True) and task in (None, "daily_rewards"):
                bot.daily_rewards(acc)
            if want_cb and acc.get("clan_boss") and task in (None, "clan_boss"):
                bot.clan_boss(acc, max_battles)
            results.append((acc["name"], "done"))
        except (pyautogui.FailSafeException, Stopped):
            raise
        except Exception as e:
            log.error("  stopped on %s: %s", acc["name"], e)
            results.append((acc["name"], f"stopped: {e}"))
            try:
                bot.go_home()
            except Exception:
                pass

    log.info("== Summary ==")
    for name, res in results:
        log.info("  %-20s %s", name, res)
    if cfg["game"].get("close_when_done") and not account:
        win.close()
    return results


def play_route(cfg, P, name, soft=None):
    """Replay one route on its own (for testing a recording)."""
    import pyautogui
    pyautogui.FAILSAFE = True
    win, vis = build(cfg, P)
    bot = Bot(cfg, P, win, vis)
    if name.startswith("switch_"):
        bot.play(name)
        bot.wait_for_game(name[7:])
        return
    win.prepare()
    bot.play(name, soft=(name == "daily_rewards") if soft is None else soft)
