from __future__ import annotations

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Select, Static, Switch

from .config import RATINGS, Config


class Confirm(ModalScreen[bool]):
    BINDINGS = [Binding("escape,n", "no", "No"), Binding("y,enter", "yes", "Yes")]

    def __init__(self, text: str, yes: str = "Yes", danger: bool = False):
        super().__init__()
        self.text, self.yes, self.danger = text, yes, danger

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(self.text, classes="dialog-text")
            with Horizontal(classes="dialog-buttons"):
                yield Button("Cancel", id="no")
                yield Button(self.yes, id="yes", variant="error" if self.danger else "primary")

    @on(Button.Pressed, "#yes")
    def action_yes(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#no")
    def action_no(self) -> None:
        self.dismiss(False)


class Help(ModalScreen[None]):
    BINDINGS = [Binding("escape,q,question_mark,enter", "close", "Close")]
    TEXT = """[b]Kobo Manager[/b]

[b $accent]Global[/]
  [b]1-6[/] / [b]F1-F6[/]   switch tab        [b]m[/]   mount Kobo      [b]e[/]   eject Kobo
  [b]F10[/] / [b],[/]       settings          [b]?[/]   this help       [b]Ctrl+Q[/]  quit

[b $accent]Manga[/]
  [b]s[/]  switch source (MangaDex / Webtoons)   [b]/[/]  focus search box   [b]Enter[/]  chapters of the highlighted manga
  [b]n[/] / [b]p[/]  next / previous page of results
  [b]f[/]  follow / unfollow (★)   [b]F[/]  list the manga you follow

[b $accent]Books[/]
  [b]s[/]  switch source (Gutenberg / Standard Ebooks / Internet Archive / Wikisource)   [b]/[/]  focus search box
  [b]Enter[/]  download to your books folder   [b]t[/]  download and send to the Kobo   [b]n[/] / [b]p[/]  page

[b $accent]Chapter picker[/]
  [b]Space[/] mark   [b]a[/] mark all new   [b]c[/] clear marks   [b]r[/] mark range from last mark
  [b]Enter[/]/[b]d[/] download marked (or the highlighted one)   [b]l[/] switch language
  [b]g[/] show/hide duplicate releases   [b]f[/] follow / unfollow   [b]Esc[/] back

[b $accent]Queue[/]
  [b]c[/] cancel   [b]r[/] retry   [b]x[/] clear finished   [b]s[/] auto-send to Kobo on/off

[b $accent]Library[/]
  [b]Space[/] mark   [b]a[/] mark all   [b]s[/] send to Kobo   [b]S[/] sync everything new
  [b]u[/] fetch new chapters   [b]f[/] follow   [b]d[/] delete   [b]o[/] open folder   [b]/[/] filter series

[b $accent]Send files[/]
  [b]Space[/] stage file/folder   [b]Enter[/] open folder   [b]Backspace[/] up   [b].[/] hidden files
  [b]~[/] home   [b]t[/] send staged   [b]x[/] remove staged   [b]Tab[/] switch panes
  Paste or drop a path into the path box to stage it directly.

[b $accent]Kobo[/]
  [b]Space[/] mark   [b]d[/] delete marked   [b]r[/] refresh   [b]Enter[/] open folder"""

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            with VerticalScroll():
                yield Static(self.TEXT)
            yield Static("[dim]Esc to close[/]", classes="dialog-hint")

    def action_close(self) -> None:
        self.dismiss(None)


class Settings(ModalScreen[bool]):
    BINDINGS = [Binding("escape", "cancel", "Cancel"), Binding("ctrl+s", "save", "Save")]

    def __init__(self, cfg: Config):
        super().__init__()
        self.cfg = cfg

    def _row(self, label: str, widget, hint: str = "") -> ComposeResult:
        with Horizontal(classes="setting"):
            yield Label(label, classes="setting-label")
            yield widget
        if hint:
            yield Static(hint, classes="setting-hint")

    def compose(self) -> ComposeResult:
        c = self.cfg
        with Vertical(classes="dialog wide"):
            yield Static("[b]Settings[/]", classes="dialog-title")
            with VerticalScroll():
                yield Static("Downloads", classes="setting-section")
                yield from self._row("Manga folder (local)", Input(c.library, id="library"))
                yield from self._row("Books folder (local)", Input(c.books_library, id="books_library"))
                yield from self._row("Languages", Input(",".join(c.languages), id="languages"),
                                     "Comma separated MangaDex codes: en, es, es-la, pt-br, fr, de, ja…")
                yield from self._row("Content ratings", Input(",".join(c.content_ratings), id="ratings"),
                                     "Any of: " + ", ".join(RATINGS))
                yield from self._row("Data saver", Switch(c.data_saver, id="data_saver"),
                                     "Smaller, recompressed pages (faster, lower quality)")
                yield from self._row("Hide duplicate releases", Switch(c.hide_duplicates, id="hide_duplicates"))
                yield from self._row("Show covers", Switch(c.covers, id="covers"))
                yield from self._row("Chapters at once", Input(str(c.chapter_concurrency), id="chapter_concurrency"))
                yield from self._row("Pages at once", Input(str(c.image_concurrency), id="image_concurrency"))
                yield Static("Kobo", classes="setting-section")
                yield from self._row("Mount path", Input(c.kobo_path, id="kobo_path", placeholder="auto-detect"),
                                     "Leave empty to detect the Kobo automatically")
                yield from self._row("Manga folder", Input(c.kobo_manga_dir, id="kobo_manga_dir"))
                yield from self._row("Files folder", Input(c.kobo_files_dir, id="kobo_files_dir"))
                yield from self._row("Docs → EPUB", Switch(c.convert_docs, id="convert_docs"),
                                     "Convert docx/odt/md/… with pandoc so the Kobo can open them")
                yield from self._row("EPUB → KEPUB", Switch(c.kepubify, id="kepubify"),
                                     "Faster page turns and stats; needs kepubify")
                yield from self._row("Auto-send downloads", Switch(c.auto_send, id="auto_send"),
                                     "Push each finished chapter to a connected Kobo")
                yield from self._row("Popup on connect", Switch(c.prompt_on_connect, id="prompt_on_connect"),
                                     "When the Kobo is plugged in: download new chapters / open this app / nothing")
                yield from self._row("Eject when done", Switch(c.eject_after, id="eject_after"))
            with Horizontal(classes="dialog-buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("Save", id="save", variant="primary")

    def _val(self, id_: str):
        return self.query_one(f"#{id_}")

    @on(Button.Pressed, "#save")
    def action_save(self) -> None:
        c = self.cfg
        csv = lambda s: [x.strip() for x in s.split(",") if x.strip()]  # noqa: E731
        c.library = self._val("library").value.strip() or c.library
        c.books_library = self._val("books_library").value.strip() or c.books_library
        c.languages = csv(self._val("languages").value) or ["en"]
        c.content_ratings = [r for r in csv(self._val("ratings").value) if r in RATINGS] or ["safe"]
        for k in ("data_saver", "hide_duplicates", "covers", "convert_docs", "kepubify",
                  "auto_send", "eject_after", "prompt_on_connect"):
            setattr(c, k, self._val(k).value)
        for k in ("chapter_concurrency", "image_concurrency"):
            try:
                setattr(c, k, max(1, min(16, int(self._val(k).value))))
            except ValueError:
                pass
        c.kobo_path = self._val("kobo_path").value.strip()
        c.kobo_manga_dir = self._val("kobo_manga_dir").value.strip().strip("/") or "Manga"
        c.kobo_files_dir = self._val("kobo_files_dir").value.strip().strip("/")
        self.dismiss(True)

    @on(Button.Pressed, "#cancel")
    def action_cancel(self) -> None:
        self.dismiss(False)
