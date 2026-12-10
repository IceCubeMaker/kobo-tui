from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widget import Widget
from textual.widgets import DataTable, Static

from .downloader import Job, State
from .util import bar

STYLE = {State.QUEUED: "dim", State.RUNNING: "yellow", State.DONE: "green",
         State.FAILED: "bold red", State.CANCELLED: "dim"}


class QueuePane(Widget):
    BINDINGS = [
        Binding("c", "cancel", "Cancel"),
        Binding("r", "retry", "Retry"),
        Binding("x", "clear", "Clear finished"),
        Binding("s", "auto_send", "Auto-send"),
    ]

    def compose(self) -> ComposeResult:
        yield Static("", id="queue-status")
        yield DataTable(cursor_type="row", zebra_stripes=True, id="queue")
        yield Static("[dim]Nothing queued. Find a manga in Search (1) and press Enter.[/]", id="queue-empty")

    def on_mount(self) -> None:
        t = self.query_one("#queue", DataTable)
        t.add_column("Series", width=28, key="series")
        t.add_column("Chapter", width=44, key="chapter")
        t.add_column("State", width=12, key="state")
        t.add_column("Progress", width=24, key="progress")
        self.refresh_status()

    def focus_default(self) -> None:
        self.query_one("#queue", DataTable).focus()

    def _cells(self, j: Job):
        frac = j.done / j.total if j.total else 0
        if j.state is State.DONE:
            prog = Text("████████████████ done", style="green")
        elif j.state is State.FAILED:
            prog = Text(j.error[:60], style="red", no_wrap=True, overflow="ellipsis")
        elif j.state in (State.RUNNING,):
            prog = Text(f"{bar(frac, 14)} {j.done}/{j.total}", style="yellow")
        else:
            prog = Text("")
        return (Text(j.manga.title, no_wrap=True, overflow="ellipsis"),
                Text(j.chapter.label, no_wrap=True, overflow="ellipsis"),
                Text(j.state.value, style=STYLE[j.state]), prog)

    def update_job(self, j: Job) -> None:
        t = self.query_one("#queue", DataTable)
        key = str(j.id)
        cells = self._cells(j)
        try:
            for col, val in zip(("series", "chapter", "state", "progress"), cells):
                t.update_cell(key, col, val)
        except Exception:
            t.add_row(*cells, key=key)
            self.query_one("#queue-empty").display = False
        self.refresh_status()

    def refresh_status(self) -> None:
        jobs = self.app.dl.jobs
        n = lambda s: sum(j.state is s for j in jobs)  # noqa: E731
        self.query_one("#queue-empty").display = not jobs
        auto = "[green]on[/]" if self.app.cfg.auto_send else "[dim]off[/]"
        self.query_one("#queue-status", Static).update(
            f"[b]{n(State.RUNNING)}[/] downloading · [b]{n(State.QUEUED)}[/] waiting · "
            f"[green]{n(State.DONE)}[/] done · [red]{n(State.FAILED)}[/] failed"
            f"   [dim]│[/]  auto-send to Kobo: {auto} [dim](s)[/]")

    def _job(self) -> Job | None:
        t = self.query_one("#queue", DataTable)
        if not t.row_count:
            return None
        key = t.coordinate_to_cell_key(t.cursor_coordinate).row_key.value
        return next((j for j in self.app.dl.jobs if str(j.id) == key), None)

    def action_cancel(self) -> None:
        if j := self._job():
            self.app.dl.cancel(j)

    def action_retry(self) -> None:
        if j := self._job():
            self.app.dl.retry(j)

    def action_clear(self) -> None:
        t = self.query_one("#queue", DataTable)
        for j in self.app.dl.clear_finished():
            try:
                t.remove_row(str(j.id))
            except Exception:
                pass
        self.refresh_status()

    def action_auto_send(self) -> None:
        self.app.toggle_auto_send()
        self.refresh_status()
