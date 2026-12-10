from __future__ import annotations

import argparse
import sys
import threading
from pathlib import Path

from . import kobo
from .config import CONFIG_PATH, load_config
from .util import human


def _need_device(cfg):
    dev = kobo.find_device(cfg)
    if not dev:
        print("No Kobo found. Plug it in, tap 'Connect' on the device, then try again "
              "(or run `kobo-tui` and press m to mount it).", file=sys.stderr)
        sys.exit(1)
    return dev


def _printer():
    last = {"i": 0}

    def cb(idx, count, name, done, total):
        pct = f"{done * 100 // total:3d}%" if total else "  - "
        end = "\n" if done >= total else "\r"
        if last["i"] != idx:
            last["i"] = idx
        print(f"  [{idx}/{count}] {name[:60]:<60} {pct}", end=end, flush=True)
    return cb


def _run_send(dev, cfg, items, overwrite=False) -> int:
    print(f"Sending {len(items)} item(s) to {dev.name} ({dev.path}, {human(dev.free)} free)")
    res = kobo.send(dev, items, _printer(), threading.Event(), overwrite)
    print(f"\nSent {res.sent} ({human(res.bytes)}), skipped {res.skipped} already there.")
    for name, err in res.failed:
        print(f"  FAILED {name}: {err}", file=sys.stderr)
    if cfg.eject_after and not res.failed:
        print(kobo.eject(dev)[1])
    return 1 if res.failed else 0


def _follow_cmds(args, cfg) -> None:
    import asyncio

    from . import subs
    from .sources import Sources
    from .updater import download_updates, send_jobs

    if args.cmd == "following":
        for mid, sub in subs.load().items():
            print(f"{sub['title']}  [{','.join(sub.get('watch', []))}]  followed {sub.get('added', '?')}")
        return

    async def go() -> int:
        api = Sources()
        try:
            updates, failed = await subs.check(api, cfg)
            for u in updates:
                print(f"{u.manga.title}: " + ", ".join(c.number or "oneshot" for c in u.chapters))
            for t in failed:
                print(f"could not check {t}", file=sys.stderr)
            if not updates:
                print("Everything is up to date.")
            if args.cmd == "check" or not updates:
                return 0
            jobs = await download_updates(api, cfg, updates, lambda d, t, j: print(f"\r  {d}/{t} chapters", end="", flush=True))
            print()
            ok = [j for j in jobs if j.state.value == "done"]
            print(f"Downloaded {len(ok)}/{len(jobs)}")
            dev = None if args.no_send else kobo.find_device(cfg)
            if ok and dev:
                res = send_jobs(cfg, dev, ok, _printer())
                print(f"\nSent {res.sent} to {dev.name}")
            return 0 if len(ok) == len(jobs) else 1
        finally:
            await api.aclose()

    sys.exit(asyncio.run(go()))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="kobo-tui", description="Kobo manager: get manga and books, and send any file to a Kobo.")
    sub = ap.add_subparsers(dest="cmd")
    sp = sub.add_parser("send", help="send files/folders to the Kobo without opening the TUI")
    sp.add_argument("paths", nargs="+", type=Path)
    sp.add_argument("-d", "--dest", help="folder on the Kobo (default: config kobo_files_dir)")
    sp.add_argument("-f", "--force", action="store_true", help="overwrite files already on the Kobo")
    sy = sub.add_parser("sync", help="send the whole manga library (new files only)")
    sy.add_argument("-f", "--force", action="store_true")
    sub.add_parser("status", help="show the connected Kobo")
    sub.add_parser("eject", help="unmount the Kobo")
    sub.add_parser("config", help="print the config file path")
    sub.add_parser("watch", help="background watcher: popup when the Kobo is connected")
    sub.add_parser("prompt", help="the connect popup (download new / open / nothing)")
    sub.add_parser("following", help="list followed manga")
    ck = sub.add_parser("check", help="list new chapters of followed manga")
    up = sub.add_parser("update", help="download new chapters of followed manga and send them to the Kobo")
    up.add_argument("--no-send", action="store_true")
    args = ap.parse_args(argv)
    cfg = load_config()

    if args.cmd is None:
        from .app import run
        run()
        return
    if args.cmd == "config":
        print(CONFIG_PATH)
        return
    if args.cmd == "watch":
        from .watch import watch
        watch()
        return
    if args.cmd == "prompt":
        from .prompt import run as run_prompt
        choice = run_prompt()
        if choice in ("open", "busy"):
            import shutil
            import subprocess
            exe = shutil.which("kobo-tui")
            app = [exe] if exe else [sys.executable, "-m", "kobotui"]
            # Own window (same class as the app-menu entry), so the popup can close.
            if shutil.which("kitty"):
                app = ["kitty", "--class", "kobo-tui", "--title", "Kobo Manager", *app]
            subprocess.Popen(app, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        return
    if args.cmd in ("following", "check", "update"):
        _follow_cmds(args, cfg)
        return
    dev = _need_device(cfg)
    if args.cmd == "status":
        print(f"{dev.name}  fw {dev.firmware or '?'}  {dev.path}  {human(dev.free)} free of {human(dev.total)}")
        return
    if args.cmd == "eject":
        ok, msg = kobo.eject(dev)
        print(msg)
        sys.exit(0 if ok else 1)
    items = []
    if args.cmd == "send":
        for p in args.paths:
            if not p.exists():
                print(f"no such file: {p}", file=sys.stderr)
                sys.exit(2)
            items += kobo.plan(p.resolve(), args.dest if args.dest is not None else cfg.kobo_files_dir, cfg)
        force = args.force
    else:
        from . import library
        for s in library.scan(cfg.library_path):
            for it in s.items:
                items += kobo.plan(it.path, f"{cfg.kobo_manga_dir}/{s.name}", cfg)
        force = args.force
    sys.exit(_run_send(dev, cfg, items, force))
