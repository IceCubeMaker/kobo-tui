from __future__ import annotations

from pathlib import Path

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.widget import Widget
from textual.widgets import RichLog, Static

from . import kobo
from .dirbrowser import DirBrowser
from .modals import Confirm
from .util import bar, human


class DevicePane(Widget):
    BINDINGS = [
        Binding("d", "delete", "Delete marked"),
        Binding("r", "refresh", "Refresh"),
        Binding("c", "cancel", "Cancel transfer"),
    ]

    def __init__(self, **kw):
        super().__init__(**kw)
        self.marked: set[Path] = set()

    def compose(self) -> ComposeResult:
        yield Static("", id="dev-info")
        yield Static("", id="dev-space")
        yield DirBrowser(Path("/"), self.marked, id="dev-browser")
        yield Static("[b $accent]Transfers[/]", id="log-title")
        yield RichLog(id="xfer-log", markup=True, wrap=True, max_lines=500)

    def on_mount(self) -> None:
        self.show_device(self.app.device)

    def focus_default(self) -> None:
        self.query_one("#dev-browser", DirBrowser).focus_table()

    def note(self, msg: str) -> None:
        self.query_one("#xfer-log", RichLog).write(msg)

    def show_device(self, dev: kobo.Device | None) -> None:
        info, space = self.query_one("#dev-info", Static), self.query_one("#dev-space", Static)
        br = self.query_one("#dev-browser", DirBrowser)
        if not dev:
            info.update("[b]No Kobo connected[/]\n[dim]Plug it in, tap [b]Connect[/b] on the device, then press [b]m[/b] to mount it.[/]")
            space.update("")
            br.display = False
            br.root = None
            self.marked.clear()
            return
        used = dev.total - dev.free
        info.update(f"[b $accent]{dev.name}[/]  [dim]firmware {dev.firmware or '?'} · serial {dev.serial or '?'} · {dev.path}[/]")
        space.update(f"{bar(used / dev.total if dev.total else 0, 30)}  {human(used)} used · [b]{human(dev.free)}[/] free of {human(dev.total)}")
        br.display = True
        if br.root != dev.path:
            br.root = dev.path
            br.cwd = dev.path
            br.reload()
            self.marked.clear()

    # ---- actions
    def action_refresh(self) -> None:
        self.app.poll_now()
        self.query_one("#dev-browser", DirBrowser).reload()

    def action_cancel(self) -> None:
        self.app.cancel_transfer()

    def action_delete(self) -> None:
        dev = self.app.device
        br = self.query_one("#dev-browser", DirBrowser)
        if not dev:
            return
        targets = sorted(self.marked) or ([br.current()] if br.current() else [])
        targets = [t for t in targets if t != dev.path]
        if not targets:
            return
        names = ", ".join(t.name for t in targets[:4]) + ("…" if len(targets) > 4 else "")

        def done(ok: bool | None) -> None:
            if not ok:
                return
            errs = []
            for t in targets:
                try:
                    kobo.delete_path(dev, t)
                except Exception as e:  # noqa: BLE001
                    errs.append(f"{t.name}: {e}")
            self.marked.clear()
            br.reload()
            self.app.poll_now()
            self.note(f"[red]deleted[/] {names}" if not errs else f"[red]delete errors:[/] {'; '.join(errs)}")

        self.app.push_screen(Confirm(f"Delete {len(targets)} item(s) from the Kobo?\n[b]{names}[/]\n[dim]This cannot be undone.[/]",
                                     "Delete", danger=True), done)
