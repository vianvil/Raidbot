import tempfile
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import os, sys, shutil, subprocess, tempfile
W = tempfile.mkdtemp()
src, bare, user = f"{W}/src", f"{W}/remote.git", f"{W}/user"
shutil.copytree(ROOT, src, ignore=shutil.ignore_patterns("__pycache__"))
g = lambda d, *a: subprocess.run(["git", "-C", d, *a], check=True, capture_output=True, text=True)
g(src, "init", "-q", "-b", "main"); g(src, "add", "."); g(src, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "v1")
subprocess.run(["git", "clone", "-q", "--bare", src, bare], check=True)
shutil.copytree(src, user, ignore=shutil.ignore_patterns(".git"))          # like an unzipped download
for d in ("templates", "recordings/cb_fight", "state"): os.makedirs(f"{user}/{d}", exist_ok=True)
open(f"{user}/config.yaml", "w").write("mine: true\n"); open(f"{user}/templates/home_marker.png", "w").write("x")
# new version on "GitHub"
import re
v = open(f"{src}/raidbot/version.py").read()
open(f"{src}/raidbot/version.py", "w").write(re.sub(r'VERSION = "[^"]+"', 'VERSION = "9.0.0"', v)); open(f"{src}/NEW.txt", "w").write("new")
g(src, "add", "."); g(src, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "v2"); g(src, "push", "-q", bare, "main")
sys.path.insert(0, user)
from raidbot import updater as U
U.REPO = "me/RaidBot"; U.repo = lambda: "me/RaidBot"; U.GIT_URL = bare + "{}".replace("{}", "") ; U.GIT_URL = bare
print("check:", U.check(user))
print(U.update(user))
assert open(f"{user}/config.yaml").read() == "mine: true\n" and os.path.exists(f"{user}/templates/home_marker.png")
assert os.path.exists(f"{user}/NEW.txt") and '9.0.0' in open(f"{user}/raidbot/version.py").read()
print("check again:", U.check(user)[0])
print("ALL OK")
