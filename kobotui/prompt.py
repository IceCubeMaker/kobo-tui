"""The small popup shown when the Kobo is connected: download new chapters / open the app / nothing."""
from __future__ import annotations

import asyncio

from rich.markup import escape
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Static

from . import kobo, subs, theme
from .config import load_config
from .sources import Sources
from .updater import acquire_ui_lock, download_updates, send_jobs
from .util import human

CSS = """
Screen { align: center middle; background: $background; }
#box { width: 100%; height: auto; max-height: 100%; padding: 1 2; }
#title { text-style: bold; color: $primary; }
#device { color: $text-muted; margin-bottom: 1; }
#body { height: auto; min-height: 5; margin-bottom: 1; }
#buttons { height: 3; }
#buttons Button { margin-right: 2; }
"""


class PromptApp(App[str]):
    CSS = CSS
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("d", "download", "Download new"),
        Binding("o", "open", "Open Kobo Manager"),
        Binding("n,escape,q", "nothing", "Do nothing"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.cfg = load_config()
        self.api = Sources()
        self.updates: list[subs.Update] = []
        self.busy = False
        self.finished = False

    def compose(self) -> ComposeResult:
        with Vertical(id="box"):
            yield Static("Kobo connected", id="title")
            yield Static("", id="device")
            yield Static("[dim]Checking followed manga…[/]", id="body")
            with Horizontal(id="buttons"):
                yield Button("\\[d] Download new chapters", id="d", variant="primary", disabled=True)
                yield Button("\\[o] Open Kobo Manager", id="o")
                yield Button("\\[n] Do nothing", id="n")

    def on_mount(self) -> None:
        theme.apply(self)
        dev = kobo.find_device(self.cfg)
        if dev:
            self.query_one("#device", Static).update(
                f"{dev.name} · {human(dev.free)} free · {dev.path}")
        self.query_one("#n", Button).focus()
        self.check()

    async def on_unmount(self) -> None:
        await self.api.aclose()

    # ---- check for new chapters
    @work(exclusive=True, group="check")
    async def check(self) -> None:
        body = self.query_one("#body", Static)
        if not subs.load():
            body.update("You aren't following any manga yet.\n[dim]Press [b]f[/b] on a manga in Search to follow it.[/]")
            return
        self.updates, failed = await subs.check(self.api, self.cfg)
        n = sum(len(u.chapters) for u in self.updates)
        lines = []
        if n:
            lines.append(f"[b $accent]{n} new chapter{'s' * (n != 1)}[/] from {len(self.updates)} followed manga:")
            for u in self.updates[:8]:
                nums = ", ".join((c.number or "oneshot") for c in u.chapters[:6])
                more = f" +{len(u.chapters) - 6}" if len(u.chapters) > 6 else ""
                lines.append(f"  • {escape(u.manga.title)} [dim]— Ch. {nums}{more}[/]")
            if len(self.updates) > 8:
                lines.append(f"  [dim]… and {len(self.updates) - 8} more[/]")
            self.query_one("#d", Button).disabled = False
            self.query_one("#d", Button).focus()
        else:
            lines.append(f"[green]Everything is up to date[/] [dim]({len(subs.load())} followed)[/]")
        if failed:
            lines.append(f"[yellow]Couldn't check: {escape(', '.join(failed[:3]))}[/]")
        body.update("\n".join(lines))

    # ---- actions
    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        {"d": self.action_download, "o": self.action_open, "n": self.action_nothing}[event.button.id]()

    def action_nothing(self) -> None:
        if not self.busy:
            self.exit("nothing")

    def action_open(self) -> None:
        if not self.busy:
            self.exit("open")

    def action_download(self) -> None:
        if self.busy or not self.updates or self.finished:
            return
        self.busy = True
        for b in self.query(Button):
            b.disabled = True
        self.run_download()

    @work(exclusive=True, group="download")
    async def run_download(self) -> None:
        body = self.query_one("#body", Static)

        def progress(done: int, total: int, job) -> None:
            cur = f"\n[dim]{escape(job.manga.title)} — {escape(job.chapter.label)} ({job.done}/{job.total} pages)[/]" \
                if job and job.state.value == "downloading" else ""
            body.update(f"[b $accent]Downloading[/] {done}/{total} chapters{cur}")

        jobs = await download_updates(self.api, self.cfg, self.updates, progress)
        ok = [j for j in jobs if j.state.value == "done"]
        bad = len(jobs) - len(ok)
        msg = f"[green]Downloaded {len(ok)} chapter{'s' * (len(ok) != 1)}[/]" + (f" [red]· {bad} failed[/]" if bad else "")
        dev = kobo.find_device(self.cfg)
        if ok and dev:
            body.update(msg + "\n[dim]Sending to the Kobo…[/]")

            def sp(idx, count, name, done, total):
                self.call_from_thread(body.update, f"{msg}\n[cyan]Sending {idx}/{count}[/] [dim]{escape(name[:50])}[/]")

            res = await asyncio.to_thread(send_jobs, self.cfg, dev, ok, sp)
            msg += f"\n[green]Sent {res.sent} to the Kobo[/]" + (f" [red]· {len(res.failed)} failed[/]" if res.failed else "")
        elif ok:
            msg += "\n[yellow]Kobo not found — they're in your library, send them later.[/]"
        body.update(msg + "\n\n[dim]Closing in 4 s — press any key to close now[/]")
        self.finished = True
        self.set_timer(4, lambda: self.exit("done"))

    def on_key(self, event) -> None:
        if self.finished:
            self.exit("done")


def run() -> str | None:
    if not acquire_ui_lock():
        return "busy"  # kobo-tui is already open
    return PromptApp().run()
