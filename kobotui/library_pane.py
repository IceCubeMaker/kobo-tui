from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.widget import Widget
from textual.widgets import DataTable, Input, Static

from . import kobo, library, subs
from .mangadex import ApiError, Manga
from .modals import Confirm
from .util import human


class LibraryPane(Widget):
    BINDINGS = [
        Binding("space", "toggle", "Mark"),
        Binding("a", "mark_all", "Mark all"),
        Binding("s", "send", "Send to Kobo"),
        Binding("S", "sync", "Sync all"),
        Binding("u", "update", "New chapters"),
        Binding("f", "follow", "Follow"),
        Binding("d", "delete", "Delete"),
        Binding("o", "open_folder", "Open folder"),
        Binding("slash", "filter", "Filter"),
        Binding("tab", "swap", "Switch list", show=False),
    ]

    def __init__(self, **kw):
        super().__init__(**kw)
        self.series: list[library.Series] = []
        self.cur: library.Series | None = None
        self.marked: set[Path] = set()
        self.flt = ""

    def compose(self) -> ComposeResult:
        yield Input(placeholder="Filter series…", id="lib-filter")
        yield Static("", id="lib-status")
        with Horizontal(id="lib-body"):
            yield DataTable(cursor_type="row", zebra_stripes=True, id="lib-series")
            yield DataTable(cursor_type="row", zebra_stripes=True, id="lib-items")

    def on_mount(self) -> None:
        s = self.query_one("#lib-series", DataTable)
        s.add_column("Series", width=30, key="name")
        s.add_column("Files", width=6, key="n")
        s.add_column("Size", width=9, key="size")
        i = self.query_one("#lib-items", DataTable)
        i.add_column("", width=2, key="mark")
        i.add_column("File", width=52, key="name")
        i.add_column("Size", width=9, key="size")
        i.add_column("On Kobo", width=8, key="kobo")
        self.reload()

    def focus_default(self) -> None:
        self.query_one("#lib-series", DataTable).focus()

    # ---- data
    def reload(self) -> None:
        self.series = library.scan(self.app.cfg.library_path)
        self.render_series()

    def render_series(self) -> None:
        s = self.query_one("#lib-series", DataTable)
        s.clear()
        keep = self.cur.name if self.cur else None
        shown = [x for x in self.series if self.flt.lower() in x.name.lower()]
        followed = subs.load()
        for x in shown:
            star = "★ " if x.meta.get("manga_id") in followed else ""
            s.add_row(Text(star + x.name, no_wrap=True, overflow="ellipsis"), str(len(x.items)),
                      human(x.size), key=x.name)
        total = sum(x.size for x in self.series)
        self.query_one("#lib-status", Static).update(
            f"[b]{len(self.series)}[/] series · {sum(len(x.items) for x in self.series)} files · "
            f"{human(total)}   [dim]{self.app.cfg.library_path}[/]")
        if shown:
            idx = next((n for n, x in enumerate(shown) if x.name == keep), 0)
            s.move_cursor(row=idx)
            self.show_series(shown[idx])
        else:
            self.cur = None
            self.query_one("#lib-items", DataTable).clear()

    def _on_kobo(self, item: library.Item, series: library.Series) -> str:
        dev = self.app.device
        if not dev:
            return ""
        mdir = self.app.cfg.kobo_manga_dir
        target = kobo.plan(item.path, f"{mdir}/{series.name}", self.app.cfg, sizes=False)
        return "✓" if target and all((dev.path / t.dest).exists() for t in target) else "—"

    def show_series(self, s: library.Series) -> None:
        self.cur = s
        t = self.query_one("#lib-items", DataTable)
        t.clear()
        for it in s.items:
            t.add_row(Text("●", style="bold green") if it.path in self.marked else Text(" "),
                      Text(it.name, no_wrap=True, overflow="ellipsis"), human(it.size),
                      Text(self._on_kobo(it, s), style="green"), key=str(it.path))

    @on(DataTable.RowHighlighted, "#lib-series")
    def _hl(self, event: DataTable.RowHighlighted) -> None:
        s = next((x for x in self.series if x.name == event.row_key.value), None)
        if s and s is not self.cur:
            self.show_series(s)

    @on(DataTable.RowSelected, "#lib-series")
    def _enter(self, event: DataTable.RowSelected) -> None:
        event.stop()
        self.query_one("#lib-items", DataTable).focus()

    @on(Input.Changed, "#lib-filter")
    def _filter(self, event: Input.Changed) -> None:
        self.flt = event.value
        self.render_series()

    @on(Input.Submitted, "#lib-filter")
    def _filter_done(self, event: Input.Submitted) -> None:
        self.focus_default()

    def action_filter(self) -> None:
        self.query_one("#lib-filter", Input).focus()

    def action_swap(self) -> None:
        a, b = self.query_one("#lib-series", DataTable), self.query_one("#lib-items", DataTable)
        (b if a.has_focus else a).focus()

    # ---- marks
    def _items_focused(self) -> bool:
        return self.query_one("#lib-items", DataTable).has_focus

    def action_toggle(self) -> None:
        t = self.query_one("#lib-items", DataTable)
        if not (self._items_focused() and t.row_count):
            return
        p = Path(t.coordinate_to_cell_key(t.cursor_coordinate).row_key.value)
        self.marked.symmetric_difference_update({p})
        t.update_cell(str(p), "mark", Text("●", style="bold green") if p in self.marked else Text(" "))
        if t.cursor_row < t.row_count - 1:
            t.move_cursor(row=t.cursor_row + 1)

    def action_mark_all(self) -> None:
        if self.cur:
            self.marked = set(i.path for i in self.cur.items) if not all(
                i.path in self.marked for i in self.cur.items) else set()
            self.show_series(self.cur)

    # ---- sending
    def _plan(self, s: library.Series, only: set[Path] | None = None):
        items = []
        for it in s.items:
            if only is None or it.path in only:
                items += kobo.plan(it.path, f"{self.app.cfg.kobo_manga_dir}/{s.name}", self.app.cfg)
        return items

    def action_send(self) -> None:
        if not self.cur:
            return
        marked = {p for p in self.marked if any(i.path == p for i in self.cur.items)}
        if not marked and self._items_focused():
            t = self.query_one("#lib-items", DataTable)
            if t.row_count:
                marked = {Path(t.coordinate_to_cell_key(t.cursor_coordinate).row_key.value)}
        items = self._plan(self.cur, marked or None)
        self.app.start_send(items, self.cur.name)

    def action_sync(self) -> None:
        items = [i for s in self.series for i in self._plan(s)]
        self.app.start_send(items, "whole library")

    def transfer_done(self) -> None:
        if self.cur:
            self.show_series(self.cur)

    # ---- update / delete / open
    @work(exclusive=True, group="lib-update")
    async def action_update(self) -> None:
        s = self.cur
        if not s:
            return
        mid = s.meta.get("manga_id")
        if not mid:
            self.app.notify("This series wasn't downloaded by kobo-tui, so there's no MangaDex link. "
                            "Search for it and download chapters once to link it.", severity="warning")
            return
        cfg = self.app.cfg
        langs = s.meta.get("languages") or cfg.languages
        try:
            chs = await self.app.api.chapters(mid, langs, cfg.content_ratings)
            from .mangadex import dedupe
            chs = dedupe(chs)
        except ApiError as e:
            self.app.notify(str(e), severity="error")
            return
        manga = Manga(id=mid, title=s.meta.get("title") or s.name)
        have = library.downloaded_ids(cfg.library_path, manga)
        new = [c for c in chs if c.id not in have]
        if not new:
            self.app.notify("Up to date", title=s.name)
            return
        self.app.dl.add(manga, new)
        self.app.notify(f"Queued {len(new)} new chapter{'s' * (len(new) != 1)}", title=s.name)

    @work(group="follow")
    async def action_follow(self) -> None:
        s = self.cur
        mid = s.meta.get("manga_id") if s else None
        if not mid:
            self.app.notify("Not linked to MangaDex yet — download a chapter of it from Search first",
                            severity="warning")
            return
        if subs.is_following(mid):
            subs.unfollow(mid)
            self.app.notify(f"Unfollowed {s.name}")
        else:
            manga = Manga(id=mid, title=s.meta.get("title") or s.name, langs=s.meta.get("languages", []))
            try:
                n = await subs.follow(self.app.api, self.app.cfg, manga,
                                      s.meta.get("languages") or None)
            except ApiError as e:
                self.app.notify(str(e), severity="error")
                return
            self.app.notify(f"Following {s.name}; the {n} chapters out now count as seen", title="★ Followed")
        self.render_series()

    def action_delete(self) -> None:
        s = self.cur
        if not s:
            return
        if self._items_focused():
            targets = [p for p in self.marked if p.parent == s.path]
            if not targets:
                t = self.query_one("#lib-items", DataTable)
                if not t.row_count:
                    return
                targets = [Path(t.coordinate_to_cell_key(t.cursor_coordinate).row_key.value)]
            what = f"{len(targets)} file(s) from {s.name}"
        else:
            targets, what = [s.path], f"the whole series “{s.name}” ({len(s.items)} files)"

        def done(ok: bool | None) -> None:
            if not ok:
                return
            for p in targets:
                shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
            self.marked -= set(targets)
            self.reload()

        self.app.push_screen(Confirm(f"Delete {what} from this computer?\n[dim]The copy on the Kobo is kept.[/]",
                                     "Delete", danger=True), done)

    def action_open_folder(self) -> None:
        p = self.cur.path if self.cur else self.app.cfg.library_path
        if shutil.which("xdg-open"):
            subprocess.Popen(["xdg-open", str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
