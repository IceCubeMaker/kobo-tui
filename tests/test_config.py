"""Config defaults, type-safe loading and a save/load round-trip."""

import tempfile
import unittest
from pathlib import Path

from kobotui import config


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="kobo-test-"))
        self._dir, self._path = config.CONFIG_DIR, config.CONFIG_PATH
        config.CONFIG_DIR = self.tmp
        config.CONFIG_PATH = self.tmp / "config.toml"

    def tearDown(self):
        config.CONFIG_DIR, config.CONFIG_PATH = self._dir, self._path

    def test_missing_file_gives_defaults(self):
        cfg = config.load_config()
        self.assertEqual(cfg.languages, ["en"])
        self.assertTrue(cfg.convert_docs)
        self.assertTrue(cfg.kepubify)
        self.assertEqual(cfg.kobo_manga_dir, "Manga")

    def test_round_trip(self):
        cfg = config.load_config()
        cfg.library = "/tmp/manga"
        cfg.languages = ["en", "ja"]
        cfg.hide_duplicates = False
        config.save_config(cfg)
        again = config.load_config()
        self.assertEqual(again.library, "/tmp/manga")
        self.assertEqual(again.languages, ["en", "ja"])
        self.assertFalse(again.hide_duplicates)

    def test_wrong_types_are_ignored(self):
        config.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        config.CONFIG_PATH.write_text(
            'library = 3\nlanguages = "en"\nhide_duplicates = "no"\n'
        )
        cfg = config.load_config()
        self.assertEqual(cfg.library, "~/Documents/Mangas")
        self.assertEqual(cfg.languages, ["en"])
        self.assertTrue(cfg.hide_duplicates)

    def test_broken_toml_falls_back_to_defaults(self):
        config.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        config.CONFIG_PATH.write_text("this is not = = toml")
        self.assertEqual(config.load_config().kobo_files_dir, "Books")

    def test_paths_expand_home(self):
        cfg = config.Config(library="~/x", books_library="~/y")
        self.assertEqual(cfg.library_path, Path.home() / "x")
        self.assertEqual(cfg.books_path, Path.home() / "y")


if __name__ == "__main__":
    unittest.main()
