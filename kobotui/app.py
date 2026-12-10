from __future__ import annotations

import threading
import time
from functools import partial

from rich.markup import escape
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.widgets import Footer, Static, TabbedContent, TabPane

from . import __version__, kobo, theme
from .books import Books
from .books_pane import BooksPane
from .chapters import ChaptersScreen
from .config import Config, load_config, save_config
from .device_pane import DevicePane
from .downloader import DownloadManager, Job
from .files_pane import FilesPane
from .library_pane import LibraryPane
from .sources import Sources
from .modals import Help, Settings
from .queue import QueuePane
from .search import SearchPane
from .updater import acquire_ui_lock
from .util import human

TABS = [("search", "Manga"), ("books", "Books"), ("queue", "Queue"), ("library", "Library"),
        ("files", "Send files"), ("kobo", "Kobo")]

CSS = """
Screen { background: $background; }
#topbar { height: 1; background: $panel; padding: 0 1; }
#brand { width: auto; text-style: bold; color: $primary; }
#chips { width: 1fr; text-align: right; }
TabbedContent { height: 1fr; }
TabPane { padding: 0; }
SearchPane, BooksPane, QueuePane, LibraryPane, FilesPane, DevicePane { height: 1fr; width: 1fr; }
DirBrowser { height: 1fr; }
Tabs { background: $surface; }
DataTable { height: 1fr; background: $background; }
DataTable > .datatable--cursor { background: $primary 35%; color: $text; text-style: bold; }
DataTable:focus > .datatable--cursor { background: $primary 60%; }
Input { border: tall $panel; background: $surface; }
Input:focus { border: tall $primary; }
#q, #bq, #lib-filter, #path { margin: 0 1; }
#search-status, #books-status, #lib-status, #queue-status, #ch-status { height: 1; padding: 0 2; color: $text-muted; }
#ch-title { height: 1; padding: 0 2; background: $panel; }
#search-body, #books-body, #lib-body, #files-body { height: 1fr; }
#results, #book-results { width: 3fr; }
#details, #book-details { width: 2fr; padding: 1 2; border-left: tall $panel; background: $surface; }
#cover, #book-cover { width: 100%; height: 22; margin-bottom: 1; }
#lib-series { width: 2fr; }
#lib-items { width: 3fr; border-left: tall $panel; }
#browser { width: 3fr; }
.browser-path { height: 1; padding: 0 1; background: $surface; }
#staging { width: 2fr; border-left: tall $panel; padding: 0 1; }
#stage-title { height: 1; margin-top: 0; }
#stage { height: 1fr; }
#stage-dest { height: 3; }
#stage-dest .lbl { width: 16; padding: 1 1 0 0; }
#stage-dest Input { width: 1fr; margin: 0; }
#stage-sum { height: 1; color: $text-muted; }
#queue-empty { padding: 2 4; }
#dev-info { padding: 1 2 0 2; height: 3; }
#dev-space { padding: 0 2; height: 1; color: $success; }
#dev-browser { height: 1fr; margin-top: 1; }
#log-title { padding: 0 2; height: 1; margin-top: 1; background: $panel; }
#xfer-log { height: 8; padding: 0 2; background: $surface; }

ModalScreen { align: center middle; background: $background 60%; }
.dialog { width: 62; height: auto; max-height: 90%; background: $surface; border: thick $primary; padding: 1 2; }
.dialog.wide { width: 86; height: 90%; }
.dialog-text { padding: 1 0; }
.dialog-title { padding-bottom: 1; }
.dialog-hint { text-align: center; }
.dialog-buttons { height: 3; align-horizontal: right; margin-top: 1; }
.dialog-buttons Button { margin-left: 2; }
.setting { height: 3; }
.setting-label { width: 24; padding: 1 1 0 0; }
.setting Input { width: 1fr; margin: 0; }
.setting-hint { padding-left: 24; color: $text-muted; margin-bottom: 1; }
.setting-section { text-style: bold; color: $primary; margin-top: 1; border-bottom: solid $panel; }
Footer { background: $panel; }
"""


