"""RaidBot's window app: run the bot, set it up and teach it, without the command line.

Tabs: Run · Setup · Accounts · Buttons · Clan Boss · Settings.
The bot itself runs on a background thread; its log lines are shown live on the Run tab.
"""
import base64
import logging
import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime, timedelta, timezone
from tkinter import messagebox, ttk

import cv2

from . import catalog, configgen, routes, tools
from .configgen import DIFFICULTIES, DIFFICULTY_LABELS
from .ocr import binarize, fmt_amount, parse_amount, segment
from .runner import (Paths, build, check_buttons, forget_saved_logins, load_health, load_current_account, make_reader, make_tally,
                     make_targets, play_route, run_bot, save_current_account)
from .targets import GROUPS, draw_scan
from .vision import STOP, Stopped

log = logging.getLogger("raidbot")
TASK_NAME = "RaidBot Daily"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
PAD = 10
FONT = ("Segoe UI", 10)
GREEN, ORANGE, GREY, RED = "#1e9e4a", "#d9822b", "#8a8f98", "#d14343"


# ---- small helpers ----------------------------------------------------------
def photo(img, max_w=None, max_h=None, upscale=False):
    """A Tk image from an OpenCV image, resized to fit. Returns (PhotoImage, scale)."""
    h, w = img.shape[:2]
    s = min((max_w or w) / w, (max_h or h) / h)
    if not upscale:
        s = min(1.0, s)
    if abs(s - 1) > 1e-3:
        interp = cv2.INTER_NEAREST if s > 1 else cv2.INTER_AREA
        img = cv2.resize(img, (max(1, int(w * s)), max(1, int(h * s))), interpolation=interp)
    ok, buf = cv2.imencode(".png", img)
    return tk.PhotoImage(data=base64.b64encode(buf.tobytes()).decode("ascii")), s


def bring_front(win):
    try:
        win.deiconify()
        win.lift()
        win.attributes("-topmost", True)
        win.after(300, lambda: win.attributes("-topmost", False))
        win.focus_force()
    except tk.TclError:
        pass


