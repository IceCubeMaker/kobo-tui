"""Small helpers shared by the downloader, the library and the Kobo sender."""
from __future__ import annotations

import re

_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def human(n: float) -> str:
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000
    return f"{n:.1f} TB"


def safe_name(s: str, maxlen: int = 150) -> str:
    """A file/folder name that is valid on FAT32 (the Kobo's filesystem) too."""
    s = _BAD.sub("_", s or "").strip()
    s = re.sub(r"\s+", " ", s).rstrip(" .")
    if len(s.encode()) > maxlen:
        s = s.encode()[:maxlen].decode(errors="ignore").rstrip(" .")
    return s or "_"


def safe_filename(stem: str, suffix: str, maxlen: int = 200) -> str:
    """Like safe_name for a stem, but never truncates the extension away."""
    keep = max(20, maxlen - len(suffix.encode()))
    return safe_name(stem, keep) + suffix


def to_float(s: str | None) -> float | None:
    try:
        return float(s) if s not in (None, "") else None
    except ValueError:
        return None


def chapter_sort_key(volume: str | None, number: str | None) -> tuple[float, float]:
    v, c = to_float(volume), to_float(number)
    return (v if v is not None else 1e9, c if c is not None else 1e9)


def pad_num(s: str, width: int) -> str:
    """'12.5' -> '0012.5' so file names sort correctly on the device."""
    whole, dot, frac = s.partition(".")
    return (whole.zfill(width) + dot + frac) if whole.isdigit() else s


def bar(frac: float, width: int = 14) -> str:
    frac = max(0.0, min(1.0, frac))
    full = int(frac * width)
    return "█" * full + "░" * (width - full)
