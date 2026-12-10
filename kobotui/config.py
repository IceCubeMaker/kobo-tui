from __future__ import annotations

import os
import tomllib
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

import tomli_w

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "kobo-tui"
CONFIG_PATH = CONFIG_DIR / "config.toml"

RATINGS = ["safe", "suggestive", "erotica", "pornographic"]


@dataclass
class Config:
    # --- downloads ---
    library: str = "~/Documents/Mangas"
    books_library: str = "~/Documents/Books"   # where downloaded ebooks are saved
    languages: list[str] = field(default_factory=lambda: ["en"])
    content_ratings: list[str] = field(default_factory=lambda: ["safe", "suggestive", "erotica"])
    data_saver: bool = False          # smaller, recompressed images
    chapter_concurrency: int = 2      # chapters downloaded at once
    image_concurrency: int = 6        # images fetched at once per chapter
    hide_duplicates: bool = True      # one release per chapter number
    covers: bool = True               # show cover art in the search details
    # --- kobo ---
    kobo_path: str = ""               # empty = auto-detect
    kobo_manga_dir: str = "Manga"     # folder on the Kobo for manga
    kobo_files_dir: str = "Books"     # default folder on the Kobo for other files
    convert_docs: bool = True         # docx/odt/md/... -> EPUB (needs pandoc)
    kepubify: bool = True             # EPUB -> KEPUB (needs kepubify)
    auto_send: bool = False           # push each finished download to a connected Kobo
    eject_after: bool = False         # unmount the Kobo when a transfer finishes
    prompt_on_connect: bool = True    # popup (via `kobo-tui watch`) when the Kobo is connected

    @property
    def books_path(self) -> Path:
        return Path(os.path.expanduser(self.books_library))

    @property
    def library_path(self) -> Path:
        return Path(os.path.expanduser(self.library))


def load_config() -> Config:
    cfg = Config()
    try:
        data = tomllib.loads(CONFIG_PATH.read_text())
    except (OSError, tomllib.TOMLDecodeError):
        return cfg
    for f in fields(Config):
        if f.name in data and isinstance(data[f.name], type(getattr(cfg, f.name))):
            setattr(cfg, f.name, data[f.name])
    return cfg


def save_config(cfg: Config) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_PATH.with_suffix(".tmp")
    tmp.write_text(tomli_w.dumps(asdict(cfg)))
    os.replace(tmp, CONFIG_PATH)
