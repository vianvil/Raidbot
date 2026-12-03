"""Finding, starting, sizing and focusing the game window (Windows only)."""
import ctypes
import os
import subprocess
import time
from ctypes import wintypes

SW_RESTORE = 9
GWL_STYLE, GWL_EXSTYLE = -16, -20
SWP_NOZORDER, SWP_NOACTIVATE = 0x0004, 0x0010
WM_CLOSE = 0x0010
VK_MENU, KEYUP = 0x12, 0x0002


def _u32():
    return ctypes.windll.user32


def make_dpi_aware():
    """Use real pixels so screenshots and clicks line up at 125%/150% scaling."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _windows():
    u, out = _u32(), []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if u.IsWindowVisible(hwnd):
            n = u.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(hwnd, buf, n + 1)
                out.append((hwnd, buf.value))
        return True

    u.EnumWindows(cb, 0)
    return out


GAME_TITLE = "Raid: Shadow Legends"
GAME_EXES = {"raid.exe"}
# Windows that can have "Raid" in their title but are never the game.
NOT_GAME_EXES = {"explorer.exe", "python.exe", "pythonw.exe", "py.exe", "cmd.exe", "conhost.exe",
                 "windowsterminal.exe", "plariumplay.exe", "chrome.exe", "msedge.exe", "firefox.exe",
                 "opera.exe", "brave.exe", "notepad.exe", "code.exe", "discord.exe"}


def process_name(hwnd):
    """The program that owns a window, e.g. 'raid.exe' ('' if unknown)."""
    try:
        u, k = _u32(), ctypes.windll.kernel32
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        if pid.value == os.getpid():
            return "raidbot"
        h = k.OpenProcess(0x1000, False, pid.value)       # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf, n = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                return os.path.basename(buf.value).lower()
        finally:
            k.CloseHandle(h)
    except Exception:
        pass
    return ""


def window_size(hwnd):
    try:
        r = wintypes.RECT()
        _u32().GetClientRect(wintypes.HWND(hwnd), ctypes.byref(r))
        return r.right, r.bottom
    except Exception:
        return 0, 0


def is_game(title, exe):
    """True if this looks like the Raid game window (and not, say, a folder called RaidBot)."""
    if exe == "raidbot" or exe in NOT_GAME_EXES or "raidbot" in title.lower():
        return False
    return exe in GAME_EXES or title.strip().lower().startswith(GAME_TITLE.lower())


def list_windows():
    """[(hwnd, title, program, (w, h), looks_like_game)] for every visible window."""
    out = []
    for h, t in _windows():
        exe = process_name(h)
        out.append((h, t, exe, window_size(h), is_game(t, exe)))
    return out


def game_window_titles():
    """Titles of windows that look like the game, best first."""
    games = [(t, exe) for _, t, exe, _, ok in list_windows() if ok]
    games.sort(key=lambda g: (g[1] not in GAME_EXES, g[0] != GAME_TITLE))
    return list(dict.fromkeys(t for t, _ in games))


def bad_title(title):
    """True for a saved window title that can't be the game (e.g. 'RaidBot - File Explorer')."""
    t = (title or "").strip().lower()
    return not t or "raidbot" in t or "file explorer" in t or t.endswith(" - explorer")


def list_window_titles(contains=""):
    c = contains.lower()
    return sorted({t for _, t in _windows() if c in t.lower()})


def focus_console():
    """Bring RaidBot's own console window back to the front."""
    try:
        h = ctypes.windll.kernel32.GetConsoleWindow()
        if h:
            u = _u32()
            u.keybd_event(VK_MENU, 0, 0, 0)
            u.keybd_event(VK_MENU, 0, KEYUP, 0)
            u.SetForegroundWindow(wintypes.HWND(h))
    except Exception:
        pass


class GameWindow:
    def __init__(self, title, width, height, launch_command="", launch_wait=180):
        self.title = title
        self.width, self.height = int(width), int(height)
        self.launch_command = launch_command
        self.launch_wait = launch_wait
        self.found_title = None      # set when the game was found under a different title

    def hwnd(self):
        """The game window: the one with the saved title if it really is the game,
        otherwise any window that looks like the game."""
        wins = _windows()
        fallback = None
        for h, t in wins:
            exe = process_name(h)
            if exe == "raidbot" or exe in NOT_GAME_EXES:
                continue
            if t == self.title and not bad_title(t):
                return wintypes.HWND(h)
            if fallback is None and is_game(t, exe):
                fallback = (h, t)
        if fallback:
            self.found_title = fallback[1]
            return wintypes.HWND(fallback[0])
        return None

    def exists(self):
        return self.hwnd() is not None

    def _need(self):
        h = self.hwnd()
        if h is None:
            if bad_title(self.title):
                raise RuntimeError(f"The saved game window '{self.title}' isn't the game, and no Raid window is "
                                   "open. Start the game, then pick its window on the Settings tab "
                                   "(or the Debug tab).")
            raise RuntimeError(f"Game window '{self.title}' not found. Is the game open?")
        return h

    def launch(self):
        if not self.launch_command:
            raise RuntimeError("The game isn't running and no launch command is set (setup step 2).")
        subprocess.Popen(self.launch_command, shell=True)
        end = time.time() + self.launch_wait
        while time.time() < end:
            if self.exists():
                time.sleep(5)
                return
            time.sleep(2)
        raise RuntimeError("The game window didn't appear after launching.")

    def client_size(self):
        r = wintypes.RECT()
        _u32().GetClientRect(self._need(), ctypes.byref(r))
        return r.right, r.bottom

    def client_rect(self):
        """(left, top, width, height) of the game's drawing area, in screen pixels."""
        u, h = _u32(), self._need()
        r, p = wintypes.RECT(), wintypes.POINT(0, 0)
        u.GetClientRect(h, ctypes.byref(r))
        u.ClientToScreen(h, ctypes.byref(p))
        return p.x, p.y, r.right, r.bottom

    def prepare(self):
        """Restore, resize to the configured client size, keep on screen, and focus."""
        u, h = _u32(), self._need()
        if u.IsIconic(h):
            u.ShowWindow(h, SW_RESTORE)
            time.sleep(0.5)
        cur = wintypes.RECT()
        u.GetWindowRect(h, ctypes.byref(cur))
        x, y = max(cur.left, 0), max(cur.top, 0)
        if self.client_size() != (self.width, self.height) or (x, y) != (cur.left, cur.top):
            want = wintypes.RECT(0, 0, self.width, self.height)
            u.AdjustWindowRectEx(ctypes.byref(want), u.GetWindowLongW(h, GWL_STYLE), False,
                                 u.GetWindowLongW(h, GWL_EXSTYLE))
            u.SetWindowPos(h, None, x, y, want.right - want.left, want.bottom - want.top,
                           SWP_NOZORDER | SWP_NOACTIVATE)
            time.sleep(0.5)
        self.focus()

    def focus(self):
        u, h = _u32(), self._need()
        # Windows only lets the active app hand over focus; tapping Alt lifts that lock.
        u.keybd_event(VK_MENU, 0, 0, 0)
        u.keybd_event(VK_MENU, 0, KEYUP, 0)
        u.SetForegroundWindow(h)
        time.sleep(0.3)

    def close(self):
        h = self.hwnd()
        if h is not None:
            _u32().PostMessageW(h, WM_CLOSE, 0, 0)
