"""Book sources: free, legal ebooks (public domain or openly licensed) that download as EPUB.

Project Gutenberg  – ~70k public-domain titles, plain EPUB (the sender turns it into KEPUB).
Standard Ebooks    – carefully produced public-domain editions; offers a ready-made Kobo KEPUB.
Internet Archive   – only items that carry an explicit licence (public-domain mark or Creative
                     Commons); borrow-only library scans and encrypted EPUBs are never listed.
Wikisource         – free texts, exported to EPUB by Wikimedia's ws-export tool.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from urllib.parse import quote, urljoin

import httpx

from .mangadex import ApiError

UA = "kobo-manager/0.2 (personal ebook downloader)"
BOOK_SOURCES = {"gutenberg": "Project Gutenberg", "standardebooks": "Standard Ebooks",
                "archive": "Internet Archive", "wikisource": "Wikisource"}
PER_PAGE = {"gutenberg": 25, "standardebooks": 12, "archive": 25, "wikisource": 25}
ARCHIVE = "https://archive.org"
WIKISOURCE = "https://en.wikisource.org"
WS_EXPORT = "https://ws-export.wmcloud.org/"
GUTENBERG = "https://www.gutenberg.org"
SE = "https://standardebooks.org"


@dataclass(slots=True)
class Book:
    id: str                 # "gutenberg:1342" / "standardebooks:jane-austen/pride-and-prejudice"
    source: str
    title: str
    author: str
    info: str = ""          # e.g. download count
    cover: str | None = None

    @property
    def url(self) -> str:
        key = self.id.split(":", 1)[1]
        return {"gutenberg": f"{GUTENBERG}/ebooks/{key}", "standardebooks": f"{SE}/ebooks/{key}",
                "archive": f"{ARCHIVE}/details/{key}",
                "wikisource": f"{WIKISOURCE}/wiki/{key.replace(' ', '_')}"}[self.source]


def _text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


class Books:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self.http = httpx.AsyncClient(headers={"User-Agent": UA}, timeout=httpx.Timeout(60, connect=10),
                                      follow_redirects=True, transport=transport)

    async def aclose(self) -> None:
        await self.http.aclose()

    async def _get(self, url: str, **kw) -> httpx.Response:
        err: Exception | None = None
        for attempt in range(3):
            try:
                r = await self.http.get(url, **kw)
            except httpx.HTTPError as e:
                err = e
                continue
            if r.status_code >= 500 or r.status_code == 429:
                err = ApiError(f"{url.split('/')[2]} returned {r.status_code}")
                continue
            if r.status_code >= 400:
                raise ApiError(f"{url.split('/')[2]} returned {r.status_code}")
            return r
        raise ApiError(f"{url.split('/')[2]} unreachable: {err or 'try again'}")

    # ---- search -------------------------------------------------------------
    async def search(self, source: str, query: str, page: int = 0) -> list[Book]:
        if source == "standardebooks":
            return await self._se_search(query, page)
        if source == "archive":
            return await self._ia_search(query, page)
        if source == "wikisource":
            return await self._ws_search(query, page)
        return await self._pg_search(query, page)

    async def _pg_search(self, query: str, page: int) -> list[Book]:
        p = {"start_index": str(page * PER_PAGE["gutenberg"] + 1)}
        if query.strip():
            p["query"] = query.strip()
        else:
            p["sort_order"] = "downloads"  # no query: the most downloaded
        r = await self._get(f"{GUTENBERG}/ebooks/search/", params=p)
        out = []
        for m in re.finditer(r'<li class="booklink">(.*?)</li>', r.text, re.S):
            b = m.group(1)
            ident = re.search(r'href="/ebooks/(\d+)"', b)
            title = re.search(r'class="title">(.*?)</span>', b, re.S)
            if not (ident and title):
                continue
            author = re.search(r'class="subtitle">(.*?)</span>', b, re.S)
            extra = re.search(r'class="extra">(.*?)</span>', b, re.S)
            cover = re.search(r'<img[^>]*src="([^"]+)"', b)
            out.append(Book(f"gutenberg:{ident.group(1)}", "gutenberg", _text(title.group(1)),
                            _text(author.group(1)) if author else "",
                            _text(extra.group(1)) if extra else "",
                            urljoin(GUTENBERG, cover.group(1)) if cover else None))
        return out

    async def _se_search(self, query: str, page: int) -> list[Book]:
        p = {"page": str(page + 1), "per-page": str(PER_PAGE["standardebooks"])}
        if query.strip():
            p["query"] = query.strip()
        r = await self._get(f"{SE}/ebooks", params=p)
        out = []
        for m in re.finditer(r'<li typeof="schema:Book" about="/ebooks/([^"]+)">(.*?)</li>', r.text, re.S):
            path, b = m.groups()
            title = re.search(r'<a href="[^"]*" property="schema:url">\s*<span property="schema:name">(.*?)</span>', b, re.S)
            author = re.search(r'<p class="author"[^>]*>.*?<span property="schema:name">(.*?)</span>', b, re.S)
            cover = re.search(r'<img src="([^"]+)"', b)
            out.append(Book(f"standardebooks:{path}", "standardebooks",
                            _text(title.group(1)) if title else path.rsplit("/", 1)[-1].replace("-", " ").title(),
                            _text(author.group(1)) if author else path.split("/")[0].replace("-", " ").title(),
                            "", urljoin(SE, cover.group(1)) if cover else None))
        return out

    async def _ia_search(self, query: str, page: int) -> list[Book]:
        # Only items with an explicit licence, never lending-library scans.
        q = ("mediatype:texts AND format:Epub AND licenseurl:[* TO *] "
             "AND NOT collection:inlibrary AND NOT collection:printdisabled")
        if query.strip():
            term = re.sub(r'[^\w\s\'-]', " ", query).strip()
            if term:
                q = f"(title:({term}) OR creator:({term})) AND {q}"
        r = await self._get(f"{ARCHIVE}/advancedsearch.php", params=[
            ("q", q), ("fl[]", "identifier"), ("fl[]", "title"), ("fl[]", "creator"), ("fl[]", "licenseurl"),
            ("sort[]", "downloads desc"), ("rows", str(PER_PAGE["archive"])), ("page", str(page + 1)),
            ("output", "json")])
        out = []
        for d in r.json().get("response", {}).get("docs", []):
            creator = d.get("creator") or ""
            if isinstance(creator, list):
                creator = "; ".join(creator[:2])
            title = d.get("title") or d["identifier"]
            if isinstance(title, list):
                title = title[0]
            out.append(Book(f"archive:{d['identifier']}", "archive", _text(str(title)),
                            _text(re.sub(r",?\s*\d{4}-\d{0,4}.*$", "", str(creator))),
                            _license(d.get("licenseurl") or ""),
                            f"{ARCHIVE}/services/img/{d['identifier']}"))
        return out

    async def _ws_search(self, query: str, page: int) -> list[Book]:
        if not query.strip():
            return []  # no sensible "popular" list: ask for a title
        n = PER_PAGE["wikisource"]
        r = await self._get(f"{WIKISOURCE}/w/api.php", params={
            "action": "query", "list": "search", "srsearch": query.strip(), "srnamespace": "0",
            "srlimit": str(n), "sroffset": str(page * n), "format": "json"})
        out = []
        for d in r.json().get("query", {}).get("search", []):
            out.append(Book(f"wikisource:{d['title']}", "wikisource", d["title"], "",
                            f"{d.get('wordcount', 0):,} words"))
        return out

    # ---- download -----------------------------------------------------------
    async def download(self, book: Book) -> tuple[str, bytes]:
        """Returns (file name, bytes) of an EPUB."""
        key = book.id.split(":", 1)[1]
        if book.source == "archive":
            return await self._ia_download(book, key)
        if book.source == "wikisource":
            r = await self._get(WS_EXPORT, params={"format": "epub", "lang": "en", "page": key})
            if not r.content.startswith(b"PK"):
                raise ApiError("Wikisource couldn't export this page as an EPUB (try the book's main page)")
            return f"{book.title}.epub", r.content
        if book.source == "standardebooks":
            slug = key.replace("/", "_")
            url = f"{SE}/ebooks/{key}/downloads/{slug}.kepub.epub?source=download"
            ext = ".kepub.epub"
        else:
            url = f"{GUTENBERG}/ebooks/{key}.epub3.images"
            ext = ".epub"
        r = await self._get(url)
        if not r.content.startswith(b"PK"):
            raise ApiError("the download wasn't an EPUB file")
        return f"{book.author} - {book.title}{ext}" if book.author else f"{book.title}{ext}", r.content

    async def _ia_download(self, book: Book, ident: str) -> tuple[str, bytes]:
        meta = (await self._get(f"{ARCHIVE}/metadata/{ident}")).json()
        names = [f["name"] for f in meta.get("files", [])
                 if f["name"].lower().endswith(".epub") and not re.search(r"_(encrypted|lcp)\.epub$", f["name"], re.I)]
        if not names:
            raise ApiError("no open EPUB file is available for this item")
        r = await self._get(f"{ARCHIVE}/download/{ident}/{quote(names[0])}")
        if not r.content.startswith(b"PK"):
            raise ApiError("the download wasn't an EPUB file")
        return (f"{book.author} - {book.title}.epub" if book.author else f"{book.title}.epub"), r.content

    async def cover(self, book: Book) -> bytes | None:
        if not book.cover:
            return None
        try:
            r = await self.http.get(book.cover)
            r.raise_for_status()
        except httpx.HTTPError:
            return None
        return r.content



def _license(url: str) -> str:
    u = url.lower()
    if "publicdomain" in u or "/zero/" in u:
        return "public domain"
    m = re.search(r"/licenses/([a-z-]+)/", u)
    return f"CC {m.group(1).upper()}" if m else "open licence"
