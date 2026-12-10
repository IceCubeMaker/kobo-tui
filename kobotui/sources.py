"""Manga sources beyond MangaDex, behind one client.

`Sources` is a MangaDex client that also knows the other sites. Everything outside this
file keeps calling `api.search / chapters / cover / fetch_pages`; manga and chapter ids of
the extra sources carry a prefix (`webtoon:<title_no>`, `webtoon:<title_no>:<episode>`), and
the plain UUIDs of MangaDex keep working, so existing subscriptions and library sidecars
don't change.
"""
from __future__ import annotations

import asyncio
import html
import re
import time
from typing import Callable

import httpx

from .mangadex import ApiError, Chapter, Manga, MangaDex

# key -> label shown in the Search tab; the first one is the default
MANGA_SOURCES = {"mangadex": "MangaDex", "webtoons": "Webtoons"}

BROWSER_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
WEBTOONS = "https://www.webtoons.com"


def source_of(ident: str) -> str:
    return "webtoons" if ident.startswith("webtoon:") else "mangadex"


def _text(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", s)).replace("\xa0", " ").strip()


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", _text(s))


class Sources(MangaDex):
    """MangaDex plus Webtoons, dispatching on the id prefix."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        super().__init__(transport)
        self._wt_lock = asyncio.Lock()
        self._wt_last = 0.0

    # ---- dispatch -----------------------------------------------------------
    async def search(self, title: str = "", *, offset: int = 0, limit: int = 25,  # type: ignore[override]
                     langs: list[str] | None = None, ratings: list[str] | None = None,
                     source: str = "mangadex") -> tuple[list[Manga], int]:
        if source == "webtoons":
            return await self._wt_search(title, offset)
        return await super().search(title, offset=offset, limit=limit, langs=langs, ratings=ratings)

    async def chapters(self, manga_id: str, langs: list[str],
                       ratings: list[str] | None = None) -> list[Chapter]:
        if manga_id.startswith("webtoon:"):
            self.skipped_external = 0
            return await self._wt_chapters(manga_id)
        return await super().chapters(manga_id, langs, ratings)

    async def cover(self, m: Manga) -> bytes | None:
        if m.id.startswith("webtoon:"):
            if not m.cover:
                return None
            if m.id in self._covers:
                return self._covers[m.id]
            try:
                r = await self.http.get(m.cover, headers={"Referer": WEBTOONS + "/"})
                r.raise_for_status()
            except httpx.HTTPError:
                return None
            self._covers[m.id] = r.content
            return r.content
        return await super().cover(m)

    async def fetch_pages(self, chapter_id: str, *, data_saver: bool, concurrency: int,
                          on_progress: Callable[[int, int], None] | None = None
                          ) -> list[tuple[str, bytes]]:
        if chapter_id.startswith("webtoon:"):
            return await self._wt_pages(chapter_id, concurrency, on_progress)
        return await super().fetch_pages(chapter_id, data_saver=data_saver,
                                         concurrency=concurrency, on_progress=on_progress)

    @staticmethod
    def chapter_url(ch: Chapter) -> str:
        if ch.id.startswith("webtoon:"):
            _, no, ep = ch.id.split(":")
            return f"{WEBTOONS}/en/fantasy/x/x/viewer?title_no={no}&episode_no={ep}"
        return f"https://mangadex.org/chapter/{ch.id}"

    # ---- Webtoons -----------------------------------------------------------
    async def _wt_get(self, url: str, **kw) -> httpx.Response:
        err: Exception | None = None
        for attempt in range(4):
            async with self._wt_lock:  # be polite: a few requests per second at most
                wait = 0.3 - (time.monotonic() - self._wt_last)
                if wait > 0:
                    await asyncio.sleep(wait)
                self._wt_last = time.monotonic()
            try:
                r = await self.http.get(url, headers={"User-Agent": BROWSER_UA, "Referer": WEBTOONS + "/",
                                                      "Cookie": "needGDPR=false; locale=en"}, **kw)
            except httpx.HTTPError as e:
                err = e
                await asyncio.sleep(1 + attempt)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                err = ApiError(f"Webtoons returned {r.status_code}")
                await asyncio.sleep(2 + attempt)
                continue
            if r.status_code >= 400:
                raise ApiError(f"Webtoons returned {r.status_code}")
            return r
        raise ApiError(f"Webtoons unreachable: {err}")

    async def _wt_search(self, query: str, offset: int) -> tuple[list[Manga], int]:
        if not query.strip():
            return [], 0  # Webtoons has no "most followed" listing to fall back to
        if offset:
            return [], 0  # one page of results is all the search returns
        r = await self._wt_get(f"{WEBTOONS}/en/search", params={"keyword": query.strip()})
        out: list[Manga] = []
        seen: set[str] = set()
        for m in re.finditer(r'<a href="[^"]*?/en/([^/"]+)/[^"]*?/list\?title_no=(\d+)"(.*?)</a>', r.text, re.S):
            genre, no, body = m.groups()
            if no in seen:
                continue
            seen.add(no)
            title = re.search(r'class="title">(.*?)</strong>', body, re.S)
            author = re.search(r'class="author">(.*?)</div>', body, re.S)
            img = re.search(r'<img src="([^"]+)"', body)
            out.append(Manga(
                id=f"webtoon:{no}", title=_clean(title.group(1)) if title else f"Webtoon {no}",
                authors=[_clean(author.group(1))] if author else [],
                cover=img.group(1) if img else None, langs=["en"], status="ongoing",
                tags=[genre.replace("-", " ")]))
        return out, len(out)

    async def _wt_chapters(self, manga_id: str) -> list[Chapter]:
        no = manga_id.split(":")[1]
        found: dict[str, Chapter] = {}
        page = 1
        base = f"{WEBTOONS}/en/fantasy/x/list"  # redirects to the real slug, but drops ?page=
        while page <= 300:
            r = await self._wt_get(base, params={"title_no": no, "page": page})
            base = str(r.url).split("?")[0]
            new = 0
            for li in re.finditer(r'<li[^>]*class="_episodeItem[^>]*data-episode-no="(\d+)"[^>]*>(.*?)</li>',
                                  r.text, re.S):
                ep, body = li.groups()
                if ep in found or "/viewer?" not in body:
                    continue
                subj = re.search(r'class="subj"><span>(.*?)</span>', body, re.S)
                date = re.search(r'class="date">(.*?)</span>', body, re.S)
                title = _clean(subj.group(1)) if subj else ""
                if re.fullmatch(rf"(?i)(episode|ep\.?|chapter)\s*{ep}", title):
                    title = ""
                found[ep] = Chapter(
                    id=f"webtoon:{no}:{ep}", manga_id=manga_id, volume=None, number=ep, title=title,
                    lang="en", group="Webtoons", pages=0, external=None,
                    published=_iso(date.group(1)) if date else "")
                new += 1
            if not new:
                break
            page += 1
        if not found:
            raise ApiError("no free episodes found (the series may be removed or paid-only)")
        return sorted(found.values(), key=lambda c: int(c.number or 0))

    async def _wt_pages(self, chapter_id: str, concurrency: int,
                        on_progress: Callable[[int, int], None] | None) -> list[tuple[str, bytes]]:
        _, no, ep = chapter_id.split(":")
        r = await self._wt_get(f"{WEBTOONS}/en/fantasy/x/x/viewer", params={"title_no": no, "episode_no": ep})
        start = r.text.find('id="_imageList"')
        end = r.text.find("</div>", start)
        urls = [html.unescape(u) for u in re.findall(r'data-url="([^"]+)"', r.text[start:end])] if start >= 0 else []
        if not urls:
            raise ApiError("no pages found — the episode may be locked behind Fast Pass or coins")
        total, done = len(urls), 0
        sem = asyncio.Semaphore(max(1, concurrency))
        results: list[bytes | None] = [None] * total
        if on_progress:
            on_progress(0, total)

        async def one(i: int, url: str) -> None:
            nonlocal done
            async with sem:
                err: Exception | None = None
                for attempt in range(4):
                    try:
                        resp = await self.http.get(url, headers={"Referer": WEBTOONS + "/", "User-Agent": BROWSER_UA})
                        if resp.status_code == 200 and resp.content:
                            results[i] = resp.content
                            break
                        err = ApiError(f"image server returned {resp.status_code}")
                    except httpx.HTTPError as e:
                        err = e
                    await asyncio.sleep(0.8 * (attempt + 1))
                else:
                    raise ApiError(f"image download failed: {err}")
            done += 1
            if on_progress:
                on_progress(done, total)

        async with asyncio.TaskGroup() as tg:
            for i, u in enumerate(urls):
                tg.create_task(one(i, u))
        pages = []
        for i, (u, data) in enumerate(zip(urls, results), 1):
            ext = re.search(r"\.(jpe?g|png|gif|webp)(?:\?|$)", u, re.I)
            pages.append((f"{i:04d}.{ext.group(1).lower() if ext else 'jpg'}", data or b""))
        return pages


def _iso(s: str) -> str:
    """'Oct 17, 2026' -> '2026-10-17' (empty if it doesn't parse)."""
    try:
        return time.strftime("%Y-%m-%d", time.strptime(_clean(s), "%b %d, %Y"))
    except ValueError:
        return ""
