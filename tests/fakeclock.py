"""A pretend clock for tests: sleep() moves time forward instantly, so timeouts pass in no time."""
import time as _time


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def time(self):
        self.now += 0.001          # a busy loop still moves forward
        return self.now

    def sleep(self, s):
        self.now += max(0.0, s)

    def __getattr__(self, name):   # strftime, localtime, ... from the real module
        return getattr(_time, name)


def install(*modules):
    c = Clock()
    for m in modules:
        m.time = c
    return c
