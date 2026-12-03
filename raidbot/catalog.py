"""The few single-button captures the bot still needs. Everything else is recorded as routes.

situational=True means it only appears sometimes, so setup doesn't insist on it.
"""


def _it(name, what, situational=False):
    return {"name": name, "what": what, "situational": situational}


def needed(cfg):
    return [{
        "id": "home", "title": "Home screen basics",
        "goto": "Go to the home screen (your base) with nothing open.",
        "items": [
            _it("home_marker", "Something that is ALWAYS on the home screen and nowhere else, "
                               "e.g. the 'Battle' button's label."),
            _it("back_button", "The back arrow at the top-left of menus (open e.g. Champions to see it)."),
            _it("popup_close", "The X that closes offer popups. Capture it next time one shows up.", True),
        ]}]
