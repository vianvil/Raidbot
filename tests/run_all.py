"""Run every test:  python tests/run_all.py
gui_screens.py is separate: it needs a display (on Linux: xvfb-run python tests/gui_screens.py OUT_DIR)."""
import glob
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
failed = []
for path in sorted(glob.glob(os.path.join(HERE, "test_*.py"))):
    name = os.path.basename(path)
    t = time.time()
    r = subprocess.run([sys.executable, path], capture_output=True, text=True, cwd=os.path.dirname(HERE))
    ok = r.returncode == 0
    print(f"{'PASS' if ok else 'FAIL'}  {name}  ({time.time() - t:.1f} s)")
    if not ok:
        failed.append(name)
        print("\n".join((r.stdout + r.stderr).strip().splitlines()[-15:]))
print(f"\n{'All tests passed.' if not failed else 'FAILED: ' + ', '.join(failed)}")
sys.exit(1 if failed else 0)
