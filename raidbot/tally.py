"""Running Clan Boss damage per account and difficulty, reset at the daily Clan Boss reset."""
import json
import os
from datetime import datetime, timedelta, timezone


class Tally:
    def __init__(self, path, reset_utc_hour=10):
        self.path = path
        self.reset = int(reset_utc_hour)

    def period(self):
        """The current Clan Boss day, e.g. '2026-12-02' (changes at the reset hour)."""
        return (datetime.now(timezone.utc) - timedelta(hours=self.reset)).strftime("%Y-%m-%d")

    def _load(self):
        data = {}
        if os.path.exists(self.path):
            try:
                with open(self.path, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                data = {}
        if data.get("period") != self.period():
            data = {"period": self.period(), "data": {}}
        return data

    def _save(self, data):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, self.path)

    def _entry(self, data, key):
        return data["data"].setdefault(key, {"dmg": 0.0, "battles": 0})

    def get(self, key):
        return float(self._load()["data"].get(key, {}).get("dmg", 0.0))

    def battles(self, key):
        return int(self._load()["data"].get(key, {}).get("battles", 0))

    def set(self, key, value):
        data = self._load()
        e = self._entry(data, key)
        e["dmg"] = float(value)
        if not value:
            e["battles"] = 0
        self._save(data)

    def add(self, key, dmg):
        """Record one fight. Returns the new total for today."""
        data = self._load()
        e = self._entry(data, key)
        e["dmg"] += float(dmg)
        e["battles"] += 1
        self._save(data)
        return e["dmg"]
