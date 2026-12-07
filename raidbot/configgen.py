"""config.yaml: defaults, loading, saving, Clan Boss difficulties and targets."""
import copy
import os

import yaml

from .ocr import parse_amount

DIFFICULTIES = ["easy", "normal", "hard", "brutal", "nightmare", "ultra_nightmare"]
DIFFICULTY_LABELS = {
    "easy": "Easy", "normal": "Normal", "hard": "Hard", "brutal": "Brutal",
    "nightmare": "Nightmare", "ultra_nightmare": "Ultra-Nightmare",
}
# Top-chest damage per difficulty, e.g. {"nightmare": "40M"}. Left empty on purpose:
# check the chest table on the Clan Boss screen in the game and enter your number
# in the setup wizard (it's saved per account as cb_target).
DEFAULT_TARGETS = {}

DEFAULT = {
    "game": {
        "window_title": "Raid: Shadow Legends",
        "width": 1280, "height": 720,
        "launch_command": "",
        "launch_wait": 180,            # seconds to wait for the game to start
        "close_when_done": False,
    },
    "start_account": "main",
    "accounts": [
        {"name": "main", "daily_rewards": True, "clan_boss": True, "cb_difficulty": "nightmare"},
    ],
    "clan_boss": {
        "mode": "always",              # always | ask | never
        "method": "buttons",           # buttons = find each button by image | routes = replay recorded clicks
        "ask_timeout": 30,
        "unattended_default": True,
        "reset_utc_hour": 10,
        "max_battles": 10,             # safety cap per account per run
        "battle_timeout": 900,         # seconds one fight may take
    },
    "settings": {
        "match_threshold": 0.85,
        "home_marker": "home_marker",
        "click_pause": 1.0,            # wait after each click so menus can load
        "step_timeout": 20,            # seconds to wait for a route step before giving up
        "optional_step_timeout": 4,    # same, for daily-reward steps that may not be there
        "route_threshold": 0.80,       # how closely a step's snapshot must match (0-1)
        "snapshot_size": [90, 60],     # size of the snapshot saved around each recorded click
        "switch_step_timeout": 60,     # seconds to wait for each step of an account switch
        "button_threshold": 0.88,      # how closely a captured Demon Lord button must match (0-1)
    },
    "rewards": {
        "max_clicks": 80,              # safety cap on clicks per account per run
        "max_windows": 15,             # most badge-marked windows to open per run
        "threshold": 0.82,             # how closely a Collect / X / badge must match (0-1)
        "scales": [0.9, 1.0, 1.1],     # also find buttons drawn a little smaller or bigger
        "badge_click_offset": [-12, 12],   # click this far from a badge, onto its icon
    },
    "ocr": {"invert": False, "min_similarity": 0.80},
}


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load(path):
    """(config, existed). Missing keys are filled from DEFAULT."""
    if not os.path.exists(path):
        return copy.deepcopy(DEFAULT), False
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    cfg = _merge(DEFAULT, data)
    if not cfg.get("accounts"):
        cfg["accounts"] = copy.deepcopy(DEFAULT["accounts"])
    from .window import bad_title
    if bad_title(cfg["game"].get("window_title")):    # e.g. a File Explorer folder was picked by mistake
        cfg["game"]["window_title"] = DEFAULT["game"]["window_title"]
    return cfg, True


def save(path, cfg):
    with open(path, "w", encoding="utf-8") as f:
        f.write("# RaidBot settings. The setup wizard (python main.py setup) edits this for you.\n")
        yaml.safe_dump(cfg, f, sort_keys=False, allow_unicode=True)


def account_target(cfg, acc):
    """The account's top-chest damage as text ('40M'), or '' for no limit."""
    t = str(acc.get("cb_target") or DEFAULT_TARGETS.get(acc.get("cb_difficulty"), "") or "").strip()
    try:
        return t if parse_amount(t) > 0 else ""
    except ValueError:
        return ""
