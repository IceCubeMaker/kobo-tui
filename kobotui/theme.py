"""Applies the shared TUI theme (~/.config/theme/tui.json) to a Textual app, if present."""
import json
import os


def apply(app) -> None:
    try:
        with open(os.path.expanduser("~/.config/theme/tui.json")) as f:
            c = {k: "#" + v for k, v in json.load(f)["colors"].items()}
        from textual.theme import Theme

        app.register_theme(Theme(
            name="system",
            primary=c["accent"], secondary=c["accent2"], accent=c["match"],
            warning=c["warn"], error=c["error"], success=c["ok"],
            foreground=c["fg"], background=c["bg"], surface=c["panel"], panel=c["selection"],
            dark=True,
        ))
        app.theme = "system"
    except Exception:  # missing file, old Textual, bad value: keep the default look
        pass
