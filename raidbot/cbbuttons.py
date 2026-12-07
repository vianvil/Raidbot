"""Demon Lord Clan Boss by image recognition: the bot finds each button on screen and clicks it.

Nothing about your own clicks is recorded, so a jumpy trackpad can't spoil it. You capture each
button once (drag a box on a screenshot); the bot scrolls by itself to find the Clan Boss tile on
the Battle map and your difficulty in the list.
"""
import json
import os

from .configgen import DIFFICULTIES, DIFFICULTY_LABELS


def buttons(diffs):
    """[(template name, title, where to capture it)] in the order the bot presses them."""
    out = [
        ("cb_btn_battle", "Battle (home screen)",
         "On the HOME screen: box the Battle button that opens the map."),
        ("cb_btn_clan_boss", "Clan Boss (Battle map)",
         "On the BATTLE MAP: box the Clan Boss tile. Scroll the map to it first if needed; "
         "later the bot scrolls by itself to find it."),
        ("cb_btn_demon_lord", "Demon Lord (Clan Boss screen)",
         "On the CLAN BOSS screen: box the Demon Lord."),
    ]
    for d in diffs:
        lab = DIFFICULTY_LABELS[d]
        out.append((f"cb_diff_{d}", f"{lab} (difficulty list)",
                    f"On the DEMON LORD page: box the whole {lab} difficulty button, including its name. "
                    "Scroll the list to it first if needed; the bot scrolls by itself later."
                    + (" Include enough that it can't be mistaken for Ultra-Nightmare."
                       if d == "nightmare" else "")))
    out += [
        ("cb_btn_fight", "Battle (Demon Lord page)",
         "On the DEMON LORD page: box the Battle button."),
        ("cb_btn_start", "Start (team screen)",
         "On the TEAM screen you get after pressing Battle: box the Start button."),
        ("cb_results", "Results screen marker",
         "On the RESULTS screen after a fight: box something that's always there, like its title. "
         "Not the damage number."),
        ("cb_btn_leave", "Leave the results screen",
         "On the RESULTS screen: box the button you press to get back to the Demon Lord page "
         "(the back arrow or 'Return')."),
    ]
    return out


def diffs_in_use(cfg):
    used = {a.get("cb_difficulty", "nightmare") for a in cfg["accounts"] if a.get("clan_boss")}
    return [d for d in DIFFICULTIES if d in used]


def missing(cfg, templates_dir, diffs=None):
    names = [n for n, _, _ in buttons(diffs if diffs is not None else diffs_in_use(cfg))]
    return [n for n in names if not os.path.exists(os.path.join(templates_dir, n + ".png"))]


def method(cfg, templates_dir, routes_dir, diff):
    """'buttons' or 'routes': how to do the Demon Lord for this difficulty."""
    from . import routes
    want = cfg["clan_boss"].get("method", "buttons")
    have_buttons = not missing(cfg, templates_dir, [diff])
    have_routes = all(routes.has(routes_dir, n) for n in (f"cb_open_{diff}", "cb_fight", "cb_return"))
    if want == "routes" and have_routes:
        return "routes"
    if have_buttons or not have_routes:
        return "buttons"
    return "routes"


# where each button was when you captured it, so the bot knows where to scroll
def save_pos(templates_dir, name, box, frame_size):
    x, y, w, h = box
    with open(os.path.join(templates_dir, name + ".json"), "w", encoding="utf-8") as f:
        json.dump({"x": x + w // 2, "y": y + h // 2, "w": w, "h": h,
                   "frame": list(frame_size)}, f)


def load_pos(templates_dir, name):
    try:
        with open(os.path.join(templates_dir, name + ".json"), encoding="utf-8") as f:
            d = json.load(f)
        return d["x"], d["y"]
    except (OSError, ValueError, KeyError):
        return None
