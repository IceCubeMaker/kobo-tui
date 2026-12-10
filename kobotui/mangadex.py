"""Async client for the public MangaDex API (https://api.mangadex.org/docs/)."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable
from urllib.parse import urlparse

import httpx

from .util import chapter_sort_key

API = "https://api.mangadex.org"
UA = "kobo-tui/0.1 (personal manga downloader)"
ALL_RATINGS = ["safe", "suggestive", "erotica", "pornographic"]


class ApiError(Exception):
    pass


def localized(d: dict | None, prefer: tuple[str, ...] = ("en",)) -> str:
    if not d:
        return ""
    for k in prefer:
        if d.get(k):
            return d[k]
    for k in ("ja-ro", "en"):
        if d.get(k):
            return d[k]
    return next(iter(d.values()), "")


@dataclass(slots=True)
class Manga:
    id: str
    title: str
    alt: list[str] = field(default_factory=list)
    description: str = ""
    status: str = ""
    year: int | None = None
    rating: str = ""
    tags: list[str] = field(default_factory=list)
    authors: list[str] = field(default_factory=list)
    cover: str | None = None
    langs: list[str] = field(default_factory=list)
    demographic: str | None = None

    def cover_url(self, size: int = 256) -> str | None:
        return f"https://uploads.mangadex.org/covers/{self.id}/{self.cover}.{size}.jpg" if self.cover else None


@dataclass(slots=True)
class Chapter:
    id: str
    manga_id: str
    volume: str | None
    number: str | None
    title: str
    lang: str
    group: str
    pages: int
    external: str | None
    published: str = ""

    @property
    def sort_key(self) -> tuple[float, float]:
        return chapter_sort_key(self.volume, self.number)

    @property
    def label(self) -> str:
        parts = []
        if self.volume:
            parts.append(f"Vol.{self.volume}")
        parts.append(f"Ch.{self.number}" if self.number else "Oneshot")
        out = " ".join(parts)
        return f"{out} — {self.title}" if self.title else out


def parse_manga(d: dict) -> Manga:
    a = d["attributes"]
    rels = d.get("relationships", [])
    cover = next((r["attributes"]["fileName"] for r in rels
                  if r["type"] == "cover_art" and r.get("attributes")), None)
    authors: list[str] = []
    for r in rels:
        if r["type"] in ("author", "artist") and r.get("attributes"):
            n = r["attributes"].get("name")
            if n and n not in authors:
                authors.append(n)
    alts = [v for x in a.get("altTitles", []) for v in x.values()]
    return Manga(
        id=d["id"], title=localized(a.get("title")) or "(untitled)", alt=alts,
        description=localized(a.get("description")), status=a.get("status") or "",
        year=a.get("year"), rating=a.get("contentRating") or "",
        tags=[localized(t["attributes"]["name"]) for t in a.get("tags", [])],
        authors=authors, cover=cover, langs=a.get("availableTranslatedLanguages") or [],
        demographic=a.get("publicationDemographic"),
    )


def parse_chapter(d: dict) -> Chapter:
    a = d["attributes"]
    group = next((r["attributes"]["name"] for r in d.get("relationships", [])
                  if r["type"] == "scanlation_group" and r.get("attributes")), "")
    manga_id = next((r["id"] for r in d.get("relationships", []) if r["type"] == "manga"), "")
    return Chapter(
        id=d["id"], manga_id=manga_id, volume=a.get("volume"), number=a.get("chapter"),
        title=(a.get("title") or "").strip(), lang=a.get("translatedLanguage") or "",
        group=group or "no group", pages=a.get("pages") or 0, external=a.get("externalUrl"),
        published=(a.get("publishAt") or "")[:10],
    )


def dedupe(chapters: list[Chapter]) -> list[Chapter]:
    """Keeps one release per (volume, chapter, language): the one with the most pages."""
    best: dict[tuple, Chapter] = {}
    for c in chapters:
        k = (c.volume, c.number, c.lang) if c.number else (c.id,)
        cur = best.get(k)
        if cur is None or (c.pages, c.published) > (cur.pages, cur.published):
            best[k] = c
    return [c for c in chapters if best.get((c.volume, c.number, c.lang) if c.number else (c.id,)) is c]


class MangaDex:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self.http = httpx.AsyncClient(
            headers={"User-Agent": UA}, timeout=httpx.Timeout(30, connect=10),
            follow_redirects=True, transport=transport,
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
        )
        self._lock = asyncio.Lock()
        self._last = 0.0
        self._bg: set[asyncio.Task] = set()
        self._covers: dict[str, bytes] = {}
        self.skipped_external = 0  # chapters of the last chapters() call that only exist on a publisher's site

    async def aclose(self) -> None:
        await self.http.aclose()

    # ---- low level -------------------------------------------------------
    async def _throttle(self) -> None:
        async with self._lock:  # the API allows ~5 requests/s
            wait = 0.22 - (time.monotonic() - self._last)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last = time.monotonic()

    async def _get(self, path: str, params: list[tuple[str, str]] | None = None) -> dict:
        err: Exception | None = None
        for attempt in range(5):
            await self._throttle()
            try:
                r = await self.http.get(API + path, params=params)
            except httpx.HTTPError as e:
                err = e
                await asyncio.sleep(1 + attempt)
                continue
            if r.status_code == 429:
                await asyncio.sleep(float(r.headers.get("retry-after") or 2 + attempt))
                continue
            if r.status_code >= 500:
                err = ApiError(f"MangaDex returned {r.status_code}")
                await asyncio.sleep(1 + attempt)
                continue
            if r.status_code >= 400:
                raise ApiError(f"MangaDex returned {r.status_code} for {path}")
            return r.json()
        raise ApiError(f"MangaDex unreachable: {err}" if err else "MangaDex is rate limiting requests")

    # ---- catalogue -------------------------------------------------------
    async def search(self, title: str = "", *, offset: int = 0, limit: int = 25,
                     langs: list[str] | None = None,
                     ratings: list[str] | None = None) -> tuple[list[Manga], int]:
        p: list[tuple[str, str]] = [("limit", str(limit)), ("offset", str(offset)),
                                    ("includes[]", "cover_art"), ("includes[]", "author"),
                                    ("includes[]", "artist"), ("hasAvailableChapters", "true")]
        if title.strip():
            p += [("title", title.strip()), ("order[relevance]", "desc")]
        else:
            p.append(("order[followedCount]", "desc"))
        p += [("availableTranslatedLanguage[]", l) for l in langs or []]
        p += [("contentRating[]", r) for r in ratings or ALL_RATINGS[:3]]
        data = await self._get("/manga", p)
        return [parse_manga(d) for d in data.get("data", [])], int(data.get("total", 0))

    async def chapters(self, manga_id: str, langs: list[str],
                       ratings: list[str] | None = None) -> list[Chapter]:
        out: list[Chapter] = []
        offset = 0
        while True:
            p: list[tuple[str, str]] = [("limit", "500"), ("offset", str(offset)),
                                        ("order[volume]", "asc"), ("order[chapter]", "asc"),
                                        ("includes[]", "scanlation_group"), ("includeExternalUrl", "0")]
            p += [("translatedLanguage[]", l) for l in langs]
            p += [("contentRating[]", r) for r in ratings or ALL_RATINGS]
            data = await self._get(f"/manga/{manga_id}/feed", p)
            batch = data.get("data", [])
            out += [parse_chapter(d) for d in batch]
            offset += len(batch)
            if not batch or offset >= int(data.get("total", 0)) or offset >= 10000:
                break
        self.skipped_external = sum(1 for c in out if c.pages <= 0 or c.external)
        out = [c for c in out if c.pages > 0 and not c.external]
        out.sort(key=lambda c: (c.sort_key, c.lang, c.published))
        return out

    async def cover(self, m: Manga) -> bytes | None:
        url = m.cover_url(256)
        if not url:
            return None
        if m.id in self._covers:
            return self._covers[m.id]
        try:
            r = await self.http.get(url)
            r.raise_for_status()
        except httpx.HTTPError:
            return None
        if len(self._covers) > 60:
            self._covers.pop(next(iter(self._covers)))
        self._covers[m.id] = r.content
        return r.content

    # ---- pages -----------------------------------------------------------
    async def at_home(self, chapter_id: str) -> dict:
        return await self._get(f"/at-home/server/{chapter_id}")

    async def _report(self, url: str, ok: bool, size: int, ms: int, cached: bool) -> None:
        # MangaDex@Home asks clients to report image fetch results; best effort.
        try:
            await self.http.post("https://api.mangadex.network/report", timeout=5,
                                 json={"url": url, "success": ok, "bytes": size,
                                       "duration": ms, "cached": cached})
        except Exception:
            pass

    async def _image(self, url: str) -> bytes:
        err: Exception | None = None
        for attempt in range(4):
            t0 = time.monotonic()
            try:
                r = await self.http.get(url)
                data = r.content
                ms = int((time.monotonic() - t0) * 1000)
                ok = r.status_code == 200 and len(data) > 0
                if urlparse(url).hostname != "uploads.mangadex.org":
                    t = asyncio.create_task(self._report(url, ok, len(data), ms,
                                                         r.headers.get("x-cache", "").startswith("HIT")))
                    self._bg.add(t)
                    t.add_done_callback(self._bg.discard)
                if ok:
                    return data
                err = ApiError(f"image server returned {r.status_code}")
            except httpx.HTTPError as e:
                err = e
            await asyncio.sleep(0.8 * (attempt + 1))
        raise ApiError(f"image download failed: {err}")

    async def fetch_pages(self, chapter_id: str, *, data_saver: bool, concurrency: int,
                          on_progress: Callable[[int, int], None] | None = None
                          ) -> list[tuple[str, bytes]]:
        """Downloads every page of a chapter. Returns [(filename, bytes)] in reading order."""
        info = await self.at_home(chapter_id)
        state = {"base": info["baseUrl"]}
        ch = info["chapter"]
        files: list[str] = ch["dataSaver" if data_saver else "data"]
        mode = "data-saver" if data_saver else "data"
        total, done = len(files), 0
        sem = asyncio.Semaphore(max(1, concurrency))
        results: list[bytes | None] = [None] * total
        if on_progress:
            on_progress(0, total)

        async def one(i: int, name: str) -> None:
            nonlocal done
            async with sem:
                try:
                    data = await self._image(f"{state['base']}/{mode}/{ch['hash']}/{name}")
                except ApiError:
                    # The image node may be down: ask for a fresh one and retry once.
                    state["base"] = (await self.at_home(chapter_id))["baseUrl"]
                    data = await self._image(f"{state['base']}/{mode}/{ch['hash']}/{name}")
            results[i] = data
            done += 1
            if on_progress:
                on_progress(done, total)

        async with asyncio.TaskGroup() as tg:
            for i, name in enumerate(files):
                tg.create_task(one(i, name))
        pages = []
        for i, (name, data) in enumerate(zip(files, results), 1):
            ext = name.rsplit(".", 1)[-1].lower() if "." in name else "jpg"
            pages.append((f"{i:04d}.{ext}", data or b""))
        return pages
