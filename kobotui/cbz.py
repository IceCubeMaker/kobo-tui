"""Writes a CBZ (a zip of page images plus a ComicInfo.xml that readers understand)."""
from __future__ import annotations

import os
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

_FIXED_DATE = (2000, 1, 1, 0, 0, 0)


def comic_info(*, series: str, number: str | None, volume: str | None, title: str | None,
               lang: str | None, web: str | None, pages: int, writer: str | None = None) -> bytes:
    root = ET.Element("ComicInfo")
    for tag, val in (
        ("Series", series), ("Number", number), ("Volume", volume), ("Title", title),
        ("Writer", writer), ("LanguageISO", lang), ("Web", web), ("PageCount", str(pages)),
        ("Manga", "YesAndRightToLeft"),
    ):
        if val:
            ET.SubElement(root, tag).text = val
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def write_cbz(dest: Path, pages: list[tuple[str, bytes]], info: bytes | None = None) -> None:
    """Atomically writes `pages` ([(filename, bytes)] in reading order) to `dest`."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:
            for name, data in pages:
                z.writestr(zipfile.ZipInfo(name, _FIXED_DATE), data)
            if info:
                z.writestr(zipfile.ZipInfo("ComicInfo.xml", _FIXED_DATE), info)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def pack_dir(src: Path, dest: Path) -> None:
    """Zips a folder of page images (natural order) into a CBZ."""
    import re

    def nat(p: Path):
        return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", p.name)]

    exts = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".bmp"}
    files = sorted((p for p in src.iterdir() if p.is_file() and p.suffix.lower() in exts), key=nat)
    write_cbz(dest, [(f"{i:04d}{p.suffix.lower()}", p.read_bytes()) for i, p in enumerate(files, 1)])
