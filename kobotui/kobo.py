"""Finding, mounting, writing to and ejecting a Kobo e-reader (USB mass storage)."""
from __future__ import annotations

import functools
import json
import os
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .cbz import pack_dir
from .config import Config
from .library import IMG_EXT
from .util import safe_filename, safe_name

# Formats the Kobo firmware opens by itself.
NATIVE = {".epub", ".kepub", ".pdf", ".mobi", ".cbz", ".cbr", ".txt", ".html", ".htm", ".rtf",
          ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tif", ".tiff"}
# Formats pandoc can turn into an EPUB the Kobo can read.
PANDOC_IN = {".docx", ".odt", ".md", ".markdown", ".rst", ".org", ".fb2", ".tex", ".latex",
             ".textile", ".mediawiki", ".opml", ".ipynb", ".typ"}
FAT_MAX = 4 * 1024**3 - 1


@dataclass
class Device:
    path: Path
    serial: str = ""
    firmware: str = ""
    free: int = 0
    total: int = 0
    node: str = ""          # /dev/sdX1 the mount belongs to

    @property
    def name(self) -> str:
        return "Kobo " + (self.serial[:4] if self.serial else "eReader")

    def usage(self) -> tuple[int, int]:
        try:
            u = shutil.disk_usage(self.path)
            return u.free, u.total
        except OSError:
            return 0, 0


# ---------------------------------------------------------------- detection
def _mounts() -> list[tuple[str, str, str]]:
    out = []
    try:
        for line in Path("/proc/mounts").read_text().splitlines():
            dev, mp, fs, *_ = line.split()
            out.append((dev, mp.replace("\\040", " ").replace("\\011", "\t"), fs))
    except OSError:
        pass
    return out


def _read_device(mp: Path, node: str = "") -> Device:
    d = Device(mp, node=node)
    try:
        parts = (mp / ".kobo" / "version").read_text().strip().split(",")
        d.serial, d.firmware = parts[0], (parts[2] if len(parts) > 2 else "")
    except OSError:
        pass
    d.free, d.total = d.usage()
    return d


def find_device(cfg: Config | None = None) -> Device | None:
    forced = (cfg.kobo_path if cfg else "").strip()
    if forced:
        p = Path(os.path.expanduser(forced))
        return _read_device(p) if (p / ".kobo").is_dir() else None
    for dev, mp, fs in _mounts():
        if fs not in {"vfat", "exfat", "msdos", "fuseblk", "ext4"} and not mp.startswith(
                ("/media", "/run/media", "/mnt")):
            continue
        try:
            if (Path(mp) / ".kobo").is_dir():
                return _read_device(Path(mp), dev)
        except OSError:
            continue
    return None


def mount_kobo() -> tuple[bool, str]:
    """Mounts an attached-but-unmounted Kobo through udisks. Returns (ok, message)."""
    if not shutil.which("lsblk") or not shutil.which("udisksctl"):
        return False, "lsblk/udisksctl not available"
    try:
        out = subprocess.run(["lsblk", "-J", "-o", "PATH,LABEL,MOUNTPOINT,VENDOR,MODEL,TRAN"],
                             capture_output=True, text=True, timeout=10).stdout
        devs = json.loads(out)["blockdevices"]
    except Exception as e:  # noqa: BLE001
        return False, f"lsblk failed: {e}"

    def walk(nodes):
        for n in nodes:
            yield n
            yield from walk(n.get("children", []))

    for n in walk(devs):
        blob = " ".join(str(n.get(k) or "") for k in ("LABEL", "VENDOR", "MODEL")).lower()
        if "kobo" in blob and n.get("PATH") and n.get("LABEL"):
            if n.get("MOUNTPOINT"):
                return True, f"already mounted at {n['MOUNTPOINT']}"
            r = subprocess.run(["udisksctl", "mount", "-b", n["PATH"]],
                               capture_output=True, text=True, timeout=30)
            return r.returncode == 0, (r.stdout or r.stderr).strip()
    return False, "no Kobo found — is it plugged in and switched to USB mode (tap 'Connect')?"


def eject(dev: Device) -> tuple[bool, str]:
    os.sync()
    if dev.node and shutil.which("udisksctl"):
        r = subprocess.run(["udisksctl", "unmount", "-b", dev.node], capture_output=True, text=True)
        if r.returncode == 0:
            return True, "Kobo unmounted — safe to unplug"
        err = (r.stderr or r.stdout).strip()
    else:
        err = "no udisks"
    r = subprocess.CompletedProcess([], 1, "", "")
    # Mounted by the udev auto-mount (systemd-mount): polkit lets the user stop it.
    for cmd in (["systemd-mount", "--umount", str(dev.path)], ["umount", str(dev.path)]):
        if not shutil.which(cmd[0]):
            continue
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0:
            break
    if r.returncode == 0:
        return True, "Kobo unmounted — safe to unplug"
    return False, f"could not unmount: {err or r.stderr.strip()}"


# ---------------------------------------------------------------- planning
@dataclass
class SendItem:
    src: Path
    dest: str               # posix path relative to the device root
    action: str             # copy | pack | kepub | pandoc
    size: int
    note: str = ""

    @property
    def label(self) -> str:
        return {"copy": "copy", "pack": "→ CBZ", "kepub": "→ KEPUB", "pandoc": "→ EPUB"}[self.action]


@functools.lru_cache(maxsize=None)
def tool_available(name: str) -> bool:
    return shutil.which(name) is not None


def _is_image_dir(p: Path) -> bool:
    try:
        files = [f for f in p.iterdir() if f.is_file()]
    except OSError:
        return False
    imgs = [f for f in files if f.suffix.lower() in IMG_EXT]
    return bool(imgs) and len(imgs) >= len(files) * 0.8


def _dir_bytes(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def plan(src: Path, dest_dir: str, cfg: Config, sizes: bool = True) -> list[SendItem]:
    """Turns a file or folder into the list of things to write to the device."""
    dest_dir = "/".join(safe_name(p) for p in dest_dir.replace("\\", "/").split("/") if p.strip())
    base = (dest_dir + "/") if dest_dir else ""
    if src.is_dir():
        if _is_image_dir(src):
            return [SendItem(src, base + safe_filename(src.name, ".cbz"), "pack", _dir_bytes(src) if sizes else 0)]
        out: list[SendItem] = []
        sub = base + safe_name(src.name)
        for child in sorted(src.iterdir(), key=lambda p: p.name.lower()):
            if child.name.startswith("."):
                continue
            out += plan(child, sub, cfg, sizes)
        return out
    ext = src.suffix.lower()
    size = src.stat().st_size if sizes else 0
    if ext == ".epub" and cfg.kepubify and tool_available("kepubify"):
        return [SendItem(src, base + safe_filename(src.stem, ".kepub.epub"), "kepub", size)]
    if ext in PANDOC_IN and cfg.convert_docs and tool_available("pandoc"):
        return [SendItem(src, base + safe_filename(src.stem, ".epub"), "pandoc", size)]
    note = "" if ext in NATIVE else "the Kobo can't open this type, copied as-is"
    return [SendItem(src, base + safe_filename(src.stem, src.suffix), "copy", size, note)]


# ---------------------------------------------------------------- sending
@dataclass
class SendResult:
    sent: int = 0
    skipped: int = 0
    failed: list[tuple[str, str]] = None  # type: ignore[assignment]
    bytes: int = 0
    cancelled: bool = False

    def __post_init__(self):
        self.failed = self.failed or []


Progress = Callable[[int, int, str, int, int], None]  # index, count, name, done, total


def _prepare(item: SendItem, tmp: Path) -> Path:
    name = Path(item.dest).name
    out = tmp / name
    if item.action == "pack":
        pack_dir(item.src, out)
    elif item.action == "kepub":
        r = subprocess.run(["kepubify", "-o", str(tmp), str(item.src)], capture_output=True, text=True)
        gen = next(tmp.glob("*.kepub.epub"), None)
        if r.returncode != 0 or gen is None:
            raise RuntimeError("kepubify failed: " + (r.stderr or r.stdout).strip()[-200:])
        if gen != out:
            gen.replace(out)
    elif item.action == "pandoc":
        r = subprocess.run(["pandoc", str(item.src), "-o", str(out), "--metadata",
                            f"title={item.src.stem}"], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("pandoc failed: " + r.stderr.strip()[-200:])
    else:
        return item.src
    return out


def _copy(src: Path, dst: Path, cancel: threading.Event, on_bytes: Callable[[int], None]) -> None:
    part = dst.with_name(dst.name + ".part")
    try:
        with open(src, "rb") as fi, open(part, "wb") as fo:
            while chunk := fi.read(1 << 20):
                if cancel.is_set():
                    raise InterruptedError
                fo.write(chunk)
                on_bytes(len(chunk))
            fo.flush()
            os.fsync(fo.fileno())
        st = src.stat()
        os.replace(part, dst)
        try:
            os.utime(dst, (st.st_atime, st.st_mtime))
        except OSError:
            pass
    finally:
        part.unlink(missing_ok=True)


def send(dev: Device, items: list[SendItem], progress: Progress | None = None,
         cancel: threading.Event | None = None, overwrite: bool = False) -> SendResult:
    cancel = cancel or threading.Event()
    res = SendResult()
    pending = []
    for it in items:
        dst = dev.path / it.dest
        if not overwrite and dst.exists() and (it.action != "copy" or dst.stat().st_size == it.size):
            res.skipped += 1
        else:
            pending.append(it)
    free, _ = dev.usage()
    need = sum(i.size for i in pending)
    if need > free:
        res.failed.append(("(all)", f"not enough space on the Kobo: need {need // 10**6} MB, "
                                    f"{free // 10**6} MB free"))
        return res
    with tempfile.TemporaryDirectory(prefix="kobo-tui-") as td:
        for idx, it in enumerate(pending, 1):
            if cancel.is_set():
                res.cancelled = True
                break
            name = Path(it.dest).name
            dst = dev.path / it.dest
            try:
                if progress:
                    progress(idx, len(pending), name, 0, it.size)
                work = Path(td) / str(idx)
                work.mkdir()
                if it.action == "kepub":
                    try:
                        src = _prepare(it, work)
                    except RuntimeError:  # a plain EPUB is still readable
                        src, dst = it.src, dev.path / it.dest.replace(".kepub.epub", ".epub")
                else:
                    src = _prepare(it, work)
                size = src.stat().st_size
                if size > FAT_MAX:
                    raise OSError("file is over 4 GB, which the Kobo's FAT32 can't hold")
                dst.parent.mkdir(parents=True, exist_ok=True)
                done = 0

                def on_bytes(n: int) -> None:
                    nonlocal done
                    done += n
                    if progress:
                        progress(idx, len(pending), name, done, size)

                _copy(src, dst, cancel, on_bytes)
                res.sent += 1
                res.bytes += size
            except InterruptedError:
                res.cancelled = True
                break
            except Exception as e:  # noqa: BLE001
                res.failed.append((name, str(e)))
    os.sync()
    return res


def delete_path(dev: Device, p: Path) -> None:
    p = p.resolve()
    if dev.path.resolve() not in p.parents:
        raise ValueError("refusing to delete outside the Kobo")
    if p.is_dir():
        shutil.rmtree(p)
    else:
        p.unlink()
