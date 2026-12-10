"""Background watcher: when the Kobo shows up, pop up the three-way prompt."""
from __future__ import annotations

import shutil
import subprocess
import sys
import time

from . import kobo
from .config import load_config
from .updater import ui_lock_busy


def _prompt_cmd() -> list[str]:
    exe = shutil.which("kobo-tui")
    base = [exe] if exe else [sys.executable, "-m", "kobotui"]
    cmd = [*base, "prompt"]
    if shutil.which("kitty"):
        return ["kitty", "--class", "mango-popup", "--title", "Kobo connected", *cmd]
    return cmd


def watch(interval: float = 2.0) -> None:
    was = kobo.find_device(load_config()) is not None  # already plugged in at start: no popup
    while True:
        time.sleep(interval)
        cfg = load_config()
        now = kobo.find_device(cfg) is not None
        if now and not was and cfg.prompt_on_connect and not ui_lock_busy():
            time.sleep(1.5)  # let the mount settle
            subprocess.Popen(_prompt_cmd(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        was = now
