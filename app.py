"""RaidBot window app. Start it with start.bat (or: pythonw app.py)."""
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

try:
    from raidbot.app import main
    main(HERE)
except Exception:
    os.makedirs(os.path.join(HERE, "logs"), exist_ok=True)
    path = os.path.join(HERE, "logs", "app_error.log")
    with open(path, "w", encoding="utf-8") as f:
        f.write(traceback.format_exc())
    msg = f"RaidBot couldn't start.\n\nDetails were saved to:\n{path}"
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, msg, "RaidBot", 0x10)
    except Exception:
        print(msg, file=sys.stderr)
