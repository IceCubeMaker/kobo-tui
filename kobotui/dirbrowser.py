"""A keyboard-driven directory table with multi-select, used for both the local disk and the Kobo."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.message import Message
from textual.widgets import DataTable, Static

from .util import human


class DirBrowser(Vertical):
    BINDINGS = [
        Binding("space", "toggle", "Mark"),
        Binding("enter", "open", "Open", show=False),
        Binding("backspace,left,h", "up", "Up"),
        Binding("full_stop", "hidden", "Hidden"),
        Binding("tilde", "home", "Home"),
    ]

    class Changed(Message):
        """The marked set changed."""

    class Navigated(Message):
        def __init__(self, path: Path):
            super().__init__()
            self.path = path

    def __init__(self, start: Path, marked: set[Path], *, root: Path | None = None,
                 hint: Callable[[Path], Text | str] | None = None, hint_title: str = "",
                 show_hidden: bool = False, **kw):
        super().__init__(**kw)
        self.cwd = start
        self.root = root
        self.marked = marked
        self.hint = hint
        self.hint_title = hint_title
        self.show_hidden = show_hidden

    def compose(self) -> ComposeResult:
        yield Static("", classes="browser-path")
        yield DataTable(cursor_type="row", zebra_stripes=True)

    @property
    def table(self) -> DataTable:
        return self.query_one(DataTable)

    def on_mount(self) -> None:
        t = self.table
        t.add_column("", width=2, key="mark")
        t.add_column("Name", width=46, key="name")
        t.add_column("Size", width=9, key="size")
        if self.hint:
            t.add_column(self.hint_title, width=26, key="hint")
        self.reload()

    def focus_table(self) -> None:
        self.table.focus()

    # ---- listing
    def _entries(self) -> list[Path]:
        try:
            with os.scandir(self.cwd) as it:
                es = [Path(e.path) for e in it if self.show_hidden or not e.name.startswith(".")]
        except OSError:
            return []
        es.sort(key=lambda p: (not p.is_dir(), p.name.lower()))
        return es

    def reload(self, keep: Path | None = None) -> None:
        t = self.table
        t.clear()
        shown = str(self.cwd)
        home = str(Path.home())
        if shown.startswith(home):
            shown = "~" + shown[len(home):]
        self.query_one(".browser-path", Static).update(f"[b]{shown}[/b]")
        entries = self._entries()
        row_of = 0
        for i, p in enumerate(entries):
            try:
                isdir = p.is_dir()
                size = "" if isdir else human(p.stat().st_size)
            except OSError:
                continue
            name = Text(p.name + ("/" if isdir else ""), style="bold" if isdir else "")
            mark = Text("●", style="bold green") if p in self.marked else Text(" ")
            cells = [mark, name, Text(size, justify="right")]
            if self.hint:
                cells.append(Text("" if isdir else str(self.hint(p))))
            t.add_row(*cells, key=str(p))
            if keep and p == keep:
                row_of = i
        if not entries:
            t.add_row(Text(""), Text("(empty)", style="dim"), "", *([""] if self.hint else []), key="")
        if keep:
            t.move_cursor(row=row_of)

    def current(self) -> Path | None:
        t = self.table
        if not t.row_count:
            return None
        key = t.coordinate_to_cell_key(t.cursor_coordinate).row_key.value
        return Path(key) if key else None

    def goto(self, path: Path, keep: Path | None = None) -> None:
        try:
            path = path.resolve()
        except OSError:
            return
        if self.root and self.root not in (path, *path.parents):
            return
        if not path.is_dir():
            return
        self.cwd = path
        self.reload(keep)
        self.post_message(self.Navigated(path))

    # ---- actions
    def action_open(self) -> None:
        p = self.current()
        if p and p.is_dir():
            self.goto(p)

    def action_up(self) -> None:
        if self.root and self.cwd == self.root:
            return
        self.goto(self.cwd.parent, keep=self.cwd)

    def action_home(self) -> None:
        self.goto(self.root or Path.home())

    def action_hidden(self) -> None:
        self.show_hidden = not self.show_hidden
        self.reload(self.current())

    def action_toggle(self) -> None:
        p = self.current()
        if not p:
            return
        self.marked.symmetric_difference_update({p})
        self.refresh_mark(p)
        t = self.table
        if t.cursor_row < t.row_count - 1:
            t.move_cursor(row=t.cursor_row + 1)
        self.post_message(self.Changed())

    def refresh_mark(self, p: Path) -> None:
        try:
            self.table.update_cell(str(p), "mark",
                                   Text("●", style="bold green") if p in self.marked else Text(" "))
        except Exception:  # row not in this directory
            pass

    @on(DataTable.RowSelected)
    def _selected(self, event: DataTable.RowSelected) -> None:
        event.stop()
        self.action_open()
