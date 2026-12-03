"""Updating RaidBot from GitHub, keeping your settings, captures and recordings.

Two ways, tried in this order:
  1. The folder is a git clone and git is installed: `git pull`. Works for private repos too
     (Git for Windows asks you to sign in to GitHub once).
  2. Otherwise: download the repo's zip and copy the program files over. Public repos only.
"""
import io
import logging
import os
import re
import shutil
import subprocess
import urllib.request
import zipfile

from .version import BRANCH, REPO, VERSION

log = logging.getLogger("raidbot")

# Your data. Never overwritten by an update (also listed in .gitignore).
KEEP = {"config.yaml", "templates", "recordings", "glyphs", "logs", "state", ".git"}
GIT_URL = "https://github.com/{}.git"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


OVERRIDE = ""      # set from config.yaml (settings: update_repo) by the app


def repo():
    r = (OVERRIDE or REPO).strip().strip("/")
    for pre in ("https://github.com/", "http://github.com/", "github.com/"):
        if r.lower().startswith(pre):
            r = r[len(pre):]
    return r[:-4] if r.endswith(".git") else r


def _get(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "RaidBot-updater"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _ver(text):
    m = re.search(r'VERSION\s*=\s*"([^"]+)"', text)
    return m.group(1) if m else None


def _tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "0"))


def _git(root, *args, timeout=60):
    return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, timeout=timeout,
                          creationflags=NO_WINDOW)


def git_available(root):
    try:
        return _git(root, "--version").returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def is_clone(root):
    return os.path.isdir(os.path.join(root, ".git")) and git_available(root)


def _ensure_clone(root):
    """Turn a downloaded folder into a git clone (your data is untracked, so it isn't touched)."""
    if is_clone(root) or not git_available(root):
        return is_clone(root)
    for args in (("init", "-q"), ("remote", "add", "origin", GIT_URL.format(repo()))):
        _git(root, *args)
    return is_clone(root)


def latest_version(root):
    """The version on GitHub, or raises with a readable reason."""
    if not repo():
        raise RuntimeError("No GitHub repository is set for updates yet (raidbot/version.py).")
    if _ensure_clone(root):
        r = _git(root, "fetch", "--quiet", "origin", BRANCH, timeout=180)
        if r.returncode != 0:
            raise RuntimeError("Couldn't reach GitHub: " + (r.stderr.strip() or "git fetch failed"))
        r = _git(root, "show", f"origin/{BRANCH}:raidbot/version.py")
        if r.returncode == 0:
            return _ver(r.stdout)
    try:
        return _ver(_get(f"https://raw.githubusercontent.com/{repo()}/{BRANCH}/raidbot/version.py").decode())
    except Exception as e:
        raise RuntimeError(f"Couldn't check GitHub ({e}). If the repository is private, install Git for "
                           "Windows and run start.bat once so RaidBot can update with git.")


def check(root):
    """(newer_available, local, remote)."""
    remote = latest_version(root)
    try:
        with open(os.path.join(root, "raidbot", "version.py"), encoding="utf-8") as f:
            mine = _ver(f.read()) or VERSION       # the files on disk, even before a restart
    except OSError:
        mine = VERSION
    return _tuple(remote) > _tuple(mine), mine, remote


def update(root):
    """Install the newest version. Returns a short description of what happened."""
    if _ensure_clone(root):
        r = _git(root, "fetch", "--quiet", "origin", BRANCH, timeout=180)
        if r.returncode != 0:
            raise RuntimeError("git fetch failed:\n" + (r.stderr.strip() or r.stdout.strip()))
        # Program files follow GitHub exactly; config.yaml, captures, recordings etc. are untracked and kept.
        r = _git(root, "checkout", "-q", "-f", "-B", BRANCH, f"origin/{BRANCH}")
        if r.returncode != 0:
            raise RuntimeError("git checkout failed:\n" + (r.stderr.strip() or r.stdout.strip()))
        head = _git(root, "log", "-1", "--format=%h %s").stdout.strip()
        return f"Updated to {head}." if head else "Updated."
    data = _get(f"https://codeload.github.com/{repo()}/zip/refs/heads/{BRANCH}", timeout=60)
    n = 0
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            parts = info.filename.split("/", 1)          # strip the "RaidBot-main/" folder
            if len(parts) < 2 or not parts[1] or info.is_dir():
                continue
            rel = parts[1]
            if rel.split("/", 1)[0] in KEEP:
                continue
            dest = os.path.join(root, *rel.split("/"))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with z.open(info) as src, open(dest + ".new", "wb") as out:
                shutil.copyfileobj(src, out)
            os.replace(dest + ".new", dest)
            n += 1
    return f"Updated {n} files."


def requirements(root):
    try:
        with open(os.path.join(root, "requirements.txt"), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def install_packages(root):
    """pip install -r requirements.txt with the Python running RaidBot."""
    import sys
    exe = sys.executable
    if exe.lower().endswith("pythonw.exe"):
        exe = exe[:-5] + ".exe"
    r = subprocess.run([exe, "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r",
                        os.path.join(root, "requirements.txt")], capture_output=True, text=True,
                       timeout=900, creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError("Installing add-ons failed:\n" + r.stderr.strip()[-800:])
