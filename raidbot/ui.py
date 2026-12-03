"""Console helpers: colours, prompts and menus."""
import getpass
import os
import sys
import time

if os.name == "nt" and sys.stdout is not None and sys.stdout.isatty():
    os.system("")          # switches on ANSI colour codes in the Windows console

B, X, DIM = "\033[1m", "\033[0m", "\033[2m"
G, Y, C = "\033[32m", "\033[33m", "\033[36m"
OK = f"{G}✔{X}"
TODO = f"{Y}○{X}"


def header(text):
    print(f"\n{B}{C}=== {text} ==={X}")


def sub(text):
    print(f"\n{B}{text}{X}")


def info(text):
    print(text)


def tip(text):
    print(f"  {C}Tip:{X} {text}")


def warn(text):
    print(f"  {Y}!{X} {text}")


def good(text):
    print(f"  {OK} {text}")


def pause(msg="Press Enter to continue"):
    input(f"{DIM}{msg}{X} ")


def ask(prompt, default=None, validate=None, secret=False):
    """Free-text answer. `validate(value)` returns an error message, or None if fine."""
    default = "" if default is None else str(default)
    while True:
        shown = f" [{default}]" if default and not secret else ""
        q = f"{B}?{X} {prompt}{shown}: "
        value = (getpass.getpass(q) if secret else input(q)).strip() or default
        err = validate(value) if validate else None
        if err:
            warn(err)
            continue
        return value


def yes_no(prompt, default=True):
    hint = "Y/n" if default else "y/N"
    while True:
        v = input(f"{B}?{X} {prompt} [{hint}]: ").strip().lower()
        if not v:
            return default
        if v in ("y", "yes"):
            return True
        if v in ("n", "no"):
            return False
        warn("Type y or n.")


def yes_no_timeout(prompt, timeout, default):
    """Yes/no that gives up after `timeout` seconds and returns `default`."""
    if os.name != "nt" or not sys.stdin or not sys.stdin.isatty():
        return default
    import msvcrt
    hint = "Y/n" if default else "y/N"
    print(f"{B}?{X} {prompt} [{hint}] ({timeout}s): ", end="", flush=True)
    end, buf = time.time() + timeout, ""
    while time.time() < end:
        if msvcrt.kbhit():
            ch = msvcrt.getwche()
            if ch in "\r\n":
                print()
                v = buf.strip().lower()
                return default if not v else v.startswith("y")
            buf = buf[:-1] if ch == "\b" else buf + ch
        time.sleep(0.05)
    print(f"\n  {DIM}No answer, going with {'yes' if default else 'no'}.{X}")
    return default


def choose(prompt, options, default=None):
    """Numbered menu. `options` is [(value, label)]; returns the chosen value."""
    print(f"{B}?{X} {prompt}")
    default_i = None
    for i, (value, label) in enumerate(options, 1):
        if value == default:
            default_i = i
        print(f"   {i}) {label}" + (f" {DIM}(default){X}" if value == default else ""))
    while True:
        raw = input(f"  Number{f' [Enter = {default_i}]' if default_i else ''}: ").strip()
        if not raw and default_i:
            return options[default_i - 1][0]
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            return options[int(raw) - 1][0]
        warn(f"Enter a number from 1 to {len(options)}.")