class KoboApp(App):
    TITLE = "Kobo Manager"
    CSS = CSS
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("1,f1", "tab('search')", "Manga", show=False),
        Binding("2,f2", "tab('books')", "Books", show=False),
        Binding("3,f3", "tab('queue')", "Queue", show=False),
        Binding("4,f4", "tab('library')", "Library", show=False),
        Binding("5,f5", "tab('files')", "Send files", show=False),
        Binding("6,f6", "tab('kobo')", "Kobo", show=False),
        Binding("m", "mount", "Mount"),
        Binding("e", "eject", "Eject"),
        Binding("question_mark", "help", "Help"),
        Binding("comma,f10", "settings", "Settings"),
        Binding("ctrl+q", "quit", "Quit"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.cfg: Config = load_config()
        self.api = Sources()
        self.books = Books()
        self.dl = DownloadManager(self.api, self.cfg, self._job_update, self._job_done)
        self.device: kobo.Device | None = None
        self._polled_once = False
        self.xfer: dict | None = None
        self.send_lock = threading.Lock()
        self.cancel_ev = threading.Event()
        acquire_ui_lock()  # stops the connect popup from opening over this window

    # ---- layout
    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static(f"▍Kobo Manager [dim]{__version__}[/]", id="brand")
            yield Static("", id="chips")
        with TabbedContent(initial="search"):
            for tid, label in TABS:
                with TabPane(f"{TABS.index((tid, label)) + 1} {label}", id=tid):
                    yield {"search": SearchPane, "books": BooksPane, "queue": QueuePane, "library": LibraryPane,
                           "files": FilesPane, "kobo": DevicePane}[tid](id=f"{tid}-pane")
        yield Footer()

    def on_mount(self) -> None:
        theme.apply(self)
        self.set_interval(2.0, self.poll_now)
        self.set_interval(1.0, self.render_chips)
        self.poll_now()
        self.query_one(SearchPane).focus_default()

    async def on_unmount(self) -> None:
        self.dl.cancel_all()
        await self.api.aclose()
        await self.books.aclose()

    # ---- tabs
    def action_tab(self, tab: str) -> None:
        # Textual re-activates the tab that holds the focused widget, so let go of focus first.
        self.set_focus(None)
        self.query_one(TabbedContent).active = tab

    @on(TabbedContent.TabActivated)
    def _tab(self, event: TabbedContent.TabActivated) -> None:
        found = self.query(f"#{event.pane.id}-pane")
        if not found:
            return
        pane = found.first()
        if hasattr(pane, "focus_default"):
            self.call_after_refresh(pane.focus_default)
        if isinstance(pane, LibraryPane):
            pane.reload()

    # ---- downloads
    def _job_update(self, job: Job) -> None:
        self.query_one(QueuePane).update_job(job)

    def _job_done(self, job: Job) -> None:
        self.query_one(LibraryPane).reload()
        for s in self.screen_stack:
            if isinstance(s, ChaptersScreen):
                s.job_changed(job)
        if self.cfg.auto_send and self.device:
            items = kobo.plan(job.dest, f"{self.cfg.kobo_manga_dir}/{job.dest.parent.name}", self.cfg)
            self.start_send(items, job.chapter.label, quiet=True)
        elif self.dl.active_count == 0:
            self.notify("All downloads finished", title="Queue")

    def toggle_auto_send(self) -> None:
        self.cfg.auto_send = not self.cfg.auto_send
        save_config(self.cfg)

    # ---- device
    def poll_now(self) -> None:
        self._poll()

    @work(thread=True, exclusive=True, group="poll")
    def _poll(self) -> None:
        dev = kobo.find_device(self.cfg)
        self.call_from_thread(self._device_changed, dev)

    def _device_changed(self, dev: kobo.Device | None) -> None:
        old = self.device
        self.device = dev
        first, self._polled_once = not self._polled_once, True
        if (old is None) != (dev is None) and not first:
            if dev:
                self.notify(f"{dev.name} connected — {human(dev.free)} free", title="Kobo")
            else:
                self.notify("Kobo disconnected", title="Kobo", severity="warning")
        if (old is None) != (dev is None) or (old and dev and (old.free, old.path) != (dev.free, dev.path)):
            self.query_one(DevicePane).show_device(dev)
        self.render_chips()

    def render_chips(self) -> None:
        parts = []
        n = self.dl.active_count
        if n:
            run = sum(j.state.value == "downloading" for j in self.dl.jobs)
            parts.append(f"[yellow]↓ {n} chapter{'s' * (n != 1)}[/]" + (f" [dim]({run} active)[/]" if run else ""))
        if self.xfer:
            x = self.xfer
            pct = f" {x['done'] * 100 // x['total']}%" if x.get("total") else ""
            parts.append(f"[cyan]↑ {x['idx']}/{x['count']} {escape(x['name'][:28])}{pct}[/]")
        d = self.device
        if d:
            parts.append(f"[green]●[/] {d.name} [dim]· {human(d.free)} free[/]")
        else:
            parts.append("[dim]○ no Kobo (m to mount)[/]")
        self.query_one("#chips", Static).update("   ".join(parts))

    def action_mount(self) -> None:
        if self.device:
            self.notify("Kobo already mounted")
            return
        self.notify("Mounting…")
        self._mount()

    @work(thread=True, exclusive=True, group="mount")
    def _mount(self) -> None:
        ok, msg = kobo.mount_kobo()
        self.call_from_thread(self.notify, msg, title="Kobo", severity="information" if ok else "error")
        self.call_from_thread(self.poll_now)

    def action_eject(self) -> None:
        if not self.device:
            self.notify("No Kobo connected", severity="warning")
            return
        if self.xfer:
            self.notify("A transfer is running", severity="warning")
            return
        self._eject(self.device)

    @work(thread=True, exclusive=True, group="eject")
    def _eject(self, dev: kobo.Device) -> None:
        ok, msg = kobo.eject(dev)
        self.call_from_thread(self.notify, msg, title="Kobo", severity="information" if ok else "error")
        self.call_from_thread(self.poll_now)

    # ---- transfers
    def start_send(self, items, label: str, overwrite: bool = False, quiet: bool = False,
                   after=None) -> None:
        if not self.device:
            self.notify("No Kobo connected — plug it in and press m", severity="error")
            return
        if not items:
            self.notify("Nothing to send", severity="warning")
            return
        if not quiet:
            self.notify(f"Sending {label} to the Kobo…")
        self._send(self.device, items, label, overwrite, after)

    @work(thread=True, group="send")
    def _send(self, dev, items, label, overwrite, after) -> None:
        with self.send_lock:
            self.cancel_ev.clear()
            last = 0.0
            log = self.query_one(DevicePane)

            def progress(idx, count, name, done, total):
                nonlocal last
                now = time.monotonic()
                if done < total and now - last < 0.1:
                    return
                last = now
                self.xfer = {"idx": idx, "count": count, "name": name, "done": done, "total": total}
                if done == 0:
                    self.call_from_thread(log.note, f"[cyan]→[/] {escape(name)}")

            self.xfer = {"idx": 0, "count": len(items), "name": "preparing", "done": 0, "total": 0}
            res = kobo.send(dev, items, progress, self.cancel_ev, overwrite)
            self.xfer = None
            self.call_from_thread(self._send_done, label, res, after)

    def _send_done(self, label: str, res: kobo.SendResult, after) -> None:
        log = self.query_one(DevicePane)
        summary = f"{res.sent} sent ({human(res.bytes)}), {res.skipped} already on Kobo"
        if res.cancelled:
            summary += ", [yellow]cancelled[/]"
        log.note(f"[b]{escape(label)}:[/] {summary}")
        for name, err in res.failed:
            log.note(f"[red]✗ {escape(name)}: {escape(err)}[/]")
        sev = "error" if res.failed else "information"
        self.notify(summary.replace("[yellow]", "").replace("[/]", "")
                    + (f"; {len(res.failed)} failed — see Kobo tab" if res.failed else ""),
                    title=f"Kobo: {label}"[:40], severity=sev)
        self.poll_now()
        self.query_one(LibraryPane).transfer_done()
        if after and not res.failed:
            after()
        if self.cfg.eject_after and not res.failed and self.device and not self.send_lock.locked():
            self.action_eject()
        self.render_chips()

    def cancel_transfer(self) -> None:
        if self.xfer:
            self.cancel_ev.set()

    # ---- misc screens
    def action_help(self) -> None:
        self.push_screen(Help())

    def action_settings(self) -> None:
        def done(ok: bool | None) -> None:
            if ok:
                save_config(self.cfg)
                self.dl.set_concurrency(self.cfg.chapter_concurrency)
                self.notify("Settings saved")
                self.poll_now()
                self.query_one(LibraryPane).reload()
        self.push_screen(Settings(self.cfg), done)


def run() -> None:
    KoboApp().run()
