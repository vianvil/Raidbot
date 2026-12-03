"""Recorded routes: the clicks, drags and scrolls you showed the bot, with a snapshot per step.

Stored as recordings/<name>/route.json plus one small PNG per step.
"""
import json
import os
import shutil

import cv2

# Fixed route names. cb_open_<difficulty> is added per difficulty in use.
TITLES = {
    "daily_rewards": "Daily rewards",
    "cb_fight": "Demon Lord: Battle, then Start",
    "cb_return": "Demon Lord: results screen back to the Battle page",
}


def switch_name(account):
    """The route that switches Plarium Play / the game to this account."""
    return f"switch_{account}"


def switch_how(account):
    """Instructions for recording a switch to `account`."""
    return (f"Do exactly what you'd do to switch to {account}, using the accounts already logged in to "
            "Plarium Play. For example: open Plarium Play, click your profile / account, pick "
            f"{account}, then press Play.\n\n"
            "Clicks ANYWHERE on screen are recorded here, not just in the game, so don't click RaidBot "
            "while recording. Wait for each window to finish opening before you click.\n"
            "Press F8 right after your last click (usually Play). The bot waits for the game to load by itself.\n"
            f"Start from a different account than {account}, so the switch really happens.")


def valid_name(name):
    from .configgen import DIFFICULTIES
    return name in TITLES or name in {f"cb_open_{d}" for d in DIFFICULTIES} or \
        (name.startswith("switch_") and len(name) > 7)


def title(name):
    if name.startswith("switch_"):
        return f"Switch to {name[7:]}"
    if name.startswith("cb_open_"):
        from .configgen import DIFFICULTY_LABELS
        return f"Demon Lord: home to the {DIFFICULTY_LABELS.get(name[8:], name[8:])} page"
    return TITLES.get(name, name)


class Route:
    def __init__(self, folder):
        self.dir = folder
        with open(os.path.join(folder, "route.json"), encoding="utf-8") as f:
            d = json.load(f)
        self.name = d["name"]
        self.size = tuple(d.get("size") or ())
        self.space = d.get("space", "game")     # "game": inside the game window, "screen": anywhere
        self.steps = d["steps"]
        self._img = {}

    def snap(self, step):
        f = step.get("snap")
        if not f:
            return None
        if f not in self._img:
            self._img[f] = cv2.imread(os.path.join(self.dir, f))
        return self._img[f]


def has(root, name):
    return os.path.exists(os.path.join(root, name, "route.json"))


def load(root, name):
    if not has(root, name):
        raise FileNotFoundError(f"Route '{name}' hasn't been recorded yet "
                                f"(setup step 7, or: python main.py record {name}).")
    return Route(os.path.join(root, name))


def save(root, name, size, steps, snaps, space="game"):
    """Write a route, replacing any older recording of the same name."""
    folder = os.path.join(root, name)
    tmp = folder + ".new"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    for fname, img in snaps.items():
        cv2.imwrite(os.path.join(tmp, fname), img)
    with open(os.path.join(tmp, "route.json"), "w", encoding="utf-8") as f:
        json.dump({"name": name, "size": list(size), "space": space, "steps": steps}, f, indent=1)
    shutil.rmtree(folder, ignore_errors=True)
    os.replace(tmp, folder)


def names(root):
    if not os.path.isdir(root):
        return []
    return sorted(n for n in os.listdir(root) if has(root, n))


def describe(step):
    t = step["type"]
    if t == "click":
        return f"click at ({step['x']}, {step['y']})"
    if t == "drag":
        return f"drag ({step['x']}, {step['y']}) to ({step['x2']}, {step['y2']})"
    if t == "scroll":
        n = step["dy"]
        return f"scroll {'up' if n > 0 else 'down'} {abs(round(n))} at ({step['x']}, {step['y']})"
    return t
