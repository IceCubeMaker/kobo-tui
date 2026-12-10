"""CBZ writing: the zip itself and the ComicInfo.xml that readers understand."""

import tempfile
import unittest
import zipfile
from pathlib import Path

from kobotui.cbz import comic_info, pack_dir, write_cbz


class ComicInfoTest(unittest.TestCase):
    def test_fields_and_manga_flag(self):
        xml = comic_info(
            series="Series & Co",
            number="3",
            volume="1",
            title="A <title>",
            lang="en",
            web="https://example.invalid",
            pages=2,
        ).decode()
        self.assertIn("<Series>Series &amp; Co</Series>", xml)
        self.assertIn("<Number>3</Number>", xml)
        self.assertIn("<PageCount>2</PageCount>", xml)
        self.assertIn("<Manga>YesAndRightToLeft</Manga>", xml)
        self.assertIn("<LanguageISO>en</LanguageISO>", xml)

    def test_empty_fields_are_omitted(self):
        xml = comic_info(
            series="S",
            number=None,
            volume=None,
            title=None,
            lang=None,
            web=None,
            pages=1,
        ).decode()
        self.assertNotIn("<Number>", xml)
        self.assertNotIn("<Web>", xml)


class WriteCbzTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="kobo-tui-test-"))

    def test_pages_and_comic_info(self):
        dest = self.tmp / "sub" / "s.cbz"
        write_cbz(
            dest,
            [("001.jpg", b"one"), ("002.jpg", b"two")],
            comic_info(
                series="S",
                number="1",
                volume=None,
                title=None,
                lang="en",
                web=None,
                pages=2,
            ),
        )
        self.assertTrue(dest.exists())
        with zipfile.ZipFile(dest) as z:
            self.assertEqual(z.namelist(), ["001.jpg", "002.jpg", "ComicInfo.xml"])
            self.assertEqual(z.read("002.jpg"), b"two")
        self.assertFalse(dest.with_name(dest.name + ".part").exists())

    def test_pack_dir_is_naturally_ordered(self):
        src = self.tmp / "pages"
        src.mkdir()
        for n in ["10.png", "2.png", "1.png"]:
            (src / n).write_bytes(n.encode())
        dest = self.tmp / "packed.cbz"
        pack_dir(src, dest)
        with zipfile.ZipFile(dest) as z:
            # pages are renamed to zero-padded names so readers sort them right
            self.assertEqual(z.namelist(), ["0001.png", "0002.png", "0003.png"])
            self.assertEqual(z.read("0001.png"), b"1.png")
            self.assertEqual(z.read("0003.png"), b"10.png")


if __name__ == "__main__":
    unittest.main()
