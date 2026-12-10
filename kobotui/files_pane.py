from __future__ import annotations

import shlex
from pathlib import Path
from urllib.parse import unquote, urlparse

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widget import Widget
from textual.widgets import Checkbox, DataTable, Input, Static

from . import kobo
from .dirbrowser import DirBrowser
from .util import human


def parse_paths(text: str) -> list[Path]:
    """Accepts typed paths, pasted/dropped paths (quoted or file:// URIs), several at once."""
    try:
        parts = shlex.split(text)
    except ValueError:
        parts = [text.strip()]
    out = []
    for p in parts:
        if p.startswith("file://"):
            p = unquote(urlparse(p).path)
        out.append(Path(p).expanduser())
    return out


class FilesPane(Widget):
    BINDINGS = [
        Binding("t", "send", "Send staged"),
        Binding("x", "unstage", "Unstage"),
        Binding("X", "clear", "Clear all", show=False),
        Binding("tab", "swap", "Switch pane", show=False),
        Binding("slash", "path", "Go to path"),
    ]

    def __init__(self, **kw):
        super().__init__(**kw)
        self.staged: set[Path] = set()

    def compose(self) -> ComposeResult:
        yield Input(placeholder="Type a path to jump there, or paste / drop files to stage them…", id="path")
        with Horizontal(id="files-body"):
            yield DirBrowser(Path.home(), self.staged, id="browser", hint=self._hint, hint_title="Kobo")
            with Vertical(id="staging"):
                yield Static("", id="stage-title")
                yield DataTable(cursor_type="row", zebra_stripes=True, id="stage")
                with Horizontal(id="stage-dest"):
                    yield Static("Folder on Kobo", classes="lbl")
                    yield Input(self.app.cfg.kobo_files_dir, id="dest", placeholder="(device root)")
                yield Checkbox("Overwrite files already on the Kobo", id="overwrite")
                yield Static("", id="stage-sum")

    def on_mount(self) -> None:
        t = self.query_one("#stage", DataTable)
        t.add_column("File", width=26, key="name")
        t.add_column("Size", width=9, key="size")
        t.add_column("Becomes", width=9, key="act")
        self.refresh_stage()

    def focus_default(self) -> None:
        self.query_one(DirBrowser).focus_table()

    def _hint(self, p: Path) -> Text:
        try:
            it = kobo.plan(p, "", self.app.cfg)[0]
        except (OSError, IndexError):
            return Text("")
        if it.note:
            return Text("⚠ not readable on Kobo", style="yellow")
        return Text(it.label if it.action != "copy" else "", style="cyan")

    # ---- staging
    @on(DirBrowser.Changed)
    def _changed(self, _e) -> None:
        self.refresh_stage()

    def _plans(self):
        dest = self.query_one("#dest", Input).value
        for p in sorted(self.staged, key=lambda p: str(p).lower()):
            try:
                yield p, kobo.plan(p, dest, self.app.cfg)
            except OSError:
                continue

    def refresh_stage(self) -> None:
        t = self.query_one("#stage", DataTable)
        t.clear()
        n = total = 0
        for p, items in self._plans():
            size = sum(i.size for i in items)
            n += len(items)
            total += size
            warn = any(i.note for i in items)
            label = (items[0].label if len(items) == 1 else f"{len(items)} files") if items else "empty"
            t.add_row(Text(p.name + ("/" if p.is_dir() else ""), no_wrap=True, overflow="ellipsis"),
                      human(size), Text(label, style="yellow" if warn else "cyan"), key=str(p))
        self.query_one("#stage-title", Static).update(f"[b $accent]Staged for the Kobo[/]  [dim]({len(self.staged)})[/]")
        dev = self.app.device
        free = f" · {human(dev.free)} free on Kobo" if dev else " · [yellow]no Kobo connected[/]"
        self.query_one("#stage-sum", Static).update(
            f"{n} file(s) · {human(total)}{free}" if n else "[dim]Space marks a file or folder. t sends.[/]")

    def action_unstage(self) -> None:
        t = self.query_one("#stage", DataTable)
        if self.query_one(DirBrowser).table.has_focus or not t.row_count:
            return
        p = Path(t.coordinate_to_cell_key(t.cursor_coordinate).row_key.value)
        self.staged.discard(p)
        self.query_one(DirBrowser).refresh_mark(p)
        self.refresh_stage()

    def action_clear(self) -> None:
        old = list(self.staged)
        self.staged.clear()
        for p in old:
            self.query_one(DirBrowser).refresh_mark(p)
        self.refresh_stage()

    def action_swap(self) -> None:
        a, b = self.query_one(DirBrowser).table, self.query_one("#stage", DataTable)
        (b if a.has_focus else a).focus()

    def action_path(self) -> None:
        self.query_one("#path", Input).focus()

    @on(Input.Changed, "#dest")
    def _dest(self, _e) -> None:
        self.refresh_stage()

    @on(Input.Submitted, "#path")
    def _path(self, event: Input.Submitted) -> None:
        paths = parse_paths(event.value)
        br = self.query_one(DirBrowser)
        good = [p for p in paths if p.exists()]
        if not good:
            self.app.notify("Nothing found at that path", severity="warning")
            return
        if len(good) == 1 and good[0].is_dir():
            br.goto(good[0])
        else:
            for p in good:
                self.staged.add(p.resolve())
            br.reload()
            self.refresh_stage()
        event.input.value = ""
        br.focus_table()

    def action_send(self) -> None:
        items = [i for _, its in self._plans() for i in its]
        if not items:
            self.app.notify("Stage some files first (Space)", severity="warning")
            return
        self.app.start_send(items, f"{len(self.staged)} item(s)",
                            overwrite=self.query_one("#overwrite", Checkbox).value,
                            after=self.action_clear)
