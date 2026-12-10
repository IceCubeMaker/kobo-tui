"""Followed manga: remembered in ~/.config/kobo-tui/subscriptions.json.

Following records which chapters already exist ("seen"), so "new" means released
after you followed (or downloaded by hand), not the whole back catalogue.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass

from .config import CONFIG_DIR, Config
from .mangadex import ApiError, Chapter, Manga, MangaDex, dedupe

SUBS_PATH = CONFIG_DIR / "subscriptions.json"


def chapter_key(c: Chapter) -> str:
    """Stable across alternate releases of the same chapter."""
    return f"{c.volume or ''}|{c.number}|{c.lang}" if c.number else c.id


def load() -> dict[str, dict]:
    try:
        return json.loads(SUBS_PATH.read_text())
    except (OSError, ValueError):
        return {}


def save(subs: dict[str, dict]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = SUBS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(subs, indent=1, ensure_ascii=False))
    os.replace(tmp, SUBS_PATH)


def is_following(manga_id: str) -> bool:
    return manga_id in load()


def unfollow(manga_id: str) -> None:
    subs = load()
    if subs.pop(manga_id, None) is not None:
        save(subs)


def as_manga(manga_id: str, sub: dict) -> Manga:
    return Manga(id=manga_id, title=sub.get("title", manga_id), langs=sub.get("langs", []),
                 status=sub.get("status", ""), year=sub.get("year"))


def watch_langs(cfg: Config, manga: Manga) -> list[str]:
    return [l for l in cfg.languages if l in manga.langs] or manga.langs[:1] or cfg.languages


async def follow(api: MangaDex, cfg: Config, manga: Manga, langs: list[str] | None = None,
                 chapters: list[Chapter] | None = None) -> int:
    """Starts following; every chapter that exists right now counts as already seen."""
    langs = langs or watch_langs(cfg, manga)
    if chapters is None:
        chapters = await api.chapters(manga.id, langs, cfg.content_ratings)
    subs = load()
    subs[manga.id] = {"title": manga.title, "langs": manga.langs, "watch": langs,
                      "status": manga.status, "year": manga.year,
                      "seen": sorted({chapter_key(c) for c in chapters}),
                      "added": time.strftime("%Y-%m-%d")}
    save(subs)
    return len(chapters)


def mark_seen(manga_id: str, chapters: list[Chapter]) -> None:
    subs = load()
    sub = subs.get(manga_id)
    if not sub:
        return
    seen = set(sub.get("seen", [])) | {chapter_key(c) for c in chapters}
    if seen != set(sub.get("seen", [])):
        sub["seen"] = sorted(seen)
        save(subs)


@dataclass
class Update:
    manga: Manga
    chapters: list[Chapter]


async def check(api: MangaDex, cfg: Config) -> tuple[list[Update], list[str]]:
    """Returns (updates with new chapters, titles that could not be checked)."""
    from . import library
    out: list[Update] = []
    failed: list[str] = []
    for mid, sub in load().items():
        manga = as_manga(mid, sub)
        try:
            chs = dedupe(await api.chapters(mid, sub.get("watch") or watch_langs(cfg, manga),
                                            cfg.content_ratings))
        except ApiError:
            failed.append(manga.title)
            continue
        seen = set(sub.get("seen", []))
        have = library.downloaded_ids(cfg.library_path, manga)
        new = [c for c in chs if chapter_key(c) not in seen and c.id not in have]
        if new:
            out.append(Update(manga, new))
    return out, failed
