"""CLI surface that needs no device: the parser and the `config` subcommand."""

import contextlib
import io
import unittest

from kobotui import cli


class CliTest(unittest.TestCase):
    def test_config_prints_the_path(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(["config"])
        self.assertTrue(out.getvalue().strip().endswith("config.toml"))

    def test_help_exits_cleanly(self):
        with (
            self.assertRaises(SystemExit) as cm,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            cli.main(["--help"])
        self.assertEqual(cm.exception.code, 0)

    def test_send_requires_a_path(self):
        with (
            self.assertRaises(SystemExit) as cm,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            cli.main(["send"])
        self.assertNotEqual(cm.exception.code, 0)


class SubsKeyTest(unittest.TestCase):
    def test_chapter_key_is_stable_across_releases(self):
        from kobotui import subs

        class C:
            def __init__(self, **kw):
                self.__dict__.update(kw)

        a = C(id="aaa", volume="1", number="5", lang="en")
        b = C(id="bbb", volume="1", number="5", lang="en")
        self.assertEqual(subs.chapter_key(a), subs.chapter_key(b))
        self.assertEqual(subs.chapter_key(a), "1|5|en")

    def test_chapter_key_falls_back_to_the_id(self):
        from kobotui import subs

        class C:
            id = "aaa"
            volume = None
            number = None
            lang = "en"

        self.assertEqual(subs.chapter_key(C()), "aaa")


if __name__ == "__main__":
    unittest.main()
