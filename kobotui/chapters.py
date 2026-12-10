from __future__ import annotations

from rich.markup import escape
from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Static

from . import library, subs
from .mangadex import ApiError, Chapter, Manga, dedupe


class ChaptersScreen(Screen):
    BINDINGS = [
        Binding("escape", "back", "Back"),
        Binding("space", "toggle", "Mark"),
        Binding("a", "mark_all", "Mark all new"),
        Binding("c", "clear", "Clear"),
        Binding("r", "range", "Range"),
        Binding("enter,d", "download", "Download"),
        Binding("l", "language", "Language"),
        Binding("g", "dupes", "Duplicates"),
        Binding("f", "follow", "Follow"),
    ]

    def __init__(self, manga: Manga, langs: list[str] | None = None):
        super().__init__()
        self.manga = manga
        self.langs = langs or self._default_langs()
        self.all: list[Chapter] = []
        self.shown: list[Chapter] = []
        self.marked: set[str] = set()
        self.have: set[str] = set()
        self.anchor: int | None = None
        self.hide_dupes = True
        self._lang_cycle: list[list[str]] = []

    def _default_langs(self) -> list[str]:
        want = [l for l in self.app.cfg.languages if l in self.manga.langs] or self.manga.langs[:1]
        return want or self.app.cfg.languages

    def compose(self) -> ComposeResult:
        yield Static("", id="ch-title")
        yield Static("", id="ch-status")
        yield DataTable(cursor_type="row", zebra_stripes=True, id="ch-table")
        yield Footer()

    def on_mount(self) -> None:
        self.hide_dupes = self.app.cfg.hide_duplicates
        t = self.query_one(DataTable)
        t.add_column("", width=2, key="mark")
        t.add_column("Vol", width=5, key="vol")
        t.add_column("Ch", width=7, key="ch")
        t.add_column("Title", width=56, key="title")
        t.add_column("Lang", width=6, key="lang")
        t.add_column("Group", width=22, key="group")
        t.add_column("Pg", width=4, key="pg")
        t.add_column("", width=12, key="state")
        t.focus()
        # language cycle: configured/default first, then each available language, then all
        cyc = [self.langs] + [[l] for l in self.manga.langs if [l] != self.langs]
        if len(self.manga.langs) > 1:
            cyc.append(list(self.manga.langs))
        self._lang_cycle = cyc
        self.fetch()

    @work(exclusive=True, group="chapters")
    async def fetch(self) -> None:
        self.query_one("#ch-status", Static).update("[dim]Loading chapters…[/]")
        try:
            self.all = await self.app.api.chapters(self.manga.id, self.langs,
                                                   self.app.cfg.content_ratings)
        except ApiError as e:
            self.query_one("#ch-status", Static).update(f"[red]{escape(str(e))}[/]")
            return
        self.have = library.downloaded_ids(self.app.cfg.library_path, self.manga)
        self.rebuild()

    def _queued(self) -> set[str]:
        return {j.chapter.id for j in self.app.dl.jobs if j.active}

    def rebuild(self) -> None:
        self.shown = dedupe(self.all) if self.hide_dupes else list(self.all)
        t = self.query_one(DataTable)
        t.clear()
        queued = self._queued()
        for c in self.shown:
            t.add_row(*self._cells(c, queued), key=c.id)
        self.refresh_status()
        self.query_one("#ch-title", Static).update(
            f"[b $accent]{'★ ' if subs.is_following(self.manga.id) else ''}{escape(self.manga.title)}[/]  "
            f"[dim]{', '.join(self.langs)}[/]")

    def _cells(self, c: Chapter, queued: set[str]):
        if c.id in self.have:
            state = Text("✓ downloaded", style="green")
        elif c.id in queued:
            state = Text("⧗ queued", style="yellow")
        else:
            state = Text("")
        return (Text("●", style="bold green") if c.id in self.marked else Text(" "),
                c.volume or "", c.number or "—", Text(c.title, no_wrap=True, overflow="ellipsis"),
                c.lang, Text(c.group, style="dim", no_wrap=True, overflow="ellipsis"),
                str(c.pages), state)

    def refresh_status(self) -> None:
        if not self.all:
            hint = (f"{self.app.api.skipped_external} chapters exist but are hosted by the official publisher "
                    "(no pages on MangaDex), so they can't be downloaded here. " if self.app.api.skipped_external else "")
            others = [l for l in self.manga.langs if l not in self.langs]
            self.query_one("#ch-status", Static).update(
                f"[yellow]No downloadable chapters in {', '.join(self.langs)}.[/] {hint}"
                + ("[dim]Press l to try another language.[/]" if others else ""))
            return
        new = sum(c.id not in self.have for c in self.shown)
        dup = len(self.all) - len(dedupe(self.all))
        self.query_one("#ch-status", Static).update(
            f"[b]{len(self.shown)}[/] chapters · [b]{new}[/] not downloaded · "
            f"[b $accent]{len(self.marked)}[/] marked"
            + (f" · [dim]{dup} alternate releases {'hidden' if self.hide_dupes else 'shown'} (g)[/]" if dup else ""))

    def _row(self) -> int:
        return self.query_one(DataTable).cursor_row

    def _refresh_row(self, c: Chapter) -> None:
        t = self.query_one(DataTable)
        cells = self._cells(c, self._queued())
        for key, val in zip(("mark", "vol", "ch", "title", "lang", "group", "pg", "state"), cells):
            t.update_cell(c.id, key, val)

    # ---- actions
    def action_back(self) -> None:
        self.app.pop_screen()

    def action_toggle(self) -> None:
        if not self.shown:
            return
        i = self._row()
        c = self.shown[i]
        self.marked.symmetric_difference_update({c.id})
        self.anchor = i
        self._refresh_row(c)
        self.refresh_status()
        t = self.query_one(DataTable)
        if i < len(self.shown) - 1:
            t.move_cursor(row=i + 1)

    def action_mark_all(self) -> None:
        self.marked = {c.id for c in self.shown if c.id not in self.have}
        self.rebuild()

    def action_clear(self) -> None:
        self.marked.clear()
        self.rebuild()

    def action_range(self) -> None:
        if self.anchor is None:
            self.app.notify("Mark a chapter with Space first, then move and press r", severity="warning")
            return
        a, b = sorted((self.anchor, self._row()))
        for c in self.shown[a:b + 1]:
            if c.id not in self.have:
                self.marked.add(c.id)
        self.rebuild()
        self.query_one(DataTable).move_cursor(row=b)

    def action_follow(self) -> None:
        if subs.is_following(self.manga.id):
            subs.unfollow(self.manga.id)
            self.app.notify(f"Unfollowed {self.manga.title}")
            self.rebuild()
            return
        self._follow()

    @work(group="follow")
    async def _follow(self) -> None:
        try:
            n = await subs.follow(self.app.api, self.app.cfg, self.manga, list(self.langs), list(self.all))
        except ApiError as e:
            self.app.notify(str(e), severity="error")
            return
        self.rebuild()
        self.app.notify(f"Following {self.manga.title} ({', '.join(self.langs)}). "
                        f"The {n} chapters out now count as seen.", title="★ Followed")

    def action_dupes(self) -> None:
        self.hide_dupes = not self.hide_dupes
        self.rebuild()

    def action_language(self) -> None:
        if len(self._lang_cycle) < 2:
            self.app.notify("This manga has only one translation", severity="warning")
            return
        i = self._lang_cycle.index(self.langs) if self.langs in self._lang_cycle else -1
        self.langs = self._lang_cycle[(i + 1) % len(self._lang_cycle)]
        self.marked.clear()
        self.fetch()

    def action_download(self) -> None:
        if not self.shown:
            return
        picks = [c for c in self.shown if c.id in self.marked] or [self.shown[self._row()]]
        picks = [c for c in picks if c.id not in self.have]
        if not picks:
            self.app.notify("Already downloaded", severity="warning")
            return
        jobs = self.app.dl.add(self.manga, picks)
        self.marked.clear()
        self.rebuild()
        self.app.notify(f"Queued {len(jobs)} chapter{'s' * (len(jobs) != 1)} — see the Queue tab (2)",
                        title=self.manga.title)

    def job_changed(self, job) -> None:
        """Called by the app when a download finishes so ✓ marks stay current."""
        if job.chapter.manga_id == self.manga.id and job.state.value == "done":
            self.have.add(job.chapter.id)
        if self.shown:
            for c in self.shown:
                if c.id == job.chapter.id:
                    try:
                        self._refresh_row(c)
                    except Exception:
                        pass
            self.refresh_status()