def modal(win, parent, center_screen=False):
    win.transient(parent)
    win.update_idletasks()
    if center_screen:
        x = (win.winfo_screenwidth() - win.winfo_width()) // 2
        y = max(0, (win.winfo_screenheight() - win.winfo_height()) // 2 - 30)
    else:
        x = parent.winfo_rootx() + (parent.winfo_width() - win.winfo_width()) // 2
        y = parent.winfo_rooty() + 60
    win.geometry(f"+{max(0, x)}+{max(0, y)}")
    bring_front(win)
    win.grab_set()
    parent.wait_window(win)


class ScrollFrame(ttk.Frame):
    """A frame with a vertical scrollbar; put widgets in .body."""
    def __init__(self, parent):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0)
        bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.body = ttk.Frame(self.canvas)
        self.body.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self._win = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._win, width=e.width))
        self.canvas.configure(yscrollcommand=bar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        self.canvas.bind("<Enter>", lambda e: self.canvas.bind_all("<MouseWheel>", self._wheel))
        self.canvas.bind("<Leave>", lambda e: self.canvas.unbind_all("<MouseWheel>"))

    def _wheel(self, e):
        self.canvas.yview_scroll(int(-e.delta / 120) or (-1 if e.delta > 0 else 1), "units")

    def clear(self):
        for w in self.body.winfo_children():
            w.destroy()


def status_icon(parent, done):
    """A drawn status mark: green tick = done, orange ring = to do, grey dash = not needed."""
    bg = ttk.Style().lookup("TFrame", "background") or parent.winfo_toplevel().cget("bg")
    c = tk.Canvas(parent, width=24, height=24, highlightthickness=0, borderwidth=0, bg=bg)
    if done:
        c.create_oval(2, 2, 22, 22, fill=GREEN, outline=GREEN)
        c.create_line(7, 12, 11, 16, 17, 8, fill="white", width=3, capstyle="round", joinstyle="round")
    elif done is None:
        c.create_line(7, 12, 17, 12, fill=GREY, width=2)
    else:
        c.create_oval(4, 4, 20, 20, outline=ORANGE, width=3)
    return c


# ---- dialogs -------------------------------------------------------------------
class BoxSelect(tk.Toplevel):
    """Show a screenshot and let the user drag a box. .result = (x, y, w, h) or None."""
    def __init__(self, parent, frame, title, hint):
        super().__init__(parent)
        self.title(title)
        self.result, self.rect, self.start = None, None, None
        sw, sh = self.winfo_screenwidth() - 60, self.winfo_screenheight() - 220
        self.img, self.s = photo(frame, sw, sh)
        ttk.Label(self, text=hint, wraplength=900, font=("Segoe UI", 11)).pack(padx=PAD, pady=(PAD, 6), anchor="w")
        self.c = tk.Canvas(self, width=self.img.width(), height=self.img.height(),
                           cursor="crosshair", highlightthickness=0)
        self.c.pack(padx=PAD)
        self.c.create_image(0, 0, image=self.img, anchor="nw")
        self.c.bind("<ButtonPress-1>", self._press)
        self.c.bind("<B1-Motion>", self._drag)
        b = ttk.Frame(self)
        b.pack(fill="x", padx=PAD, pady=PAD)
        self.info = ttk.Label(b, text="Drag a box with the mouse.")
        self.info.pack(side="left")
        ttk.Button(b, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(b, text="Save box", style="Accent.TButton", command=self._save).pack(side="right", padx=6)
        self.bind("<Return>", lambda e: self._save())
        self.bind("<Escape>", lambda e: self.destroy())
        for key, d in (("Left", (-1, 0)), ("Right", (1, 0)), ("Up", (0, -1)), ("Down", (0, 1))):
            self.bind(f"<{key}>", lambda e, d=d: self._nudge(d, False, e))
            self.bind(f"<Shift-{key}>", lambda e, d=d: self._nudge(d, True, e))
        modal(self, parent, center_screen=True)

    def _nudge(self, d, resize, e=None):
        """Arrow keys move the box, Shift + arrows resize it. Ctrl moves 10 px at a time."""
        if not self.rect:
            return
        step = 10 if e is not None and (e.state & 0x4) else 1
        x0, y0, x1, y1 = self.c.coords(self.rect)
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        dx, dy = d[0] * step, d[1] * step
        if resize:
            x1, y1 = max(x0 + 4, x1 + dx), max(y0 + 4, y1 + dy)
        else:
            x0, x1, y0, y1 = x0 + dx, x1 + dx, y0 + dy, y1 + dy
        W, H = self.img.width() - 1, self.img.height() - 1
        if x0 < 0 or y0 < 0 or x1 > W or y1 > H:
            return
        self.c.coords(self.rect, x0, y0, x1, y1)
        self.info.configure(text=f"{(x1 - x0) / self.s:.0f} x {(y1 - y0) / self.s:.0f} px   "
                                 "(arrows move it, Shift + arrows resize, Enter saves)")

    def _clip(self, e):
        return min(max(e.x, 0), self.img.width() - 1), min(max(e.y, 0), self.img.height() - 1)

    def _press(self, e):
        self.start = self._clip(e)
        if self.rect:
            self.c.delete(self.rect)
        self.rect = self.c.create_rectangle(*self.start, *self.start, outline="#00ff66", width=2)

    def _drag(self, e):
        if self.rect:
            self.c.coords(self.rect, *self.start, *self._clip(e))
            x0, y0, x1, y1 = self.c.coords(self.rect)
            self.info.configure(text=f"{abs(x1 - x0) / self.s:.0f} x {abs(y1 - y0) / self.s:.0f} px")

    def _save(self):
        if not self.rect:
            return
        x0, y0, x1, y1 = self.c.coords(self.rect)
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        if x1 - x0 < 3 or y1 - y0 < 3:
            self.info.configure(text="That box is too small. Drag a bigger one.")
            return
        self.result = tuple(int(round(v / self.s)) for v in (x0, y0, x1 - x0, y1 - y0))
        self.destroy()


class DigitTeacher(tk.Toplevel):
    """Ask which character each unknown glyph in the damage number is."""
    KEYS = list("0123456789") + ["M", "K", "B"]

    def __init__(self, parent, reader, crop, ask_all=False):
        super().__init__(parent)
        self.title("Teach the damage digits")
        self.reader, self.ask_all, self.learned = reader, ask_all, 0
        self.bw = binarize(crop, reader.invert)
        self.boxes = segment(self.bw)
        if not self.boxes:
            self.after(10, self.destroy)
            messagebox.showwarning("RaidBot", "No characters found in the damage box. Re-mark the box, "
                                   "or switch 'Damage number is light text on a dark background' in Settings → Advanced.", parent=parent)
            return
        tall = max(b[3] for b in self.boxes)
        self.todo = [i for i, b in enumerate(self.boxes) if b[3] >= 0.45 * tall]
        ttk.Label(self, text="Which character is in the red box?", font=("Segoe UI", 12, "bold")).pack(pady=(PAD, 4))
        self.c = tk.Canvas(self, highlightthickness=0, bg="black")
        self.c.pack(padx=PAD)
        self.guess = ttk.Label(self, text="")
        self.guess.pack(pady=4)
        pad = ttk.Frame(self)
        pad.pack(padx=PAD, pady=4)
        for i, k in enumerate(self.KEYS):
            ttk.Button(pad, text=k, width=4, command=lambda k=k: self._answer(k)).grid(row=i // 7, column=i % 7, padx=2, pady=2)
        b = ttk.Frame(self)
        b.pack(fill="x", padx=PAD, pady=PAD)
        ttk.Button(b, text="Skip this one", command=self._skip).pack(side="left")
        ttk.Button(b, text="Done", command=self.destroy).pack(side="right")
        ttk.Label(self, text="Tip: you can type the key instead of clicking.", foreground=GREY).pack(pady=(0, PAD))
        self.bind("<Key>", self._key)
        if self._next():
            modal(self, parent)

    def _known(self, i):
        if self.ask_all or not self.reader.samples:
            return False
        ch, s = self.reader.classify(self.bw, self.boxes[i])
        return ch is not None and s >= self.reader.min_similarity

    def _next(self):
        while self.todo and self._known(self.todo[0]):
            self.todo.pop(0)
        if not self.todo:
            self.destroy()
            return False
        i = self.todo[0]
        view = cv2.cvtColor(self.bw, cv2.COLOR_GRAY2BGR)
        x, y, w, h = self.boxes[i]
        cv2.rectangle(view, (x - 2, y - 2), (x + w + 2, y + h + 2), (0, 0, 255), 2)
        self.img, _ = photo(view, 700, 140, upscale=True)
        self.c.configure(width=self.img.width(), height=self.img.height())
        self.c.delete("all")
        self.c.create_image(0, 0, image=self.img, anchor="nw")
        ch, s = self.reader.classify(self.bw, self.boxes[i]) if self.reader.samples else (None, 0)
        self.guess.configure(text=f"Best guess: {ch} ({s:.0%} sure)" if ch else "No guess yet.")
        return True

    def _answer(self, k):
        if not self.todo:
            return
        x, y, w, h = self.boxes[self.todo.pop(0)]
        self.reader.save(k, self.bw[y:y + h, x:x + w])
        self.reader.reload()
        self.learned += 1
        self._next()

    def _skip(self):
        if self.todo:
            self.todo.pop(0)
        self._next()

    def _key(self, e):
        k = (e.char or "").upper()
        if k in self.KEYS:
            self._answer(k)
        elif e.keysym == "space":
            self._skip()


class RecordDialog(tk.Toplevel):
    """Explain, then record a route on a background thread until F8. .result = steps saved."""
    def __init__(self, app, name, how, screen=False):
        super().__init__(app)
        self.app, self.name, self.screen, self.result = app, name, screen, 0
        self.title("Record: " + routes.title(name))
        self.q = queue.Queue()
        ttk.Label(self, text=routes.title(name), font=("Segoe UI", 13, "bold")).pack(anchor="w", padx=PAD, pady=(PAD, 4))
        ttk.Label(self, text=how, wraplength=560, justify="left").pack(anchor="w", padx=PAD)
        keys = "While recording:  F9 = undo last step   ·   F8 = stop and save"
        if screen:
            keys += "\nClicks anywhere on screen are recorded (Plarium Play too)."
        tk.Label(self, text=keys, justify="left", fg="#ffffff", bg="#2d3748", padx=10, pady=8,
                 font=("Segoe UI", 10, "bold")).pack(fill="x", padx=PAD, pady=PAD)
        self.steps = tk.Listbox(self, height=9, activestyle="none")
        self.steps.pack(fill="both", expand=True, padx=PAD)
        self.status = ttk.Label(self, text="Press Start, and recording begins." if screen else
                                "Press Start. The game comes to the front and recording begins.")
        self.status.pack(anchor="w", padx=PAD, pady=6)
        b = ttk.Frame(self)
        b.pack(fill="x", padx=PAD, pady=(0, PAD))
        self.close_btn = ttk.Button(b, text="Cancel", command=self.destroy)
        self.close_btn.pack(side="right")
        self.start_btn = ttk.Button(b, text="Start recording", style="Accent.TButton", command=self._start)
        self.start_btn.pack(side="right", padx=6)
        modal(self, app)

    def _start(self):
        from .recorder import record_route
        self.start_btn.configure(state="disabled")
        self.close_btn.configure(state="disabled")
        self.status.configure(text="Recording... do the clicks, then press F8." if self.screen else
                              "Recording... do the route in the game, then press F8.", foreground=RED)
        self.protocol("WM_DELETE_WINDOW", lambda: None)       # can't close mid-recording

        def work():
            try:
                win, _ = build(self.app.cfg, self.app.P)
                n = record_route(win, self.app.P.routes, self.name, screen=self.screen,
                                 snap_size=self.app.cfg["settings"].get("snapshot_size", (90, 60)),
                                 log=lambda m: self.q.put(("log", m)))
                self.q.put(("done", n))
            except Exception as e:
                self.q.put(("error", str(e)))
        threading.Thread(target=work, daemon=True).start()
        self.after(100, self._poll)

    def _poll(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log" and not val.strip().startswith("●") and "Recording." not in val:
                    self.steps.insert("end", val.strip())
                    self.steps.see("end")
                elif kind in ("done", "error"):
                    self.protocol("WM_DELETE_WINDOW", self.destroy)
                    self.close_btn.configure(state="normal", text="Close")
                    bring_front(self.app)
                    bring_front(self)
                    if kind == "done":
                        self.result = val
                        self.status.configure(text=f"Saved {val} steps." if val else "Nothing was recorded.",
                                              foreground=GREEN if val else ORANGE)
                    else:
                        self.status.configure(text=f"Recording failed: {val}", foreground=RED)
                    return
        except queue.Empty:
            pass
        self.after(100, self._poll)


class ImageView(tk.Toplevel):
    def __init__(self, parent, title, img, text=""):
        super().__init__(parent)
        self.title(title)
        self.img, _ = photo(img, self.winfo_screenwidth() - 80, self.winfo_screenheight() - 260)
        if text:
            ttk.Label(self, text=text, justify="left", wraplength=self.img.width()).pack(anchor="w", padx=PAD, pady=(PAD, 4))
        tk.Label(self, image=self.img).pack(padx=PAD)
        ttk.Button(self, text="Close", command=self.destroy).pack(pady=PAD)
        modal(self, parent, center_screen=True)


class AccountDialog(tk.Toplevel):
    """Add or edit one account. .result = account dict or None. No logins are stored."""
    def __init__(self, parent, acc, taken):
        super().__init__(parent)
        self.title("Account")
        self.result, self.taken = None, taken
        acc = dict(acc or {})
        f = ttk.Frame(self, padding=PAD * 1.5)
        f.pack(fill="both", expand=True)
        self.v = {
            "name": tk.StringVar(value=acc.get("name", "")),
            "daily": tk.BooleanVar(value=acc.get("daily_rewards", True)),
            "cb": tk.BooleanVar(value=acc.get("clan_boss", True)),
            "diff": tk.StringVar(value=DIFFICULTY_LABELS[acc.get("cb_difficulty", "nightmare")]),
            "target": tk.StringVar(value=acc.get("cb_target", "")),
        }
        r = 0

        def row(label, widget, hint=""):
            nonlocal r
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=4, padx=(0, 10))
            widget.grid(row=r, column=1, sticky="ew", pady=4)
            if hint:
                ttk.Label(f, text=hint, foreground=GREY, wraplength=300).grid(row=r + 1, column=1, sticky="w")
                r += 1
            r += 1

        row("Short name", ttk.Entry(f, textvariable=self.v["name"], width=34),
            "One word, e.g. main or alt1. Just a label: log the account in to Plarium Play yourself.")
        ttk.Separator(f).grid(row=r, column=0, columnspan=2, sticky="ew", pady=8)
        r += 1
        ttk.Checkbutton(f, text="Collect daily rewards", variable=self.v["daily"]).grid(row=r, column=1, sticky="w")
        r += 1
        ttk.Checkbutton(f, text="Fight the Demon Lord Clan Boss", variable=self.v["cb"]).grid(row=r, column=1, sticky="w")
        r += 1
        row("Difficulty", ttk.Combobox(f, textvariable=self.v["diff"], state="readonly",
                                       values=[DIFFICULTY_LABELS[d] for d in DIFFICULTIES]))
        row("Stop above", ttk.Entry(f, textvariable=self.v["target"]),
            "Your top-chest damage from the game's chest table, e.g. 40M. Blank = fight until out of keys.")
        f.columnconfigure(1, weight=1)
        self.err = ttk.Label(f, text="", foreground=RED)
        self.err.grid(row=r, column=0, columnspan=2, sticky="w")
        b = ttk.Frame(self, padding=(PAD, 0, PAD, PAD))
        b.pack(fill="x")
        ttk.Button(b, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(b, text="Save", style="Accent.TButton", command=self._save).pack(side="right", padx=6)
        self.bind("<Return>", lambda e: self._save())
        modal(self, parent)

    def _save(self):
        name = self.v["name"].get().strip()
        target = self.v["target"].get().strip()
        if not name or " " in name:
            return self.err.configure(text="The short name must be one word.")
        if name in self.taken:
            return self.err.configure(text="Another account already has that name.")
        if target and target != "0":
            try:
                parse_amount(target)
            except ValueError:
                return self.err.configure(text="'Stop above' should look like 40M or 72.5M.")
        diff = next(d for d in DIFFICULTIES if DIFFICULTY_LABELS[d] == self.v["diff"].get())
        acc = {"name": name, "daily_rewards": self.v["daily"].get(), "clan_boss": self.v["cb"].get(), "cb_difficulty": diff}
        if target and target != "0":
            acc["cb_target"] = target
        self.result = acc
        self.destroy()


# ---- the app ----------------------------------------------------------------------
class App(tk.Tk):
    def __init__(self, root):
        super().__init__()
        self.root_dir = root
        self.P = Paths(root)
        for d in (self.P.templates, self.P.targets, self.P.routes, self.P.glyphs, self.P.logs, self.P.state):
            os.makedirs(d, exist_ok=True)
        self.cfg, existed = configgen.load(self.P.config)
        old_logins = [a for a in self.cfg["accounts"] if "email" in a or "login" in a]
        for a in self.cfg["accounts"]:
            a.pop("email", None)
            a.pop("login", None)
        if not existed or old_logins:
            configgen.save(self.P.config, self.cfg)
        self.forgot = self._forget_old_logins()
        self.busy, self.hotkey = False, None
        self.logq = queue.Queue()
        self._logging()
        self._style()
        self.title("RaidBot")
        self.geometry("1040x720")
        self.minsize(900, 600)

        head = tk.Frame(self, bg="#1f2633")
        head.pack(fill="x")
        tk.Label(head, text="RaidBot", fg="#ffffff", bg="#1f2633", font=("Segoe UI", 16, "bold")).pack(side="left", padx=14, pady=8)
        tk.Label(head, text="daily rewards · Demon Lord Clan Boss", fg="#a9b4c6", bg="#1f2633",
                 font=FONT).pack(side="left", pady=(12, 8))
        self.head_status = tk.Label(head, text="Ready", fg="#a9b4c6", bg="#1f2633", font=("Segoe UI", 10, "bold"))
        self.head_status.pack(side="right", padx=14)

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=8, pady=8)
        self.tabs = {}
        for key, title in [("run", "  Run  "), ("setup", "  Setup  "), ("accounts", "  Accounts  "),
                           ("buttons", "  Buttons  "), ("cb", "  Clan Boss  "), ("settings", "  Settings  "), ("debug", "  Debug  ")]:
            frame = ttk.Frame(self.nb)
            self.nb.add(frame, text=title)
            self.tabs[key] = frame
        self._build_run()
        self._build_setup()
        self._build_accounts()
        self._build_buttons()
        self._build_cb()
        self._build_settings()
        self._build_debug()
        self.nb.bind("<<NotebookTabChanged>>", self._tab_changed)
        self.wiz().mark("welcome")
        self.refresh_all()
        self.nb.select(self.tabs["setup" if self._setup_missing() else "run"])
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(150, self._drain_log)
        self.after(30000, self._tick)
        self.after(4000, lambda: self.check_updates(quiet=True))
        if self.forgot:
            self.after(800, lambda: messagebox.showinfo(
                "RaidBot", "RaidBot no longer keeps logins. The passwords older versions saved in Windows "
                "Credential Manager were deleted.\n\nKeep your accounts logged in to Plarium Play, then record "
                "how you switch between them (Accounts tab).", parent=self))

    def _forget_old_logins(self):
        """Once: delete passwords that older versions saved. Returns how many were removed."""
        flag = os.path.join(self.P.state, "logins_forgotten")
        if os.path.exists(flag):
            return 0
        n = forget_saved_logins([a["name"] for a in self.cfg["accounts"]])
        try:
            with open(flag, "w") as f:
                f.write("old saved passwords deleted\n")
        except OSError:
            pass
        return n

    # ---- plumbing ---------------------------------------------------------------
    def _style(self):
        st = ttk.Style(self)
        if "vista" in st.theme_names():
            st.theme_use("vista")
        elif "clam" in st.theme_names():
            st.theme_use("clam")
        self.option_add("*Font", FONT)
        st.configure(".", font=FONT)
        st.configure("Accent.TButton", font=("Segoe UI", 10, "bold"))
        st.configure("Big.TButton", font=("Segoe UI", 11, "bold"), padding=(14, 8))
        st.configure("H.TLabel", font=("Segoe UI", 12, "bold"))
        st.configure("Treeview", rowheight=26)

    def _logging(self):
        from logging.handlers import RotatingFileHandler
        root = logging.getLogger()
        root.setLevel(logging.DEBUG)
        for noisy in ("PIL", "urllib3", "pynput", "asyncio"):
            logging.getLogger(noisy).setLevel(logging.WARNING)
        fh = logging.FileHandler(os.path.join(self.P.logs, "raidbot.log"), encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
        fh.setLevel(logging.INFO)
        root.addHandler(fh)
        dh = RotatingFileHandler(os.path.join(self.P.logs, "debug.log"), maxBytes=2_000_000, backupCount=2,
                                 encoding="utf-8")
        dh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s [%(threadName)s %(module)s:%(lineno)d] "
                                          "%(message)s"))
        dh.setLevel(logging.DEBUG)
        root.addHandler(dh)
        q = self.logq

        class ToQueue(logging.Handler):
            def emit(self, rec):
                msg = rec.getMessage()
                if rec.exc_info and self.level <= logging.DEBUG:
                    msg += "\n" + logging.Formatter().formatException(rec.exc_info)
                q.put((rec.levelno, time.strftime("%H:%M:%S", time.localtime(rec.created)) + "  " + msg))
        self.panel_log = ToQueue()
        self.panel_log.setLevel(logging.INFO)
        root.addHandler(self.panel_log)

        def hook(kind, value, tb):
            logging.getLogger("raidbot").error("Unexpected error", exc_info=(kind, value, tb))
        sys.excepthook = hook
        threading.excepthook = lambda a: hook(a.exc_type, a.exc_value, a.exc_traceback)

    def report_callback_exception(self, kind, value, tb):
        """Errors in button handlers: log the full details, show a short message."""
        log.error("Error in the window", exc_info=(kind, value, tb))
        messagebox.showerror("RaidBot", f"{value or kind.__name__}\n\nFull details are in logs\\debug.log "
                             "(Debug tab, Save debug report).", parent=self)

    def _drain_log(self):
        try:
            while True:
                lvl, msg = self.logq.get_nowait()
                tag = "err" if lvl >= logging.ERROR else ("warn" if lvl >= logging.WARNING else
                                                         ("dbg" if lvl < logging.INFO else ""))
                self.logtext.configure(state="normal")
                self.logtext.insert("end", msg + "\n", tag)
                self.logtext.see("end")
                self.logtext.configure(state="disabled")
        except queue.Empty:
            pass
        self.after(150, self._drain_log)

    def _tick(self):
        if not self.busy:
            self.refresh_tally()
        self.after(30000, self._tick)

    def wiz(self):
        from .wizard import Wizard
        return Wizard(self.root_dir)

    def save_cfg(self):
        configgen.save(self.P.config, self.cfg)

    def guard(self, fn, *a):
        """Run fn, turning any error into a friendly message box."""
        try:
            return fn(*a)
        except Exception as e:
            log.exception("error")
            messagebox.showerror("RaidBot", str(e) or e.__class__.__name__, parent=self)

    def grab_game(self, then):
        """Bring the game to the front, wait (5 s if 'capture in 5 s' is ticked), grab it, then call then(frame)."""
        try:
            win, vis = build(self.cfg, self.P)
            win.prepare()
        except Exception as e:
            log.exception("couldn't get the game window")
            messagebox.showerror("RaidBot", f"Couldn't get the game window:\n\n{e}\n\nThe Debug tab shows "
                                 "every open window and which one the bot would use.", parent=self)
            return
        delay = 5000 if getattr(self, "delay_var", None) is not None and self.delay_var.get() else 300
        if delay > 1000:
            self.head_status.configure(text="Capturing in 5 seconds...")

        def go():
            self.head_status.configure(text="Ready" if not self.busy else "Running")
            try:
                frame = vis.grab()
            except Exception as e:
                bring_front(self)
                messagebox.showerror("RaidBot", f"Couldn't capture the game: {e}", parent=self)
                return
            bring_front(self)
            self.guard(then, frame)
        self.after(delay, go)

    def _close(self):
        if self.busy and not messagebox.askyesno("RaidBot", "The bot is running. Stop it and quit?", parent=self):
            return
        STOP.set()
        self._hotkey(False)
        self.destroy()

    def refresh_all(self):
        self.refresh_accounts()
        self.refresh_setup()
        self.refresh_buttons()
        self.refresh_cb()
        self.refresh_tally()

    # ---- Run tab -------------------------------------------------------------------
    def _build_run(self):
        f = self.tabs["run"]
        top = ttk.Frame(f, padding=(PAD, PAD, PAD, 4))
        top.pack(fill="x")
        self.run_btns = [
            ttk.Button(top, text="Run everything", style="Big.TButton", command=lambda: self.start_run(None)),
            ttk.Button(top, text="Rewards only", style="Big.TButton", command=lambda: self.start_run("daily_rewards")),
            ttk.Button(top, text="Clan Boss only", style="Big.TButton", command=lambda: self.start_run("clan_boss")),
        ]
        for b in self.run_btns:
            b.pack(side="left", padx=(0, 6))
        self.stop_btn = ttk.Button(top, text="Stop  (F10)", style="Big.TButton", command=self.stop_run, state="disabled")
        self.stop_btn.pack(side="right")
        row = ttk.Frame(f, padding=(PAD, 4))
        row.pack(fill="x")
        ttk.Label(row, text="Accounts:").pack(side="left")
        self.run_acc = ttk.Combobox(row, state="readonly", width=20)
        self.run_acc.pack(side="left", padx=6)
        self.run_status = ttk.Label(row, text="Ready.", style="H.TLabel")
        self.run_status.pack(side="left", padx=16)
        ttk.Label(f, text="While it runs, the bot uses your mouse, so keep your hands off it. "
                          "Stop any time with F10, or by moving the mouse to the top-left corner of the screen.",
                  foreground=GREY, padding=(PAD, 0)).pack(anchor="w")

        body = ttk.Panedwindow(f, orient="horizontal")
        body.pack(fill="both", expand=True, padx=PAD, pady=PAD)
        logf = ttk.Labelframe(body, text=" Activity ", padding=6)
        self.logtext = tk.Text(logf, wrap="word", height=10, state="disabled", relief="flat",
                               font=("Consolas", 10), bg="#fbfbfc")
        sb = ttk.Scrollbar(logf, command=self.logtext.yview)
        self.logtext.configure(yscrollcommand=sb.set)
        self.logtext.tag_configure("err", foreground=RED)
        self.logtext.tag_configure("warn", foreground=ORANGE)
        self.logtext.tag_configure("dbg", foreground=GREY)
        self.logtext.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        body.add(logf, weight=3)

        tf = ttk.Labelframe(body, text=" Today's Clan Boss ", padding=6)
        cols = ("account", "damage", "target", "fights")
        self.tally_tree = ttk.Treeview(tf, columns=cols, show="headings", height=8, selectmode="browse")
        for c, w, t in [("account", 130, "Account"), ("damage", 80, "Damage"), ("target", 80, "Stop above"),
                        ("fights", 60, "Fights")]:
            self.tally_tree.heading(c, text=t)
            self.tally_tree.column(c, width=w, anchor="w" if c == "account" else "center")
        self.tally_tree.tag_configure("done", foreground=GREEN)
        self.tally_tree.pack(fill="both", expand=True)
        self.tally_note = ttk.Label(tf, text="", foreground=GREY, wraplength=330)
        self.tally_note.pack(anchor="w", pady=4)
        bb = ttk.Frame(tf)
        bb.pack(fill="x")
        ttk.Button(bb, text="Reset selected to 0", command=self.reset_tally).pack(side="left")
        ttk.Button(bb, text="Open logs folder", command=lambda: self.open_path(self.P.logs)).pack(side="right")
        body.add(tf, weight=2)

    def refresh_tally(self):
        t = make_tally(self.cfg, self.P)
        self.tally_tree.delete(*self.tally_tree.get_children())
        for acc in self.cfg["accounts"]:
            if not acc.get("clan_boss"):
                self.tally_tree.insert("", "end", values=(acc["name"], "off", "", ""))
                continue
            d = acc.get("cb_difficulty", "nightmare")
            key = f"{acc['name']}:{d}"
            dmg, target = t.get(key), configgen.account_target(self.cfg, acc)
            done = bool(target) and dmg > parse_amount(target)
            self.tally_tree.insert("", "end", iid=key, tags=("done",) if done else (),
                                   values=(f"{acc['name']} · {DIFFICULTY_LABELS[d]}", fmt_amount(dmg),
                                           target or "no limit", t.battles(key)))
        reset = datetime.now(timezone.utc).replace(hour=int(self.cfg["clan_boss"]["reset_utc_hour"]),
                                                   minute=0, second=0, microsecond=0).astimezone()
        self.tally_note.configure(text=f"Green = top chest reached. Resets daily at {reset:%H:%M} your time.")

    def reset_tally(self):
        sel = self.tally_tree.selection()
        if not sel or ":" not in sel[0]:
            return messagebox.showinfo("RaidBot", "Pick a Clan Boss row first.", parent=self)
        if messagebox.askyesno("RaidBot", f"Set today's damage for {sel[0]} back to 0?", parent=self):
            make_tally(self.cfg, self.P).set(sel[0], 0)
            self.refresh_tally()

    def _readiness(self, task):
        w = self.wiz()
        keys = ["templates"]
        if task in (None, "daily_rewards"):
            keys.append("targets")
        if task in (None, "clan_boss"):
            keys.append("routes")
        if len(self.cfg["accounts"]) > 1 and self.run_acc.get() in ("", "All accounts"):
            keys.append("accounts")
        if task in (None, "clan_boss"):
            keys.append("damage")
        names = {k: t for k, t, _ in w.steps}
        return [f"{names[k]}: {note}" for k in keys for done, note in [w.status(k)] if done is False]

    def start_run(self, task):
        if self.busy:
            return
        problems = self._readiness(task)
        if problems and not messagebox.askyesno(
                "Setup isn't finished", "These still need doing (Setup tab):\n\n• " + "\n• ".join(problems) +
                "\n\nRun anyway? Unfinished parts are skipped or may stop the run.", parent=self):
            return
        clan_boss = None
        if task is None and self.cfg["clan_boss"]["mode"] == "ask" and any(a.get("clan_boss") for a in self.cfg["accounts"]):
            clan_boss = messagebox.askyesno("RaidBot", "Fight the Demon Lord Clan Boss this run?", parent=self)
        account = None if self.run_acc.get() in ("", "All accounts") else self.run_acc.get()
        label = {None: "everything", "daily_rewards": "rewards", "clan_boss": "Clan Boss"}[task]

        def work():
            run_bot(self.cfg, self.P, account=account, task=task, clan_boss=clan_boss, unattended=True)
        self.background(f"Running {label}...", work, mark_test=True)

    def background(self, label, work, mark_test=False, then=None):
        """Run work() on a thread with the Stop button and F10 armed."""
        self.busy = True
        STOP.clear()
        for b in self.run_btns:
            b.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.run_status.configure(text=label, foreground=ORANGE)
        self.head_status.configure(text="Running")
        self.nb.select(self.tabs["run"])
        self._hotkey(True)
        log.info("---- %s ----", label.rstrip("."))

        def wrap():
            msg, ok = "Finished.", True
            try:
                work()
            except Stopped:
                msg, ok = "Stopped.", False
            except Exception as e:
                ok = False
                msg = ("Stopped (mouse moved to the corner)." if e.__class__.__name__ == "FailSafeException"
                       else f"Stopped: {e}")
                log.error(msg, exc_info=e.__class__.__name__ != "FailSafeException")
            self.after(0, self._finished, msg, ok and mark_test, then if ok else None)
        threading.Thread(target=wrap, daemon=True).start()

    def _finished(self, msg, mark_test, then=None):
        self.busy = False
        self._hotkey(False)
        for b in self.run_btns:
            b.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self.run_status.configure(text=msg, foreground=GREEN if msg == "Finished." else RED)
        self.head_status.configure(text="Ready")
        if mark_test:
            self.wiz().mark("test")
        self.refresh_all()
        bring_front(self)
        if then:
            then()

    def stop_run(self):
        STOP.set()
        self.run_status.configure(text="Stopping...", foreground=ORANGE)

    def _hotkey(self, on):
        try:
            if on and self.hotkey is None:
                from pynput import keyboard
                self.hotkey = keyboard.Listener(on_press=lambda k: STOP.set() if k == keyboard.Key.f10 else None)
                self.hotkey.start()
            elif not on and self.hotkey is not None:
                self.hotkey.stop()
                self.hotkey = None
        except Exception:
            self.hotkey = None

    # ---- Setup tab -------------------------------------------------------------------
    SETUP = [
        ("game", "Game window", "settings", "Pick the game window and the size to keep it at."),
        ("accounts", "Your accounts", "accounts", "Add each account, and record how you switch to it in Plarium Play."),
        ("cb_opts", "Clan Boss on or off", "cb", "Choose whether the Demon Lord is fought every run, asked about, or never."),
        ("templates", "Home screen basics", "buttons", "Two quick captures so the bot can always find its way home."),
        ("targets", "Reward buttons", "buttons", "Teach it what badges, Collect buttons and X's look like."),
        ("routes", "Clan Boss buttons", "cb", "Capture the buttons the bot presses for the Demon Lord."),
        ("damage", "Clan Boss damage reading", "cb", "Mark where the damage number is and teach it the digits."),
        ("test", "Test run", "run", "Try 'Rewards only' while you watch."),
        ("schedule", "Run every day (optional)", "settings", "Let Windows start the bot daily."),
    ]

    def _build_setup(self):
        f = self.tabs["setup"]
        tk.Label(f, text="Heads up: Plarium's terms don't allow automation tools, and accounts can be banned "
                         "for using them.", fg="#7a4b00", bg="#fff4dc", anchor="w", padx=10, pady=6,
                 wraplength=950, justify="left").pack(fill="x", padx=PAD, pady=(PAD, 4))
        ttk.Label(f, text="Work down the list. Each 'Open' takes you to where that step is done.",
                  padding=(PAD, 4)).pack(anchor="w")
        self.setup_box = ttk.Frame(f, padding=(PAD, 0))
        self.setup_box.pack(fill="both", expand=True)

    def _setup_missing(self):
        w = self.wiz()
        return any(w.status(k)[0] is False for k, *_ in self.SETUP if k not in ("schedule", "test"))

    def refresh_setup(self):
        for c in self.setup_box.winfo_children():
            c.destroy()
        w = self.wiz()
        first = True
        for i, (key, title, tab, hint) in enumerate(self.SETUP):
            done, note = w.status(key)
            row = ttk.Frame(self.setup_box, padding=(0, 6))
            row.pack(fill="x")
            status_icon(row, done).pack(side="left", padx=(0, 6))
            txt = ttk.Frame(row)
            txt.pack(side="left", fill="x", expand=True)
            ttk.Label(txt, text=f"{i + 1}.  {title}", font=("Segoe UI", 11, "bold")).pack(anchor="w")
            ttk.Label(txt, text=hint + (f"   ({note})" if note else ""), foreground=GREY).pack(anchor="w")
            style = "Accent.TButton" if done is False and first else "TButton"
            if done is False:
                first = False
            ttk.Button(row, text="Open", style=style, width=10,
                       command=lambda t=tab: self.nb.select(self.tabs[t])).pack(side="right")
            if key == "schedule" and done is False:
                ttk.Button(row, text="Skip", width=8, command=lambda: (self.wiz().mark("schedule"),
                                                                       self.refresh_setup())).pack(side="right", padx=6)
            ttk.Separator(self.setup_box).pack(fill="x")

    # ---- Accounts tab -------------------------------------------------------------------
    def _build_accounts(self):
        f = self.tabs["accounts"]
        ttk.Label(f, text="The bot works through these in order, starting with the one that's logged in.",
                  padding=(PAD, PAD, PAD, 4)).pack(anchor="w")
        cols = ("name", "rewards", "cb", "target", "switch")
        self.acc_tree = ttk.Treeview(f, columns=cols, show="headings", height=8, selectmode="browse")
        for c, w, t in [("name", 160, "Account"), ("rewards", 120, "Daily rewards"), ("cb", 170, "Clan Boss"),
                        ("target", 120, "Stop above"), ("switch", 240, "Switch to it")]:
            self.acc_tree.heading(c, text=t)
            self.acc_tree.column(c, width=w, anchor="w")
        self.acc_tree.pack(fill="x", padx=PAD)
        self.acc_tree.bind("<Double-1>", lambda e: self.edit_account())
        b = ttk.Frame(f, padding=PAD)
        b.pack(fill="x")
        ttk.Button(b, text="Add account...", style="Accent.TButton", command=lambda: self.edit_account(new=True)).pack(side="left")
        ttk.Button(b, text="Edit...", command=self.edit_account).pack(side="left", padx=6)
        ttk.Button(b, text="Remove", command=self.remove_account).pack(side="left")
        ttk.Button(b, text="Up", width=5, command=lambda: self.move_account(-1)).pack(side="left", padx=(16, 2))
        ttk.Button(b, text="Down", width=6, command=lambda: self.move_account(1)).pack(side="left")
        sw = ttk.Labelframe(f, text=" Switching accounts (uses Plarium Play, no passwords saved) ", padding=8)
        sw.pack(fill="x", padx=PAD, pady=(0, 6))
        ttk.Label(sw, wraplength=920, justify="left", text=(
            "1. Log every account in to Plarium Play yourself, so you can switch between them there.\n"
            "2. Pick an account above and press 'Record switch'. Do the clicks you'd normally do to switch to it "
            "(e.g. open Plarium Play, your profile, pick the account, Play), then press F8. Clicks anywhere on "
            "screen are recorded. The bot waits for the game to load by itself.\n"
            "Only needed with more than one account.")).pack(anchor="w")
        sb = ttk.Frame(sw)
        sb.pack(fill="x", pady=(6, 0))
        ttk.Button(sb, text="Record switch to this account...",
                   command=lambda: self.guard(self.record_switch)).pack(side="left")
        ttk.Button(sb, text="Test switch", command=lambda: self.guard(self.test_switch)).pack(side="left", padx=6)
        cur = ttk.Frame(f, padding=(PAD, 4))
        cur.pack(fill="x")
        ttk.Label(cur, text="Logged in to the game right now:").pack(side="left")
        self.cur_acc = ttk.Combobox(cur, state="readonly", width=20)
        self.cur_acc.pack(side="left", padx=6)
        self.cur_acc.bind("<<ComboboxSelected>>", lambda e: save_current_account(self.P, self.cur_acc.get()))
        ttk.Label(f, text="Tip: set up and SAVE your Clan Boss team on each account by hand once, with Auto on. "
                          "The bot presses Start with whatever team the game remembers.",
                  foreground=GREY, padding=(PAD, 8), wraplength=950).pack(anchor="w")

    def refresh_accounts(self):
        self.acc_tree.delete(*self.acc_tree.get_children())
        several = len(self.cfg["accounts"]) > 1
        for a in self.cfg["accounts"]:
            rec = routes.has(self.P.routes, routes.switch_name(a["name"]))
            sw = "recorded" if rec else ("not recorded yet" if several else "not needed (one account)")
            self.acc_tree.insert("", "end", iid=a["name"], values=(
                a["name"], "yes" if a.get("daily_rewards", True) else "no",
                DIFFICULTY_LABELS[a.get("cb_difficulty", "nightmare")] if a.get("clan_boss") else "off",
                (a.get("cb_target") or "no limit") if a.get("clan_boss") else "", sw))
        names = [a["name"] for a in self.cfg["accounts"]]
        self.cur_acc.configure(values=names)
        self.cur_acc.set(load_current_account(self.P) or "")
        self.run_acc.configure(values=["All accounts"] + names)
        if self.run_acc.get() not in ["All accounts"] + names:
            self.run_acc.set("All accounts")

    def _selected_account(self):
        sel = self.acc_tree.selection()
        return next((i for i, a in enumerate(self.cfg["accounts"]) if sel and a["name"] == sel[0]), None)

    def edit_account(self, new=False):
        i = None if new else self._selected_account()
        if not new and i is None:
            return messagebox.showinfo("RaidBot", "Pick an account in the list first.", parent=self)
        old = self.cfg["accounts"][i] if i is not None else {}
        taken = {a["name"] for a in self.cfg["accounts"]} - {old.get("name")}
        d = AccountDialog(self, old, taken)
        if not d.result:
            return
        acc = d.result
        if old.get("extra_tasks"):
            acc["extra_tasks"] = old["extra_tasks"]
        if old and old["name"] != acc["name"]:          # keep the recorded switch under the new name
            src = os.path.join(self.P.routes, routes.switch_name(old["name"]))
            dst = os.path.join(self.P.routes, routes.switch_name(acc["name"]))
            if os.path.isdir(src) and not os.path.exists(dst):
                try:
                    os.replace(src, dst)
                    rp = os.path.join(dst, "route.json")
                    with open(rp, encoding="utf-8") as fh:
                        data = json.load(fh)
                    data["name"] = routes.switch_name(acc["name"])
                    with open(rp, "w", encoding="utf-8") as fh:
                        json.dump(data, fh, indent=1)
                except OSError:
                    pass
        if i is None:
            self.cfg["accounts"].append(acc)
        else:
            self.cfg["accounts"][i] = acc
            if load_current_account(self.P) == old["name"]:
                save_current_account(self.P, acc["name"])
        self._accounts_changed()

    def remove_account(self):
        i = self._selected_account()
        if i is None:
            return
        if len(self.cfg["accounts"]) == 1:
            return messagebox.showinfo("RaidBot", "You need at least one account.", parent=self)
        if messagebox.askyesno("RaidBot", f"Remove {self.cfg['accounts'][i]['name']}?", parent=self):
            del self.cfg["accounts"][i]
            self._accounts_changed()

    def move_account(self, step):
        i = self._selected_account()
        if i is None or not 0 <= i + step < len(self.cfg["accounts"]):
            return
        a = self.cfg["accounts"]
        a[i], a[i + step] = a[i + step], a[i]
        self._accounts_changed()
        self.acc_tree.selection_set(a[i + step]["name"])

    def _picked_name(self):
        i = self._selected_account()
        if i is None:
            if len(self.cfg["accounts"]) == 1:
                return self.cfg["accounts"][0]["name"]
            messagebox.showinfo("RaidBot", "Pick an account in the list first.", parent=self)
            return None
        return self.cfg["accounts"][i]["name"]

    def record_switch(self):
        name = self._picked_name()
        if not name:
            return
        if RecordDialog(self, routes.switch_name(name), routes.switch_how(name), screen=True).result:
            save_current_account(self.P, name)
            self.wiz().mark("accounts")
        self.refresh_all()

    def test_switch(self):
        name = self._picked_name()
        if not name:
            return
        key = routes.switch_name(name)
        if not routes.has(self.P.routes, key):
            return messagebox.showinfo("RaidBot", f"Record the switch to {name} first.", parent=self)
        if not messagebox.askokcancel("Test switch", f"Switch to {name} now?\n\nStart from a different account, "
                                      "with Plarium Play the way it was when you recorded. Hands off the mouse "
                                      "until the game is back.", parent=self):
            return
        self.background(f"Switching to {name}...", lambda: play_route(self.cfg, self.P, key))

    def _accounts_changed(self):
        self.cfg["start_account"] = self.cfg["accounts"][0]["name"]
        if not load_current_account(self.P):
            save_current_account(self.P, self.cfg["accounts"][0]["name"])
        self.save_cfg()
        w = self.wiz()
        w.mark("accounts")
        w.mark("cb_opts")
        self.refresh_all()

    # ---- Buttons tab -------------------------------------------------------------------
    def _build_buttons(self):
        f = self.tabs["buttons"]
        top = ttk.Frame(f, padding=(PAD, PAD, PAD, 4))
        top.pack(fill="x")
        ttk.Button(top, text="Show what the bot sees", style="Big.TButton",
                   command=lambda: self.grab_game(self.show_scan)).pack(side="left")
        self.delay_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Wait 5 seconds before capturing (time to open a menu)",
                        variable=self.delay_var).pack(side="left", padx=16)
        self.btn_msg = ttk.Label(f, text="", foreground=GREEN, padding=(PAD, 0))
        self.btn_msg.pack(anchor="w")
        self.btn_scroll = ScrollFrame(f)
        self.btn_scroll.pack(fill="both", expand=True, padx=PAD, pady=(0, PAD))
        self._thumbs = []

    def refresh_buttons(self):
        sf = self.btn_scroll
        sf.clear()
        self._thumbs = []
        body = sf.body
        lib = make_targets(self.cfg, self.P)

        basics = ttk.Labelframe(body, text=" Home screen basics ", padding=8)
        basics.pack(fill="x", pady=(0, 8))
        for it in catalog.needed(self.cfg)[0]["items"]:
            row = ttk.Frame(basics, padding=(0, 4))
            row.pack(fill="x")
            path = os.path.join(self.P.templates, it["name"] + ".png")
            have = os.path.exists(path)
            status_icon(row, True if have else (None if it["situational"] else False)).pack(side="left")
            txt = ttk.Frame(row)
            txt.pack(side="left", fill="x", expand=True)
            nice = it["name"].replace("_", " ").capitalize() + ("  (optional)" if it["situational"] else "")
            ttk.Label(txt, text=nice, font=("Segoe UI", 10, "bold")).pack(anchor="w")
            ttk.Label(txt, text=it["what"], foreground=GREY, wraplength=560).pack(anchor="w")
            ttk.Button(row, text="Recapture" if have else "Capture", width=11,
                       command=lambda n=it["name"]: self.grab_game(lambda fr: self.capture_basic(n, fr))).pack(side="right")
            if have:
                ttk.Button(row, text="Test", width=7,
                           command=lambda n=it["name"]: self.grab_game(lambda fr: self.test_basic(n, fr))).pack(side="right", padx=4)
                img = cv2.imread(path)
                if img is not None:
                    ph, _ = photo(img, 140, 40)
                    self._thumbs.append(ph)
                    tk.Label(row, image=ph, relief="solid", borderwidth=1).pack(side="right", padx=8)

        for g, (title, what) in GROUPS.items():
            box = ttk.Labelframe(body, text=f" {title}  ·  {lib.count(g)} sample(s) " +
                                 ("(optional) " if g == "avoid" else ""), padding=8)
            box.pack(fill="x", pady=(0, 8))
            head = ttk.Frame(box)
            head.pack(fill="x")
            status_icon(head, True if lib.count(g) else (None if g == "avoid" else False)).pack(side="left")
            ttk.Label(head, text=what.replace("\n", " "), foreground=GREY, wraplength=640,
                      justify="left").pack(side="left", fill="x", expand=True)
            ttk.Button(head, text="+ Add sample", style="Accent.TButton", width=13,
                       command=lambda g=g: self.grab_game(lambda fr: self.add_sample(g, fr))).pack(side="right")
            strip = ttk.Frame(box)
            strip.pack(fill="x", pady=(6, 0))
            if not lib.count(g):
                ttk.Label(strip, text="None yet. Open a screen where one is showing, then press '+ Add sample'.",
                          foreground=ORANGE).pack(anchor="w")
            for name, img in lib.samples(g):
                cell = ttk.Frame(strip, padding=2)
                cell.pack(side="left", padx=(0, 8))
                ph, _ = photo(img, 120, 44)
                self._thumbs.append(ph)
                tk.Label(cell, image=ph, relief="solid", borderwidth=1).pack()
                ttk.Button(cell, text="Remove", width=9,
                           command=lambda g=g, n=name: self.remove_sample(g, n)).pack(pady=(2, 0))

    def capture_basic(self, name, frame):
        it = next(i for i in catalog.needed(self.cfg)[0]["items"] if i["name"] == name)
        box = BoxSelect(self, frame, name.replace("_", " ").capitalize(), it["what"] +
                        "\nDrag a TIGHT box around it, then press Save box.").result
        if box:
            tools.save_template(self.P.templates, name, frame, box)
            self.btn_msg.configure(text=f"Saved {name}.")
            self.refresh_buttons()
            self.refresh_setup()

    def test_basic(self, name, frame):
        _, vis = build(self.cfg, self.P)
        x, y, score = vis.match(name, frame)
        th = self.cfg["settings"]["match_threshold"]
        if score >= th:
            messagebox.showinfo("RaidBot", f"Found {name} on screen ({score:.0%} match).", parent=self)
        else:
            messagebox.showwarning("RaidBot", f"{name} isn't on this screen (best match {score:.0%}, needs "
                                   f"{th:.0%}).\nIf it IS showing, recapture it.", parent=self)

    def add_sample(self, group, frame):
        title, what = GROUPS[group]
        box = BoxSelect(self, frame, f"Add: {title}", what.replace("\n", " ") +
                        "\nDrag a TIGHT box around just the word or icon, then press Save box.").result
        if not box:
            return
        x, y, w, h = box
        lib = make_targets(self.cfg, self.P)
        lib.add(group, frame[y:y + h, x:x + w])
        n = len(lib.find(group, frame))
        self.btn_msg.configure(text=f"Saved. It now finds {n} {title.lower()} on that screen." +
                               ("  (A bigger box matches more reliably.)" if w < 12 or h < 8 else ""))
        if not lib.missing():
            self.wiz().mark("targets")
        self.refresh_buttons()
        self.refresh_setup()

    def remove_sample(self, group, name):
        if messagebox.askyesno("RaidBot", "Remove this sample?", parent=self):
            try:
                os.remove(os.path.join(self.P.targets, group, name + ".png"))
            except OSError:
                pass
            self.refresh_buttons()
            self.refresh_setup()

    def show_scan(self, frame):
        lib = make_targets(self.cfg, self.P)
        found = lib.scan(frame)
        lines = [f"Green = it will press ({len(found['press'])})   ·   grey = it will skip ({len(found['skipped'])})   ·   "
                 f"red = badge ({len(found['badge'])})   ·   blue = close ({len(found['close'])})   ·   "
                 f"purple = 'avoid' sign ({len(found['avoid'])})"]
        lines += [f"Skipping one at ({h.x}, {h.y}): {why}" for h, why in found["skipped"][:6]]
        if not any(found[k] for k in ("press", "skipped", "badge", "close")):
            lines.append("It doesn't recognise anything here. If something should be found, add a sample of it.")
        ImageView(self, "What the bot sees", draw_scan(frame, found), "\n".join(lines))

    # ---- Clan Boss tab -------------------------------------------------------------------
    def _build_cb(self):
        f = self.tabs["cb"]
        self.cb_scroll = ScrollFrame(f)
        self.cb_scroll.pack(fill="both", expand=True, padx=PAD, pady=PAD)
        self.cb_mode = tk.StringVar(value=self.cfg["clan_boss"]["mode"])

    def refresh_cb(self):
        sf = self.cb_scroll
        sf.clear()
        body = sf.body
        w = self.wiz()

        mode = ttk.Labelframe(body, text=" Fight the Demon Lord... ", padding=8)
        mode.pack(fill="x", pady=(0, 8))
        self.cb_mode.set(self.cfg["clan_boss"]["mode"])
        for val, txt in [("always", "Every run"), ("ask", "Ask me when I press 'Run everything'"),
                         ("never", "Never (rewards only)")]:
            ttk.Radiobutton(mode, text=txt, value=val, variable=self.cb_mode,
                            command=self.set_cb_mode).pack(side="left", padx=(0, 18))

        from . import cbbuttons
        bb = ttk.Labelframe(body, text=" Buttons: the bot finds these on screen and clicks them ", padding=8)
        bb.pack(fill="x", pady=(0, 8))
        diffs = cbbuttons.diffs_in_use(self.cfg)
        if not w.uses_cb():
            ttk.Label(bb, text="Nothing to capture: Clan Boss is off.", foreground=GREY).pack(anchor="w")
        else:
            ttk.Label(bb, wraplength=900, justify="left", text=(
                "None of your own clicks are recorded, so a jumpy trackpad can't spoil anything. For each button: "
                "go to that screen in the game, press Capture, and drag a box round the button on the screenshot. "
                "Fine-tune the box with the arrow keys (Shift + arrows changes its size), then press Enter. "
                "The bot scrolls by itself to find Clan Boss on the map and your difficulty in the list.")
                ).pack(anchor="w", pady=(0, 6))
            opts = ttk.Frame(bb)
            opts.pack(fill="x", pady=(0, 4))
            if getattr(self, "delay_var", None) is not None:
                ttk.Checkbutton(opts, text="Capture 5 seconds after pressing (time to open a menu)",
                                variable=self.delay_var).pack(side="left")
            ttk.Button(opts, text="Check all buttons", style="Accent.TButton",
                       command=self.check_buttons_ui).pack(side="right")
            health = load_health(self.P)
            for name, title, how in cbbuttons.buttons(diffs):
                have = self.vis_has(name)
                h = health.get(name)
                if have and h:
                    weak = h["score"] < float(self.cfg["settings"].get("button_threshold", 0.88)) + 0.04
                    how = f"{how}\nLast found {h['when']}, match {h['score']:.2f}" + ("  (weak: capture again)" if weak else "")
                row = ttk.Frame(bb, padding=(0, 3))
                row.pack(fill="x")
                status_icon(row, have).pack(side="left")
                ttk.Label(row, text=title, width=34).pack(side="left", padx=4)
                ttk.Label(row, text=how, foreground=GREY, wraplength=430, justify="left").pack(side="left", padx=4)
                ttk.Button(row, text="Capture again" if have else "Capture", width=13,
                           style="TButton" if have else "Accent.TButton",
                           command=lambda n=name, t=title, h=how: self.capture_cb_button(n, t, h)).pack(side="right")
                if have:
                    ttk.Button(row, text="Find", width=6,
                               command=lambda n=name: self.grab_game(lambda fr, n=n: self.find_cb_button(n, fr))
                               ).pack(side="right", padx=4)

        rb = ttk.Labelframe(body, text=" Or: recorded routes (replays your own clicks; the old way) ", padding=8)
        rb.pack(fill="x", pady=(0, 8))
        self.cb_method = tk.StringVar(value=self.cfg["clan_boss"].get("method", "buttons"))
        mrow = ttk.Frame(rb)
        mrow.pack(fill="x", pady=(0, 4))
        ttk.Label(mrow, text="Use:").pack(side="left")
        for val, txt in [("buttons", "Buttons (recommended)"), ("routes", "Recorded routes")]:
            ttk.Radiobutton(mrow, text=txt, value=val, variable=self.cb_method,
                            command=self.set_cb_method).pack(side="left", padx=(8, 8))
        todo = w.routes_needed()
        if not todo:
            ttk.Label(rb, text="Nothing to record: Clan Boss is off.",
                      foreground=GREY).pack(anchor="w")
        for key, title, done in todo:
            row = ttk.Frame(rb, padding=(0, 4))
            row.pack(fill="x")
            status_icon(row, done).pack(side="left")
            ttk.Label(row, text=title).pack(side="left", padx=4)
            ttk.Button(row, text="Record again" if done else "Record", width=13,
                       style="TButton" if done else "Accent.TButton",
                       command=lambda k=key: self.guard(self.record, k)).pack(side="right")
            if done:
                play = "cb_fight" if key == "cb_fight" else key
                ttk.Button(row, text="Replay", width=9,
                           command=lambda k=play: self.replay(k)).pack(side="right", padx=4)
        ttk.Label(rb, text="Routes are tied to the game window size. Before recording, set up and save your "
                           "team and turn Auto on.", foreground=GREY, wraplength=900).pack(anchor="w", pady=(6, 0))

        db = ttk.Labelframe(body, text=" Damage reading ", padding=8)
        db.pack(fill="x", pady=(0, 8))
        done, note = w.status("damage")
        row = ttk.Frame(db)
        row.pack(fill="x")
        status_icon(row, done).pack(side="left")
        ttk.Label(row, text=note or "", font=("Segoe UI", 10, "bold")).pack(side="left", padx=4)
        ttk.Label(db, text="Do these while a Clan Boss results screen is showing in the game.",
                  foreground=GREY).pack(anchor="w", pady=4)
        bb = ttk.Frame(db)
        bb.pack(fill="x")
        ttk.Button(bb, text="Mark damage box", command=lambda: self.grab_game(self.mark_damage)).pack(side="left")
        ttk.Button(bb, text="Teach digits", command=lambda: self.grab_game(self.teach_digits)).pack(side="left", padx=6)
        ttk.Button(bb, text="Test reading", command=lambda: self.grab_game(self.test_read)).pack(side="left")

    def vis_has(self, name):
        return os.path.exists(os.path.join(self.P.templates, name + ".png"))

    def set_cb_method(self):
        self.cfg["clan_boss"]["method"] = self.cb_method.get()
        self.save_cfg()
        self.refresh_all()

    def capture_cb_button(self, name, title, how):
        self.grab_game(lambda fr: self._save_cb_button(name, title, how, fr))

    def _save_cb_button(self, name, title, how, frame):
        from . import cbbuttons
        from .recorder import runner_up, detail
        while True:
            box = BoxSelect(self, frame, "Capture: " + title, how).result
            if not box:
                return
            x, y, bw, bh = box
            crop = frame[y:y + bh, x:x + bw]
            problem = ""
            if detail(crop) < 0.01 and float(crop.std()) < 12:
                problem = "That box is nearly one plain colour, so the bot couldn't tell it apart from other things."
            else:
                try:
                    if runner_up(frame, crop, (x, y)) >= 0.82:
                        problem = ("Something else on this screen looks almost the same as that box (for example "
                                   "NIGHTMARE inside ULTRA-NIGHTMARE).")
                except Exception:
                    pass
            if problem and messagebox.askyesno("Box it again?", problem + "\n\nDraw a bigger box that takes in more "
                                               "of the button? (No = save it anyway)", parent=self):
                continue
            break
        tools.save_template(self.P.templates, name, frame, box)
        cbbuttons.save_pos(self.P.templates, name, box, frame.shape[1::-1])
        log.info("Captured %s", title)
        self.refresh_all()

    def check_buttons_ui(self):
        from . import cbbuttons
        if self.busy:
            return
        gone = cbbuttons.missing(self.cfg, self.P.templates)
        if len(gone) == len(cbbuttons.buttons(cbbuttons.diffs_in_use(self.cfg))):
            return messagebox.showinfo("RaidBot", "Capture the buttons first.", parent=self)
        if not messagebox.askokcancel(
                "Check all buttons", "The bot goes from the home screen to the Demon Lord page for each "
                "difficulty you use, finding every button on the way. It doesn't fight.\n\nStart with the game "
                "open, and keep your hands off the mouse until it's back home.", parent=self):
            return
        box = {}

        def work():
            box["result"] = check_buttons(self.cfg, self.P)
        self.background("Checking the Demon Lord buttons...", work,
                        then=lambda: self.show_button_check(box.get("result") or {}))

    def show_button_check(self, result):
        from . import cbbuttons
        titles = {n: (t, h) for n, t, h in cbbuttons.buttons(cbbuttons.diffs_in_use(self.cfg))}
        d = tk.Toplevel(self)
        d.title("Button check")
        bad = [n for n, (st, _, _) in result.items() if st in ("missing", "weak")]
        ttk.Label(d, font=("Segoe UI", 12, "bold"), text=(
            "All buttons were found." if not bad else f"{len(bad)} button(s) need capturing again.")
            ).pack(anchor="w", padx=PAD, pady=(PAD, 2))
        ttk.Label(d, foreground=GREY, wraplength=760, text=(
            "Double-click a row to capture that button again. Start, the results screen and leaving it "
            "only appear during a fight, so they're checked on real runs.")).pack(anchor="w", padx=PAD)
        tree = ttk.Treeview(d, columns=("button", "result", "details"), show="headings",
                            height=min(12, max(4, len(result))), selectmode="browse")
        for c, w, t in [("button", 230, "Button"), ("result", 100, "Result"), ("details", 450, "Details")]:
            tree.heading(c, text=t)
            tree.column(c, width=w, anchor="w")
        tree.tag_configure("missing", foreground=RED)
        tree.tag_configure("weak", foreground=ORANGE)
        tree.tag_configure("ok", foreground=GREEN)
        tree.tag_configure("unchecked", foreground=GREY)
        label = {"ok": "OK", "weak": "Weak", "missing": "Problem", "unchecked": "Not checked"}
        for name, (st, _, note) in result.items():
            tree.insert("", "end", iid=name, tags=(st,), values=(titles.get(name, (name,))[0], label[st], note))
        tree.pack(fill="both", expand=True, padx=PAD, pady=8)

        def again(_e=None):
            sel = tree.selection()
            if sel and sel[0] in titles:
                d.destroy()
                t, h = titles[sel[0]]
                self.nb.select(self.tabs["cb"])
                messagebox.showinfo("RaidBot", f"Go to the screen with '{t}' in the game, then press OK.", parent=self)
                self.capture_cb_button(sel[0], t, h)
        tree.bind("<Double-1>", again)
        b = ttk.Frame(d)
        b.pack(fill="x", padx=PAD, pady=(0, PAD))
        ttk.Button(b, text="Close", command=d.destroy).pack(side="right")
        ttk.Button(b, text="Capture selected again", command=again).pack(side="right", padx=6)
        for n, (st, sc, note) in result.items():
            log.log(logging.WARNING if st in ("missing", "weak") else logging.INFO,
                    "  %s: %s (%s)", titles.get(n, (n,))[0], label[st], note)
        modal(d, self)

    def find_cb_button(self, name, frame):
        win, vis = build(self.cfg, self.P)
        img, lines = _mark_view(frame, vis, [name])
        x, y, score = vis.match(name, frame)
        if score < vis.threshold:
            lines.append("Not on this screen. If it should be, capture it again. (If it's further down a list or "
                         "along the map, that's fine: the bot scrolls to find it.)")
        ImageView(self, "Find: " + name, img, "\n".join(lines))

    def set_cb_mode(self):
        self.cfg["clan_boss"]["mode"] = self.cb_mode.get()
        self.save_cfg()
        self.wiz().mark("cb_opts")
        self.refresh_all()

    HOW = {
        "cb_fight": "Start on the Demon Lord page that has the Battle button.\n"
                    "Press Battle, then Start, and press F8 right after clicking Start.",
        "cb_return": "From the results screen, click back to the Demon Lord page with the Battle button, "
                     "then press F8.",
    }

    def record(self, key):
        if key.startswith("cb_open_"):
            RecordDialog(self, key, f"Start on the home screen. Go to the Demon Lord "
                                    f"{DIFFICULTY_LABELS[key[8:]]} page: the one with the Battle button.\n"
                                    "Press F8 once you're there. Don't press Battle.")
        elif key == "cb_fight":
            if RecordDialog(self, "cb_fight", self.HOW["cb_fight"]).result:
                if messagebox.askokcancel("Let the fight finish", "Let the fight play out. When the RESULTS "
                                          "screen is showing in the game, click OK.", parent=self):
                    self.grab_game(self._after_fight)
                    return
        self.refresh_all()

    def _after_fight(self, frame):
        box = BoxSelect(self, frame, "Results screen marker",
                        "Drag a box around something that's ALWAYS on the results screen, like its title. "
                        "Not the damage number.").result
        if box:
            tools.save_template(self.P.templates, "cb_results", frame, box)
        if self.wiz().status("damage")[0] is False and messagebox.askyesno(
                "RaidBot", "Set up damage reading now, while the results screen is showing?", parent=self):
            self.mark_damage(frame)
        RecordDialog(self, "cb_return", self.HOW["cb_return"])
        self.refresh_all()

    def _damage_crop(self, frame):
        reg = tools.load_regions(self.P.regions).get("cb_damage_region")
        if not reg:
            messagebox.showinfo("RaidBot", "Mark the damage box first.", parent=self)
            return None
        x, y, w, h = reg
        return frame[y:y + h, x:x + w]

    def mark_damage(self, frame):
        box = BoxSelect(self, frame, "Damage number",
                        "Drag a box around the damage NUMBER only (not the label), with a little room "
                        "so longer numbers still fit.").result
        if not box:
            return
        tools.save_region(self.P.regions, "cb_damage_region", box)
        self.teach_digits(frame)

    def teach_digits(self, frame, ask_all=False):
        crop = self._damage_crop(frame)
        if crop is None:
            return
        reader = make_reader(self.cfg, self.P)
        DigitTeacher(self, reader, crop, ask_all=ask_all)
        text, value = tools.read_preview(reader, crop)
        if value is None:
            if not ask_all and messagebox.askyesno("RaidBot", f"It reads '{text}', which isn't a number yet. "
                                                   "Go through every character?", parent=self):
                return self.teach_digits(frame, ask_all=True)
        elif not messagebox.askyesno("RaidBot", f"It reads {tools.describe_value(value)}.\n\n"
                                     "Is that the damage shown in the game?", parent=self):
            if not ask_all:
                return self.teach_digits(frame, ask_all=True)
            messagebox.showinfo("RaidBot", "Try ticking 'Damage number is light text on a dark background' in Settings → Advanced, then "
                                "teach the digits again.", parent=self)
        miss = tools.missing_digits(reader)
        if value is not None and miss:
            messagebox.showinfo("RaidBot", f"Digits it hasn't seen yet: {' '.join(miss)}. Teach them from a later "
                                "fight. Until then it stops the Clan Boss safely if it meets one.", parent=self)
        self.refresh_all()

    def test_read(self, frame):
        crop = self._damage_crop(frame)
        if crop is not None:
            text, value = tools.read_preview(make_reader(self.cfg, self.P), crop)
            messagebox.showinfo("RaidBot", f"It reads '{text}' → {tools.describe_value(value)}", parent=self)

    def replay(self, key):
        if not messagebox.askokcancel("Replay", f"Replay '{routes.title(key)}'?\n\nGo to the screen it starts "
                                      "from first. Hands off the mouse while it plays.", parent=self):
            return
        self.background(f"Replaying {routes.title(key)}...", lambda: play_route(self.cfg, self.P, key))

    # ---- Debug tab -------------------------------------------------------------------
    def _build_debug(self):
        sf = ScrollFrame(self.tabs["debug"])
        sf.pack(fill="both", expand=True, padx=PAD, pady=PAD)
        body = sf.body
        ttk.Label(body, text="Use this when something goes wrong: see which window the bot uses, what it sees, "
                             "and save a report you can share.", foreground=GREY).pack(anchor="w", pady=(0, 8))

        wb = ttk.Labelframe(body, text=" Windows: which one is the game? ", padding=8)
        wb.pack(fill="x", pady=(0, 8))
        self.dbg_win_note = ttk.Label(wb, text="", font=("Segoe UI", 10, "bold"))
        self.dbg_win_note.pack(anchor="w")
        cols = ("title", "program", "size", "game")
        self.win_tree = ttk.Treeview(wb, columns=cols, show="headings", height=7, selectmode="browse")
        for c, w, t in [("title", 430, "Window title"), ("program", 170, "Program"), ("size", 110, "Size"),
                        ("game", 170, "")]:
            self.win_tree.heading(c, text=t)
            self.win_tree.column(c, width=w, anchor="w")
        self.win_tree.pack(fill="x", pady=6)
        bb = ttk.Frame(wb)
        bb.pack(fill="x")
        ttk.Button(bb, text="Refresh", command=self.refresh_windows).pack(side="left")
        ttk.Button(bb, text="Use selected window as the game", command=self.use_window).pack(side="left", padx=6)
        self.all_windows = tk.BooleanVar(value=False)
        ttk.Checkbutton(bb, text="Show all windows", variable=self.all_windows,
                        command=self.refresh_windows).pack(side="left", padx=10)

        vb = ttk.Labelframe(body, text=" What the bot sees ", padding=8)
        vb.pack(fill="x", pady=(0, 8))
        ttk.Label(vb, text="Brings the game forward and shows the bot's screenshot, with where it finds your "
                           "home-screen captures (green = found, red = not).", foreground=GREY,
                  wraplength=900).pack(anchor="w")
        bb = ttk.Frame(vb)
        bb.pack(fill="x", pady=(6, 0))
        ttk.Button(bb, text="Show what the bot sees", command=lambda: self.grab_game(self.debug_view)).pack(side="left")
        ttk.Button(bb, text="Check mouse lines up", command=lambda: self.guard(self.point_corners)).pack(side="left", padx=6)
        ttk.Label(bb, text="(moves the mouse round the game's corners, no clicks)", foreground=GREY).pack(side="left")

        lb = ttk.Labelframe(body, text=" Logs and reports ", padding=8)
        lb.pack(fill="x", pady=(0, 8))
        self.verbose = tk.BooleanVar(value=bool(self.cfg["settings"].get("debug_log")))
        ttk.Checkbutton(lb, text="Show detailed (debug) messages in the Activity log", variable=self.verbose,
                        command=self.set_verbose).pack(anchor="w")
        ttk.Label(lb, text="Everything, including full error details, is always written to logs\\debug.log.",
                  foreground=GREY).pack(anchor="w")
        bb = ttk.Frame(lb)
        bb.pack(fill="x", pady=(6, 0))
        ttk.Button(bb, text="Save debug report", style="Accent.TButton",
                   command=lambda: self.guard(self.debug_report)).pack(side="left")
        ttk.Button(bb, text="Open logs folder", command=lambda: self.open_path(self.P.logs)).pack(side="left", padx=6)
        ttk.Label(lb, text="The report is a zip with your logs, settings, recent failure screenshots and the info "
                           "below. No passwords (RaidBot doesn't have any). It includes your account nicknames.",
                  foreground=GREY, wraplength=900).pack(anchor="w", pady=(6, 0))

        ub = ttk.Labelframe(body, text=" Updates ", padding=8)
        ub.pack(fill="x", pady=(0, 8))
        self.update_note = ttk.Label(ub, text="")
        self.update_note.pack(anchor="w")
        row = ttk.Frame(ub)
        row.pack(fill="x", pady=(6, 0))
        ttk.Label(row, text="GitHub repository:").pack(side="left")
        self.repo_var = tk.StringVar(value=self.cfg["settings"].get("update_repo", ""))
        ttk.Entry(row, textvariable=self.repo_var, width=34).pack(side="left", padx=6)
        ttk.Label(row, text="e.g. yourname/RaidBot (blank = the built-in one)", foreground=GREY).pack(side="left")
        ttk.Button(ub, text="Check for updates", command=self._check_now).pack(anchor="w", pady=(6, 0))

        ib = ttk.Labelframe(body, text=" System ", padding=8)
        ib.pack(fill="x")
        self.sysinfo = tk.Text(ib, height=11, wrap="word", font=("Consolas", 9), relief="flat", bg="#fbfbfc")
        self.sysinfo.pack(fill="x")
        if self.verbose.get():
            self.panel_log.setLevel(logging.DEBUG)

    def _tab_changed(self, _e=None):
        try:
            if self.nb.select() == str(self.tabs["debug"]):
                self.refresh_debug()
        except Exception:
            log.exception("debug tab")

    def refresh_debug(self):
        self.refresh_windows()
        self.sysinfo.configure(state="normal")
        self.sysinfo.delete("1.0", "end")
        self.sysinfo.insert("end", system_info(self))
        self.sysinfo.configure(state="disabled")
        from .version import VERSION
        from . import updater
        updater.OVERRIDE = self.cfg["settings"].get("update_repo", "")
        r = updater.repo()
        self.update_note.configure(text=f"This is version {VERSION}." + (
            f" Updates come from github.com/{r}." if r else " Updates aren't set up yet: enter the repository below."))

    def refresh_windows(self):
        self.win_tree.delete(*self.win_tree.get_children())
        try:
            from .window import list_windows
            wins = list_windows()
            win, _ = build(self.cfg, self.P)
            used = win.hwnd()
            used = used.value if used is not None else None
        except Exception as e:
            self.dbg_win_note.configure(text=f"Can't list windows here: {e}", foreground=RED)
            return
        shown = 0
        for h, t, exe, (w, hh), game in wins:
            if not (self.all_windows.get() or game or "raid" in t.lower() or h == used):
                continue
            mark = "<- the bot uses this" if h == used else ("looks like the game" if game else "not the game")
            self.win_tree.insert("", "end", iid=str(h), values=(t, exe or "?", f"{w} x {hh}", mark))
            shown += 1
        title = self.cfg["game"]["window_title"]
        if used:
            found = win.found_title
            self.dbg_win_note.configure(foreground=GREEN, text=(
                f"Game window found: '{found or title}'" + (f" (saved name was '{title}')" if found else "")))
        else:
            self.dbg_win_note.configure(foreground=RED, text=(
                f"No game window found (looking for '{title}'). Start the game, then press Refresh."))
        if not shown:
            self.win_tree.insert("", "end", values=("(no matching windows: tick 'Show all windows')", "", "", ""))

    def use_window(self):
        sel = self.win_tree.selection()
        if not sel:
            return messagebox.showinfo("RaidBot", "Pick a window in the list first.", parent=self)
        title, exe, *_ = self.win_tree.item(sel[0], "values")
        from .window import bad_title, is_game
        if bad_title(title) or not is_game(title, exe):
            if not messagebox.askyesno("RaidBot", f"'{title}' ({exe}) doesn't look like the game. Use it anyway?",
                                       parent=self):
                return
        self.cfg["game"]["window_title"] = title
        self.save_cfg()
        self.sv["title"].set(title)
        self.wiz().mark("game")
        log.info("Game window set to '%s'", title)
        self.refresh_windows()
        self.refresh_all()

    def debug_view(self, frame):
        win, vis = build(self.cfg, self.P)
        x, y, w, h = win.client_rect()
        img, lines = _mark_view(frame, vis, [self.cfg["settings"].get("home_marker", "home_marker"),
                                             "back_button", "popup_close", "cb_results"])
        g = self.cfg["game"]
        info = [f"Game area: {w} x {h} at screen ({x}, {y}). Setting: {g['width']} x {g['height']}" +
                ("" if (w, h) == (g["width"], g["height"]) else "   <- DIFFERENT: press 'Resize game now' on Settings")]
        if frame.mean() < 8:
            info.append("The picture is almost black: the game may be minimised, covered, or using fullscreen. "
                        "Use windowed mode.")
        for ln in info + lines:
            log.debug("view: %s", ln)
        ImageView(self, "What the bot sees", img, "\n".join(info + lines))

    def point_corners(self):
        import pyautogui
        win, vis = build(self.cfg, self.P)
        win.prepare()
        x, y, w, h = win.client_rect()
        log.info("Moving the mouse round the game area (%d, %d) %dx%d", x, y, w, h)
        for px, py in [(10, 10), (w - 10, 10), (w - 10, h - 10), (10, h - 10), (w // 2, h // 2)]:
            pyautogui.moveTo(x + px, y + py, duration=0.35)
            time.sleep(0.25)
        messagebox.showinfo("RaidBot", "Did the mouse go to the 4 corners of the game picture, then its middle?\n\n"
                            "If it was off, check Windows display scaling and that the game is in windowed mode, "
                            "then save a debug report.", parent=self)

    def set_verbose(self):
        on = bool(self.verbose.get())
        self.panel_log.setLevel(logging.DEBUG if on else logging.INFO)
        self.cfg["settings"]["debug_log"] = on
        self.save_cfg()
        log.info("Detailed messages %s", "on" if on else "off")

    def open_path(self, path):
        os.makedirs(path, exist_ok=True)
        try:
            os.startfile(path)
        except AttributeError:
            subprocess.Popen(["xdg-open", path])

    def debug_report(self):
        import glob
        import zipfile
        from .window import list_windows
        stamp = time.strftime("%Y%m%d_%H%M%S")
        path = os.path.join(self.P.logs, f"debug_report_{stamp}.zip")
        try:
            wins = "\n".join(f"{'GAME ' if g else '     '}{t!r}  {exe}  {w}x{h}"
                             for _, t, exe, (w, h), g in list_windows())
        except Exception as e:
            wins = f"(couldn't list windows: {e})"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("system.txt", system_info(self) + "\n\nWindows:\n" + wins)
            for f in glob.glob(os.path.join(self.P.logs, "*.log*")):
                z.write(f, "logs/" + os.path.basename(f))
            for f in sorted(glob.glob(os.path.join(self.P.logs, "fail_*.png")))[-15:]:
                z.write(f, "screenshots/" + os.path.basename(f))
            if os.path.exists(self.P.config):
                z.write(self.P.config, "config.yaml")
            for f in glob.glob(os.path.join(self.P.state, "*")):
                if os.path.isfile(f):
                    z.write(f, "state/" + os.path.basename(f))
            for n in routes.names(self.P.routes):
                z.write(os.path.join(self.P.routes, n, "route.json"), f"recordings/{n}.json")
            caps = sorted(os.listdir(self.P.templates)) if os.path.isdir(self.P.templates) else []
            z.writestr("captures.txt", "\n".join(caps))
        log.info("Debug report saved: %s", path)
        if messagebox.askyesno("RaidBot", f"Saved:\n{path}\n\nOpen the folder?", parent=self):
            self.open_path(self.P.logs)

    def _check_now(self):
        self.cfg["settings"]["update_repo"] = self.repo_var.get().strip()
        self.save_cfg()
        self.check_updates(quiet=False)

    def check_updates(self, quiet=True):
        from . import updater
        updater.OVERRIDE = self.cfg["settings"].get("update_repo", "")
        if not updater.repo():
            if not quiet:
                messagebox.showinfo("RaidBot", "Enter your GitHub repository first (Debug tab, Updates), "
                                    "e.g. yourname/RaidBot.", parent=self)
            return
        if self.busy:
            return
        q = queue.Queue()

        def work():
            try:
                q.put(("ok", updater.check(self.root_dir)))
            except Exception as e:
                q.put(("err", e))
        threading.Thread(target=work, daemon=True).start()

        def done():
            try:
                kind, val = q.get_nowait()
            except queue.Empty:
                return self.after(300, done)
            if kind == "err":
                log.debug("update check failed: %s", val)
                if not quiet:
                    messagebox.showwarning("RaidBot", str(val), parent=self)
                return
            newer, mine, theirs = val
            if not newer:
                if not quiet:
                    messagebox.showinfo("RaidBot", f"You have the latest version ({mine}).", parent=self)
                return
            if messagebox.askyesno("Update available", f"RaidBot {theirs} is available (you have {mine}).\n\n"
                                   "Update now? Your settings, captures and recordings are kept.", parent=self):
                self.install_update()
        done()

    def install_update(self):
        from . import updater
        before = updater.requirements(self.root_dir)

        def work():
            log.info(updater.update(self.root_dir))
            if updater.requirements(self.root_dir) != before:
                log.info("Installing new add-ons...")
                updater.install_packages(self.root_dir)

        def after_ok():
            if messagebox.askyesno("RaidBot", "Updated. Restart RaidBot now to use the new version?", parent=self):
                exe = sys.executable
                if exe.lower().endswith("python.exe") and os.path.exists(exe[:-10] + "pythonw.exe"):
                    exe = exe[:-10] + "pythonw.exe"
                subprocess.Popen([exe, os.path.join(self.root_dir, "app.py")], cwd=self.root_dir)
                self._close()
        self.background("Updating RaidBot...", work, then=after_ok)

    # ---- Settings tab -------------------------------------------------------------------
    def _build_settings(self):
        sf = ScrollFrame(self.tabs["settings"])
        sf.pack(fill="both", expand=True, padx=PAD, pady=PAD)
        body = sf.body
        g = self.cfg["game"]
        self.sv = {
            "title": tk.StringVar(value=g["window_title"]),
            "size": tk.StringVar(value=f"{g['width']} x {g['height']}"),
            "launch": tk.StringVar(value=g.get("launch_command", "")),
            "close": tk.BooleanVar(value=g.get("close_when_done", False)),
            "time": tk.StringVar(value=self._default_time()),
            "pause": tk.DoubleVar(value=self.cfg["settings"]["click_pause"]),
            "clicks": tk.IntVar(value=self.cfg["rewards"]["max_clicks"]),
            "rthresh": tk.DoubleVar(value=self.cfg["rewards"]["threshold"]),
            "invert": tk.BooleanVar(value=self.cfg["ocr"]["invert"]),
        }
        game = ttk.Labelframe(body, text=" Game window ", padding=8)
        game.pack(fill="x", pady=(0, 8))
        ttk.Label(game, text="Open the game in WINDOWED mode, then pick its window.").grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(game, text="Window").grid(row=1, column=0, sticky="w", pady=4)
        self.title_box = ttk.Combobox(game, textvariable=self.sv["title"], width=44)
        self.title_box.grid(row=1, column=1, sticky="w", padx=6)
        ttk.Button(game, text="Refresh list", command=self.refresh_titles).grid(row=1, column=2, sticky="w")
        ttk.Label(game, text="Size").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Combobox(game, textvariable=self.sv["size"], state="readonly", width=16,
                     values=["1280 x 720", "1600 x 900", "1920 x 1080"]).grid(row=2, column=1, sticky="w", padx=6)
        ttk.Button(game, text="Resize the game now", command=self.resize_game).grid(row=2, column=2, sticky="w")
        ttk.Label(game, text="Changing the size means re-recording routes and recapturing buttons.",
                  foreground=GREY).grid(row=3, column=1, columnspan=2, sticky="w", padx=6)
        ttk.Label(game, text="Start the game with").grid(row=4, column=0, sticky="w", pady=4)
        ttk.Entry(game, textvariable=self.sv["launch"], width=60).grid(row=4, column=1, sticky="w", padx=6)
        ttk.Button(game, text="Find Plarium Play", command=self.find_plarium).grid(row=4, column=2, sticky="w")
        ttk.Label(game, text="Optional. Lets scheduled runs start the game. Blank = the game must already be open.",
                  foreground=GREY).grid(row=5, column=1, columnspan=2, sticky="w", padx=6)
        ttk.Checkbutton(game, text="Close the game when the bot finishes",
                        variable=self.sv["close"]).grid(row=6, column=1, sticky="w", padx=6, pady=4)

        sch = ttk.Labelframe(body, text=" Run every day ", padding=8)
        sch.pack(fill="x", pady=(0, 8))
        ttk.Label(sch, text="Windows starts the bot at this time each day. The PC must be on and logged in.").grid(
            row=0, column=0, columnspan=4, sticky="w")
        ttk.Label(sch, text="Time (24h)").grid(row=1, column=0, sticky="w", pady=6)
        ttk.Entry(sch, textvariable=self.sv["time"], width=8).grid(row=1, column=1, sticky="w", padx=6)
        ttk.Button(sch, text="Create / update daily run", style="Accent.TButton",
                   command=self.create_schedule).grid(row=1, column=2, padx=6)
        ttk.Button(sch, text="Remove", command=self.remove_schedule).grid(row=1, column=3)
        self.sched_status = ttk.Label(sch, text="", foreground=GREY)
        self.sched_status.grid(row=2, column=0, columnspan=4, sticky="w")

        adv = ttk.Labelframe(body, text=" Advanced ", padding=8)
        adv.pack(fill="x", pady=(0, 8))
        rows = [("Pause after each click (seconds)", ttk.Spinbox(adv, from_=0.3, to=5, increment=0.1, width=7,
                                                                  textvariable=self.sv["pause"])),
                ("Most clicks per account when collecting", ttk.Spinbox(adv, from_=10, to=500, increment=10, width=7,
                                                                         textvariable=self.sv["clicks"])),
                ("How strict button matching is (0.70-0.95)", ttk.Spinbox(adv, from_=0.6, to=0.98, increment=0.01,
                                                                           width=7, textvariable=self.sv["rthresh"]))]
        for i, (label, w) in enumerate(rows):
            ttk.Label(adv, text=label).grid(row=i, column=0, sticky="w", pady=3)
            w.grid(row=i, column=1, sticky="w", padx=6)
        ttk.Label(adv, text="Higher = fewer wrong matches but may miss buttons. Check with 'Show what the bot sees'.",
                  foreground=GREY).grid(row=2, column=2, sticky="w")
        ttk.Checkbutton(adv, text="Damage number is light text on a dark background",
                        variable=self.sv["invert"]).grid(row=3, column=0, columnspan=2, sticky="w", pady=3)
        ttk.Button(body, text="Save settings", style="Big.TButton", command=self.save_settings).pack(anchor="w", pady=4)
        self.refresh_titles(quiet=True)
        self.refresh_schedule()

    def _default_time(self):
        t = datetime.now(timezone.utc).replace(hour=int(self.cfg["clan_boss"]["reset_utc_hour"]), minute=20,
                                               second=0, microsecond=0).astimezone()
        return f"{t:%H:%M}"

    def refresh_titles(self, quiet=False):
        try:
            from .window import game_window_titles
            titles = game_window_titles()
        except Exception:
            titles = []
        self.title_box.configure(values=titles)
        if titles and self.sv["title"].get() not in titles:
            self.sv["title"].set(titles[0])
        if not quiet and not titles:
            messagebox.showinfo("RaidBot", "The game window isn't open. Start Raid, then press Refresh list. "
                                "(The Debug tab lists every window if it still isn't found.)", parent=self)

    def find_plarium(self):
        p = os.path.expandvars(r"%LOCALAPPDATA%\PlariumPlay\PlariumPlay.exe")
        if os.path.exists(p):
            self.sv["launch"].set(f'"{p}" --args -gameid=101 -tray-start')
        else:
            messagebox.showinfo("RaidBot", "Plarium Play wasn't found in the usual place. Right-click your Raid "
                                "desktop shortcut → Properties, and copy the 'Target' field here.", parent=self)

    def _apply_settings(self):
        g = self.cfg["game"]
        w, h = (int(v) for v in self.sv["size"].get().split(" x "))
        g.update(window_title=self.sv["title"].get().strip(), width=w, height=h,
                 launch_command=self.sv["launch"].get().strip(), close_when_done=self.sv["close"].get())
        self.cfg["settings"]["click_pause"] = round(float(self.sv["pause"].get()), 2)
        self.cfg["rewards"]["max_clicks"] = int(self.sv["clicks"].get())
        self.cfg["rewards"]["threshold"] = round(float(self.sv["rthresh"].get()), 2)
        self.cfg["ocr"]["invert"] = bool(self.sv["invert"].get())

    def save_settings(self):
        try:
            self._apply_settings()
        except (ValueError, tk.TclError):
            return messagebox.showerror("RaidBot", "One of the numbers isn't valid.", parent=self)
        self.save_cfg()
        try:
            found = build(self.cfg, self.P)[0].exists()
        except Exception:
            found = False
        if found:
            self.wiz().mark("game")
            messagebox.showinfo("RaidBot", "Settings saved.", parent=self)
        else:
            messagebox.showwarning("RaidBot", "Settings saved, but the game window wasn't found. Open the game "
                                   "and pick its window from the list.", parent=self)
        self.refresh_all()

    def resize_game(self):
        self._apply_settings()
        self.save_cfg()
        try:
            win, _ = build(self.cfg, self.P)
            win.prepare()
            bring_front(self)
            self.wiz().mark("game")
            self.refresh_setup()
        except Exception as e:
            messagebox.showerror("RaidBot", f"Couldn't resize the game: {e}", parent=self)

    def _schtasks(self, *args):
        return subprocess.run(["schtasks", *args], capture_output=True, text=True, creationflags=NO_WINDOW)

    def refresh_schedule(self):
        try:
            r = self._schtasks("/Query", "/TN", TASK_NAME, "/FO", "LIST")
            on = r.returncode == 0
            nxt = next((l.split(":", 1)[1].strip() for l in r.stdout.splitlines() if l.lower().startswith("next run")), "")
            self.sched_status.configure(text=f"Daily run is set up. Next run: {nxt}" if on else "No daily run set up.",
                                        foreground=GREEN if on else GREY)
        except Exception:
            self.sched_status.configure(text="Scheduling works on Windows only.")

    def create_schedule(self):
        t = self.sv["time"].get().strip()
        try:
            datetime.strptime(t, "%H:%M")
        except ValueError:
            return messagebox.showerror("RaidBot", "Type the time like 04:30 or 21:15.", parent=self)
        bat = os.path.join(self.root_dir, "run_daily.bat")
        try:
            r = self._schtasks("/Create", "/F", "/SC", "DAILY", "/TN", TASK_NAME, "/TR", f'"{bat}"', "/ST", t, "/IT")
        except Exception as e:
            return messagebox.showerror("RaidBot", f"Couldn't create the daily run: {e}", parent=self)
        if r.returncode == 0:
            self.wiz().mark("schedule")
            msg = f"The bot will run every day at {t}."
            if not self.cfg["game"].get("launch_command"):
                msg += "\n\nNo 'Start the game with' command is set, so the game must already be open then."
            messagebox.showinfo("RaidBot", msg, parent=self)
        else:
            messagebox.showerror("RaidBot", "Couldn't create the daily run:\n" + (r.stderr or r.stdout).strip(), parent=self)
        self.refresh_schedule()
        self.refresh_setup()

    def remove_schedule(self):
        try:
            self._schtasks("/Delete", "/F", "/TN", TASK_NAME)
        except Exception:
            pass
        self.refresh_schedule()

    # ---- misc --------------------------------------------------------------------------
    def open_path(self, path):
        try:
            os.startfile(path)
        except Exception as e:
            messagebox.showinfo("RaidBot", f"Folder: {path}\n({e})", parent=self)


# ---- debugger ---------------------------------------------------------------------
def _mark_view(frame, vis, names):
    """Draw where the bot finds each saved capture on the frame. Returns (image, lines)."""
    img, lines = frame.copy(), []
    for name in names:
        x, y, score = vis.match(name, frame)
        if x is None:
            lines.append(f"{name}: not captured yet")
            continue
        t = vis.template(name)
        h, w = t.shape[:2]
        ok = score >= vis.threshold
        col = (60, 200, 60) if ok else (60, 60, 230)
        cv2.rectangle(img, (int(x - w / 2), int(y - h / 2)), (int(x + w / 2), int(y + h / 2)), col, 2)
        cv2.putText(img, f"{name} {score:.2f}", (int(x - w / 2), max(14, int(y - h / 2) - 6)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, col, 2, cv2.LINE_AA)
        lines.append(f"{name}: best match {score:.2f} at ({x}, {y}), needs {vis.threshold:.2f} "
                     f"-> {'FOUND' if ok else 'not on screen'}")
    return img, lines


def system_info(app):
    import platform
    from .version import VERSION
    from .updater import repo
    out = [f"RaidBot {VERSION}" + (f"  (updates from github.com/{repo()})" if repo() else "  (updates not set up)"),
           f"Folder: {app.root_dir}",
           f"Python {platform.python_version()} ({sys.executable})",
           f"Windows: {platform.platform()}"]
    for mod in ("cv2", "numpy", "mss", "pyautogui", "pynput", "yaml"):
        try:
            m = __import__(mod)
            out.append(f"  {mod} {getattr(m, '__version__', 'ok')}")
        except Exception as e:
            out.append(f"  {mod} MISSING ({e})")
    try:
        import mss
        with mss.mss() as m:
            mons = m.monitors[1:]
        out.append("Screens: " + ", ".join(f"{d['width']}x{d['height']} at ({d['left']},{d['top']})" for d in mons))
    except Exception as e:
        out.append(f"Screens: unknown ({e})")
    try:
        import ctypes
        dpi = ctypes.windll.user32.GetDpiForSystem()
        out.append(f"Display scaling: {round(dpi / 96 * 100)}%")
    except Exception:
        pass
    g = app.cfg["game"]
    out.append(f"Game window setting: '{g['window_title']}', kept at {g['width']}x{g['height']}")
    return "\n".join(out)


def main(root):
    if os.name == "nt":
        from .window import make_dpi_aware
        make_dpi_aware()
    App(root).mainloop()
