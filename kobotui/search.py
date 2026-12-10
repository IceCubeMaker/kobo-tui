from __future__ import annotations

from pathlib import Path

from rich.markup import escape
from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widget import Widget
from textual.widgets import DataTable, Input, Static

from . import subs
from .sources import MANGA_SOURCES
from .mangadex import ApiError, Manga

try:  # real inline images on kitty/sixel terminals; text-only otherwise
    from textual_image.widget import Image as CoverImage
    HAVE_IMAGE = True
except Exception:  # pragma: no cover
    CoverImage = None
    HAVE_IMAGE = False

PAGE = 25
STATUS_COLOR = {"ongoing": "green", "completed": "cyan", "hiatus": "yellow", "cancelled": "red"}
CACHE = Path.home() / ".cache" / "kobo-tui" / "covers"


class SearchPane(Widget):
    BINDINGS = [
        Binding("slash", "focus_search", "Search"),
        Binding("n", "next_page", "Next page"),
        Binding("p", "prev_page", "Prev page"),
        Binding("enter", "open", "Chapters"),
        Binding("f", "follow", "Follow"),
        Binding("F", "following", "Following"),
        Binding("s", "cycle_source", "Source"),
    ]

    def __init__(self, **kw):
        super().__init__(**kw)
        self.results: dict[str, Manga] = {}
        self.query_text = ""
        self.page_off = 0
        self.total = 0
        self.source = "mangadex"

    def _placeholder(self) -> str:
        label = MANGA_SOURCES[self.source]
        return (f"Search {label} — press Enter. Empty search shows the most followed."
                if self.source == "mangadex" else f"Search {label} — type a title and press Enter.")

    def action_cycle_source(self) -> None:
        keys = list(MANGA_SOURCES)
        self.source = keys[(keys.index(self.source) + 1) % len(keys)]
        self.page_off = 0
        self.query_one("#q", Input).placeholder = self._placeholder()
        self.app.notify(f"Source: {MANGA_SOURCES[self.source]}")
        self.load()

    def compose(self) -> ComposeResult:
        yield Input(placeholder=self._placeholder(), id="q")
        yield Static("", id="search-status")
        with Horizontal(id="search-body"):
            yield DataTable(cursor_type="row", zebra_stripes=True, id="results")
            with VerticalScroll(id="details"):
                if HAVE_IMAGE and self.app.cfg.covers:
                    yield CoverImage(id="cover")
                yield Static("[dim]Highlight a manga to see its details.[/]", id="detail-text")

    def on_mount(self) -> None:
        t = self.query_one("#results", DataTable)
        t.add_column("Title", width=40, key="title")
        t.add_column("Year", width=5, key="year")
        t.add_column("Status", width=10, key="status")
        t.add_column("Langs", width=12, key="langs")
        self.load()

    def focus_default(self) -> None:
        self.query_one("#results", DataTable).focus()

    # ---- loading
    @work(exclusive=True, group="search")
    async def load(self) -> None:
        status = self.query_one("#search-status", Static)
        status.update("[dim]Searching…[/]")
        cfg = self.app.cfg
        try:
            items, total = await self.app.api.search(
                self.query_text, offset=self.page_off, limit=PAGE,
                langs=cfg.languages, ratings=cfg.content_ratings, source=self.source)
        except ApiError as e:
            status.update(f"[red]{escape(str(e))}[/]")
            return
        self.total = total
        self.results = {m.id: m for m in items}
        t = self.query_one("#results", DataTable)
        t.clear()
        followed = subs.load()
        for m in items:
            t.add_row(
                Text(("★ " if m.id in followed else "") + m.title, overflow="ellipsis", no_wrap=True),
                str(m.year or ""),
                Text(m.status, style=STATUS_COLOR.get(m.status, "")),
                Text(",".join(m.langs[:3]) + ("…" if len(m.langs) > 3 else ""), style="dim"),
                key=m.id)
        what = f"“{escape(self.query_text)}”" if self.query_text else (
            "most followed" if self.source == "mangadex" else "type a title to search")
        what = f"{MANGA_SOURCES[self.source]} · {what}"
        first = self.page_off + 1 if items else 0
        status.update(f"[b]{what}[/]  [dim]{first}–{self.page_off + len(items)} of {total}"
                      f"  ·  n/p page  ·  Enter chapters[/]")
        if items:
            t.move_cursor(row=0)
            self.show(items[0])
        else:
            self.query_one("#detail-text", Static).update("[dim]No results.[/]")

    @on(Input.Submitted, "#q")
    def _submit(self, event: Input.Submitted) -> None:
        self.query_text, self.page_off = event.value.strip(), 0
        self.load()
        self.focus_default()

    def action_focus_search(self) -> None:
        self.query_one("#q", Input).focus()

    def action_next_page(self) -> None:
        if self.page_off + PAGE < self.total:
            self.page_off += PAGE
            self.load()

    def action_prev_page(self) -> None:
        if self.page_off > 0:
            self.page_off = max(0, self.page_off - PAGE)
            self.load()

    # ---- details
    @on(DataTable.RowHighlighted, "#results")
    def _highlight(self, event: DataTable.RowHighlighted) -> None:
        m = self.results.get(event.row_key.value or "")
        if m:
            self.show(m)

    def show(self, m: Manga) -> None:
        desc = m.description.split("\n---")[0].strip()
        if len(desc) > 900:
            desc = desc[:900].rsplit(" ", 1)[0] + "…"
        meta = [f"[b $accent]{escape(m.title)}[/]"]
        if m.alt:
            meta.append(f"[dim]{escape(m.alt[0])}[/]")
        line = []
        if m.authors:
            line.append(escape(", ".join(m.authors[:3])))
        if m.year:
            line.append(str(m.year))
        line.append(f"[{STATUS_COLOR.get(m.status, 'white')}]{m.status or '?'}[/]")
        if m.rating and m.rating != "safe":
            line.append(f"[yellow]{m.rating}[/]")
        meta.append("  ·  ".join(line))
        if m.tags:
            meta.append("[dim]" + escape(" · ".join(m.tags[:10])) + "[/]")
        meta.append(f"[dim]Translations: {escape(', '.join(m.langs) or '—')}[/]")
        meta += ["", escape(desc) if desc else "[dim]No description.[/]"]
        self.query_one("#detail-text", Static).update("\n".join(meta))
        self.cover(m)

    @work(exclusive=True, group="cover")
    async def cover(self, m: Manga) -> None:
        if not (HAVE_IMAGE and self.app.cfg.covers):
            return
        img = self.query_one("#cover", CoverImage)
        data = await self.app.api.cover(m)
        if not data:
            img.image = None
            return
        CACHE.mkdir(parents=True, exist_ok=True)
        p = CACHE / f"{m.id}.jpg"
        if not p.exists():
            p.write_bytes(data)
        img.image = str(p)

    # ---- follow
    def _highlighted(self) -> Manga | None:
        t = self.query_one("#results", DataTable)
        if not t.row_count:
            return None
        return self.results.get(t.coordinate_to_cell_key(t.cursor_coordinate).row_key.value or "")

    def action_follow(self) -> None:
        m = self._highlighted()
        if not m:
            return
        if subs.is_following(m.id):
            subs.unfollow(m.id)
            self.app.notify(f"Unfollowed {m.title}")
            self._retitle(m)
        else:
            self._follow(m)

    def _retitle(self, m: Manga) -> None:
        t = self.query_one("#results", DataTable)
        star = "★ " if subs.is_following(m.id) else ""
        try:
            t.update_cell(m.id, "title", Text(star + m.title, overflow="ellipsis", no_wrap=True))
        except Exception:
            pass

    @work(group="follow")
    async def _follow(self, m: Manga) -> None:
        try:
            n = await subs.follow(self.app.api, self.app.cfg, m)
        except ApiError as e:
            self.app.notify(str(e), severity="error")
            return
        self._retitle(m)
        self.app.notify(f"Following {m.title}. The {n} chapters out now count as seen; "
                        "new ones will be offered when your Kobo connects.", title="★ Followed")

    def action_following(self) -> None:
        mine = subs.load()
        if not mine:
            self.app.notify("You aren't following anything yet — press f on a manga", severity="warning")
            return
        items = [subs.as_manga(i, s) for i, s in mine.items()]
        self.results = {m.id: m for m in items}
        t = self.query_one("#results", DataTable)
        t.clear()
        for m in sorted(items, key=lambda m: m.title.lower()):
            t.add_row(Text("★ " + m.title, no_wrap=True, overflow="ellipsis"), str(m.year or ""),
                      Text(m.status, style=STATUS_COLOR.get(m.status, "")),
                      Text(",".join(mine[m.id].get("watch", [])), style="dim"), key=m.id)
        self.query_one("#search-status", Static).update(
            f"[b]★ Following[/]  [dim]{len(items)} manga · f unfollow · Enter chapters · / search[/]")
        t.move_cursor(row=0)

    # ---- open chapter picker
    def action_open(self) -> None:
        t = self.query_one("#results", DataTable)
        if not t.has_focus or not t.row_count:
            return
        key = t.coordinate_to_cell_key(t.cursor_coordinate).row_key.value
        if key in self.results:
            from .chapters import ChaptersScreen
            self.app.push_screen(ChaptersScreen(self.results[key]))

    @on(DataTable.RowSelected, "#results")
    def _selected(self, event: DataTable.RowSelected) -> None:
        event.stop()
        self.action_open()
