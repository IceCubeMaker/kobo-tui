"""Books tab: search free ebook sources, download them, and send them to the Kobo."""
from __future__ import annotations

from pathlib import Path

from rich.markup import escape
from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.widget import Widget
from textual.widgets import DataTable, Input, Static

from . import kobo
from .books import BOOK_SOURCES, PER_PAGE, Book
from .mangadex import ApiError
from .util import human, safe_filename

try:
    from textual_image.widget import Image as CoverImage
    HAVE_IMAGE = True
except Exception:  # pragma: no cover
    CoverImage = None
    HAVE_IMAGE = False

CACHE = Path.home() / ".cache" / "kobo-tui" / "covers"


class BooksPane(Widget):
    BINDINGS = [
        Binding("slash", "focus_search", "Search"),
        Binding("s", "cycle_source", "Source"),
        Binding("n", "next_page", "Next page"),
        Binding("p", "prev_page", "Prev page"),
        Binding("enter", "download", "Download"),
        Binding("t", "download_send", "Download + send"),
    ]

    def __init__(self, **kw):
        super().__init__(**kw)
        self.results: dict[str, Book] = {}
        self.source = "gutenberg"
        self.query_text = ""
        self.page = 0
        self.busy: set[str] = set()

    def _placeholder(self) -> str:
        return f"Search {BOOK_SOURCES[self.source]} — press Enter. Empty search shows the most popular." if self.source != "wikisource" else f"Search {BOOK_SOURCES[self.source]} — type a title and press Enter."

    def compose(self) -> ComposeResult:
        yield Input(placeholder=self._placeholder(), id="bq")
        yield Static("", id="books-status")
        with Horizontal(id="books-body"):
            yield DataTable(cursor_type="row", zebra_stripes=True, id="book-results")
            with VerticalScroll(id="book-details"):
                if HAVE_IMAGE and self.app.cfg.covers:
                    yield CoverImage(id="book-cover")
                yield Static("[dim]Highlight a book to see its details.[/]", id="book-text")

    def on_mount(self) -> None:
        t = self.query_one("#book-results", DataTable)
        t.add_column("Title", width=44, key="title")
        t.add_column("Author", width=26, key="author")
        t.add_column("", width=14, key="state")
        self.load()

    def focus_default(self) -> None:
        self.query_one("#book-results", DataTable).focus()

    # ---- loading
    @work(exclusive=True, group="books")
    async def load(self) -> None:
        status = self.query_one("#books-status", Static)
        status.update("[dim]Searching…[/]")
        try:
            items = await self.app.books.search(self.source, self.query_text, self.page)
        except ApiError as e:
            status.update(f"[red]{escape(str(e))}[/]")
            return
        self.results = {b.id: b for b in items}
        t = self.query_one("#book-results", DataTable)
        t.clear()
        for b in items:
            t.add_row(Text(b.title, no_wrap=True, overflow="ellipsis"),
                      Text(b.author, no_wrap=True, overflow="ellipsis", style="dim"),
                      Text("✓ downloaded" if self._path(b).exists() else "", style="green"), key=b.id)
        what = f"“{escape(self.query_text)}”" if self.query_text else "most popular"
        first = self.page * PER_PAGE[self.source] + 1 if items else 0
        status.update(f"[b]{BOOK_SOURCES[self.source]} · {what}[/]  [dim]{first}–"
                      f"{self.page * PER_PAGE[self.source] + len(items)}  ·  s source  ·  n/p page  ·  "
                      f"Enter download  ·  t download + send[/]")
        if items:
            t.move_cursor(row=0)
            self.show(items[0])
        else:
            self.query_one("#book-text", Static).update("[dim]No results.[/]")

    @on(Input.Submitted, "#bq")
    def _submit(self, event: Input.Submitted) -> None:
        self.query_text, self.page = event.value.strip(), 0
        self.load()
        self.focus_default()

    def action_focus_search(self) -> None:
        self.query_one("#bq", Input).focus()

    def action_cycle_source(self) -> None:
        keys = list(BOOK_SOURCES)
        self.source = keys[(keys.index(self.source) + 1) % len(keys)]
        self.page = 0
        self.query_one("#bq", Input).placeholder = self._placeholder()
        self.load()

    def action_next_page(self) -> None:
        if len(self.results) >= PER_PAGE[self.source]:
            self.page += 1
            self.load()

    def action_prev_page(self) -> None:
        if self.page:
            self.page -= 1
            self.load()

    # ---- details
    @on(DataTable.RowHighlighted, "#book-results")
    def _highlight(self, event: DataTable.RowHighlighted) -> None:
        b = self.results.get(event.row_key.value or "")
        if b:
            self.show(b)

    def show(self, b: Book) -> None:
        lines = [f"[b $accent]{escape(b.title)}[/]", escape(b.author) or "[dim]unknown author[/]"]
        if b.info:
            lines.append(f"[dim]{escape(b.info)}[/]")
        lines += [f"[dim]{BOOK_SOURCES[b.source]} · {escape(b.url)}[/]", "",
                  "[dim]Enter downloads it to your books folder; t also sends it to the Kobo.[/]"]
        self.query_one("#book-text", Static).update("\n".join(lines))
        self.cover(b)

    @work(exclusive=True, group="book-cover")
    async def cover(self, b: Book) -> None:
        if not (HAVE_IMAGE and self.app.cfg.covers):
            return
        img = self.query_one("#book-cover", CoverImage)
        data = await self.app.books.cover(b)
        if not data:
            img.image = None
            return
        CACHE.mkdir(parents=True, exist_ok=True)
        p = CACHE / (b.id.replace(":", "_").replace("/", "_") + ".jpg")
        p.write_bytes(data)
        img.image = str(p)

    # ---- download
    def _path(self, b: Book) -> Path:
        ext = ".kepub.epub" if b.source == "standardebooks" else ".epub"
        stem = f"{b.author} - {b.title}" if b.author else b.title
        return self.app.cfg.books_path / safe_filename(stem, ext)

    def _highlighted(self) -> Book | None:
        t = self.query_one("#book-results", DataTable)
        if not t.row_count:
            return None
        return self.results.get(t.coordinate_to_cell_key(t.cursor_coordinate).row_key.value or "")

    def action_download(self) -> None:
        b = self._highlighted()
        if b:
            self.fetch(b, send=self.app.cfg.auto_send)

    def action_download_send(self) -> None:
        b = self._highlighted()
        if b:
            self.fetch(b, send=True)

    @work(group="book-download")
    async def fetch(self, b: Book, send: bool) -> None:
        if b.id in self.busy:
            return
        self.busy.add(b.id)
        t = self.query_one("#book-results", DataTable)
        try:
            dest = self._path(b)
            if not dest.exists():
                self._mark(t, b, Text("downloading…", style="yellow"))
                _, data = await self.app.books.download(b)
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_suffix(dest.suffix + ".part")
                tmp.write_bytes(data)
                tmp.replace(dest)
                self.app.notify(f"{b.title} — {human(len(data))}", title="Downloaded")
            self._mark(t, b, Text("✓ downloaded", style="green"))
            if send:
                self.app.start_send(kobo.plan(dest, self.app.cfg.kobo_files_dir, self.app.cfg), b.title)
        except ApiError as e:
            self._mark(t, b, Text("failed", style="red"))
            self.app.notify(str(e), title=b.title[:40], severity="error")
        except OSError as e:
            self._mark(t, b, Text("failed", style="red"))
            self.app.notify(f"Couldn't save: {e}", severity="error")
        finally:
            self.busy.discard(b.id)

    @staticmethod
    def _mark(t: DataTable, b: Book, text: Text) -> None:
        try:
            t.update_cell(b.id, "state", text)
        except Exception:  # row gone after a new search
            pass
