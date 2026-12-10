"""Download new chapters of followed manga and (optionally) send them to the Kobo, no TUI needed."""
from __future__ import annotations

import asyncio
import fcntl
import os
import threading
from pathlib import Path
from typing import Callable

from . import kobo
from .config import Config
from .downloader import DownloadManager, Job, State
from .mangadex import MangaDex
from .subs import Update

LOCK_PATH = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "kobo-tui" / "ui.lock"
_held = []


def acquire_ui_lock() -> bool:
    """Held for the life of an interactive kobo-tui window; the watcher won't pop up over it."""
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(LOCK_PATH, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return False
    _held.append(fd)
    return True


def ui_lock_busy() -> bool:
    fd = os.open(LOCK_PATH, os.O_CREAT | os.O_RDWR, 0o600) if LOCK_PATH.parent.exists() else None
    if fd is None:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


async def download_updates(api: MangaDex, cfg: Config, updates: list[Update],
                           on_progress: Callable[[int, int, Job | None], None]) -> list[Job]:
    """Downloads every new chapter; on_progress(done_chapters, total_chapters, job)."""
    total = sum(len(u.chapters) for u in updates)
    state = {"done": 0}

    def upd(job: Job) -> None:
        if job.state in (State.DONE, State.FAILED, State.CANCELLED):
            state["done"] = sum(j.state in (State.DONE, State.FAILED, State.CANCELLED) for j in jobs)
        on_progress(state["done"], total, job)

    dm = DownloadManager(api, cfg, upd, lambda j: None)
    jobs: list[Job] = []
    for u in updates:
        jobs += dm.add(u.manga, u.chapters)
    total = len(jobs)
    on_progress(0, total, None)
    await asyncio.gather(*[j.task for j in jobs], return_exceptions=True)
    return jobs


def send_jobs(cfg: Config, dev: kobo.Device, jobs: list[Job],
              progress: kobo.Progress | None = None) -> kobo.SendResult:
    items = []
    for j in jobs:
        if j.state is State.DONE:
            items += kobo.plan(j.dest, f"{cfg.kobo_manga_dir}/{j.dest.parent.name}", cfg)
    return kobo.send(dev, items, progress, threading.Event())
