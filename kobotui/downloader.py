"""Chapter download queue: N chapters at a time, each fetched page-parallel into a CBZ."""
from __future__ import annotations

import asyncio
import itertools
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable

from . import library, subs
from .cbz import comic_info, write_cbz
from .config import Config
from .mangadex import ApiError, Chapter, Manga, MangaDex


class State(str, Enum):
    QUEUED = "queued"
    RUNNING = "downloading"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class Job:
    id: int
    manga: Manga
    chapter: Chapter
    dest: Path
    state: State = State.QUEUED
    done: int = 0
    total: int = 0
    error: str = ""
    task: asyncio.Task | None = field(default=None, repr=False)
    finished: float = 0.0

    @property
    def active(self) -> bool:
        return self.state in (State.QUEUED, State.RUNNING)


class DownloadManager:
    def __init__(self, api: MangaDex, cfg: Config,
                 on_update: Callable[[Job], None], on_done: Callable[[Job], None]):
        self.api, self.cfg = api, cfg
        self.on_update, self.on_done = on_update, on_done
        self.jobs: list[Job] = []
        self._ids = itertools.count(1)
        self._sem = asyncio.Semaphore(max(1, cfg.chapter_concurrency))

    def set_concurrency(self, n: int) -> None:
        self._sem = asyncio.Semaphore(max(1, n))

    def add(self, manga: Manga, chapters: list[Chapter]) -> list[Job]:
        root = self.cfg.library_path
        have = library.downloaded_ids(root, manga)
        queued = {j.chapter.id for j in self.jobs if j.active}
        multi = len(self.cfg.languages) > 1
        taken = {j.dest for j in self.jobs if j.active}
        new: list[Job] = []
        for ch in chapters:
            if ch.id in have or ch.id in queued:
                continue
            dest = library.chapter_path(root, manga, ch, multi)
            if dest in taken:  # two releases of one chapter queued together
                dest = dest.with_name(dest.stem + f" [{ch.group or ch.id[:6]}].cbz")
            taken.add(dest)
            job = Job(next(self._ids), manga, ch, dest)
            self.jobs.append(job)
            new.append(job)
            self._start(job)
        return new

    def _start(self, job: Job) -> None:
        job.state, job.error, job.done = State.QUEUED, "", 0
        job.task = asyncio.create_task(self._run(job))
        self.on_update(job)

    async def _run(self, job: Job) -> None:
        try:
            async with self._sem:
                job.state = State.RUNNING
                self.on_update(job)

                def progress(done: int, total: int) -> None:
                    job.done, job.total = done, total
                    self.on_update(job)

                pages = await self.api.fetch_pages(
                    job.chapter.id, data_saver=self.cfg.data_saver,
                    concurrency=self.cfg.image_concurrency, on_progress=progress)
                ch = job.chapter
                info = comic_info(
                    series=job.manga.title, number=ch.number, volume=ch.volume,
                    title=ch.title or None, lang=ch.lang, pages=len(pages),
                    web=self.api.chapter_url(ch),
                    writer=", ".join(job.manga.authors[:2]) or None)
                await asyncio.to_thread(write_cbz, job.dest, pages, info)
                library.record(self.cfg.library_path, job.manga, ch, job.dest)
                subs.mark_seen(job.manga.id, [ch])
            job.state = State.DONE
        except asyncio.CancelledError:
            job.state = State.CANCELLED
        except Exception as e:  # noqa: BLE001 - surfaced in the queue, never crashes the UI
            while isinstance(e, ExceptionGroup):  # TaskGroup wraps the real error
                e = e.exceptions[0]
            job.state = State.FAILED
            job.error = str(e) if isinstance(e, ApiError) else f"{type(e).__name__}: {e}"
        job.finished = time.time()
        self.on_update(job)
        if job.state is State.DONE:
            self.on_done(job)

    def cancel(self, job: Job) -> None:
        if job.active and job.task:
            job.task.cancel()

    def cancel_all(self) -> None:
        for j in self.jobs:
            self.cancel(j)

    def retry(self, job: Job) -> None:
        if job.state in (State.FAILED, State.CANCELLED):
            self._start(job)

    def clear_finished(self) -> list[Job]:
        gone = [j for j in self.jobs if not j.active]
        self.jobs = [j for j in self.jobs if j.active]
        return gone

    @property
    def active_count(self) -> int:
        return sum(j.active for j in self.jobs)
