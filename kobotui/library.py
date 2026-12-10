"""The local manga library: ~/Documents/Mangas/<Series>/<chapter>.cbz plus a small sidecar per series."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .mangadex import Chapter, Manga
from .util import pad_num, safe_filename, safe_name

SIDECAR = ".kobo-tui.json"
BOOK_EXT = {".cbz", ".cbr", ".epub", ".pdf", ".kepub"}
IMG_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".bmp"}


@dataclass
class Item:
    path: Path
    size: int
    kind: str                       # cbz / cbr / epub / pdf / images
    mtime: float = 0.0

    @property
    def name(self) -> str:
        return self.path.name if self.kind != "images" else self.path.name + "  (images)"


@dataclass
class Series:
    name: str
    path: Path
    items: list[Item] = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    @property
    def size(self) -> int:
        return sum(i.size for i in self.items)


def _nat(s: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def _dir_size_if_images(p: Path) -> int | None:
    total = imgs = 0
    try:
        with os.scandir(p) as it:
            for e in it:
                if e.is_file():
                    total += e.stat().st_size
                    imgs += Path(e.name).suffix.lower() in IMG_EXT
    except OSError:
        return None
    return total if imgs else None


def load_meta(series_dir: Path) -> dict:
    try:
        return json.loads((series_dir / SIDECAR).read_text())
    except (OSError, ValueError):
        return {}


def save_meta(series_dir: Path, meta: dict) -> None:
    tmp = series_dir / (SIDECAR + ".tmp")
    tmp.write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    os.replace(tmp, series_dir / SIDECAR)


def scan(root: Path) -> list[Series]:
    out: list[Series] = []
    if not root.is_dir():
        return out
    for d in sorted((p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")),
                    key=lambda p: p.name.lower()):
        s = Series(d.name, d, meta=load_meta(d))
        for p in sorted(d.iterdir(), key=lambda p: _nat(p.name)):
            if p.name.startswith("."):
                continue
            try:
                if p.is_file() and p.suffix.lower() in BOOK_EXT:
                    st = p.stat()
                    s.items.append(Item(p, st.st_size, p.suffix.lower().lstrip("."), st.st_mtime))
                elif p.is_dir() and (sz := _dir_size_if_images(p)) is not None:
                    s.items.append(Item(p, sz, "images", p.stat().st_mtime))
            except OSError:
                continue
        out.append(s)
    return out


def series_dir(root: Path, manga_title: str) -> Path:
    return root / safe_name(manga_title)


def chapter_path(root: Path, manga: Manga, ch: Chapter, multi_lang: bool) -> Path:
    """Builds the .cbz path; reuses the sidecar so renames/duplicates never clash."""
    d = series_dir(root, manga.title)
    bits = []
    if ch.volume:
        bits.append("Vol." + pad_num(ch.volume, 2))
    bits.append("Ch." + pad_num(ch.number, 4) if ch.number else "Oneshot")
    stem = f"{manga.title} - {' '.join(bits)}"
    if ch.title:
        stem += f" - {ch.title}"
    if multi_lang:
        stem += f" ({ch.lang})"
    p = d / safe_filename(stem, ".cbz")
    known = load_meta(d).get("chapters", {})
    if p.exists() and known.get(ch.id) != p.name:
        p = d / safe_filename(f"{stem} [{ch.group or ch.id[:6]}]", ".cbz")
    return p


def downloaded_ids(root: Path, manga: Manga) -> set[str]:
    """Chapter ids already on disk for this manga (file still present)."""
    d = series_dir(root, manga.title)
    chapters = load_meta(d).get("chapters", {})
    return {cid for cid, name in chapters.items() if (d / name).exists()}


def record(root: Path, manga: Manga, ch: Chapter, path: Path) -> None:
    d = path.parent
    meta = load_meta(d)
    meta["manga_id"] = manga.id
    meta["title"] = manga.title
    meta.setdefault("chapters", {})[ch.id] = path.name
    langs = set(meta.get("languages", [])) | {ch.lang}
    meta["languages"] = sorted(langs)
    save_meta(d, meta)
