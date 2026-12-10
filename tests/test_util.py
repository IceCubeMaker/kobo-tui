"""FAT32-safe names, sizes, ordering and progress bars."""

import unittest

from kobotui.util import (
    bar,
    chapter_sort_key,
    human,
    pad_num,
    safe_filename,
    safe_name,
    to_float,
)


class HumanTest(unittest.TestCase):
    def test_units(self):
        self.assertEqual(human(512), "512 B")
        self.assertEqual(human(1500), "1.5 KB")
        self.assertEqual(human(2_500_000), "2.5 MB")
        self.assertEqual(human(3_100_000_000), "3.1 GB")


class SafeNameTest(unittest.TestCase):
    def test_strips_forbidden_characters(self):
        self.assertEqual(safe_name('a<b>c:d"e/f\\g|h?i*j'), "a_b_c_d_e_f_g_h_i_j")

    def test_control_characters_and_trailing_dots(self):
        self.assertEqual(safe_name("chapter\x00\x1f1 .. "), "chapter__1")

    def test_empty_becomes_placeholder(self):
        self.assertEqual(safe_name(""), "_")
        self.assertEqual(safe_name("   "), "_")

    def test_truncates_on_a_character_boundary(self):
        out = safe_name("é" * 200, maxlen=50)
        self.assertLessEqual(len(out.encode()), 50)

    def test_filename_keeps_its_extension(self):
        out = safe_filename("x" * 400, ".cbz")
        self.assertTrue(out.endswith(".cbz"))
        self.assertGreater(len(out), 4)


class NumbersTest(unittest.TestCase):
    def test_to_float(self):
        self.assertEqual(to_float("12.5"), 12.5)
        self.assertIsNone(to_float(None))
        self.assertIsNone(to_float(""))
        self.assertIsNone(to_float("extra"))

    def test_pad_num(self):
        self.assertEqual(pad_num("12.5", 4), "0012.5")
        self.assertEqual(pad_num("7", 3), "007")
        self.assertEqual(pad_num("bonus", 3), "bonus")


class OrderingTest(unittest.TestCase):
    def test_volumes_and_chapters_sort_numerically(self):
        keys = [chapter_sort_key(*p) for p in [("2", "10"), ("1", "9"), (None, "3")]]
        self.assertEqual(sorted(keys)[0], chapter_sort_key("1", "9"))
        # no volume sorts last
        self.assertEqual(sorted(keys)[-1], chapter_sort_key(None, "3"))

    def test_bar_is_clamped(self):
        self.assertEqual(bar(-1.0, 10), "░" * 10)
        self.assertEqual(bar(2.0, 10), "█" * 10)
        self.assertEqual(bar(0.5, 10), "█" * 5 + "░" * 5)


if __name__ == "__main__":
    unittest.main()
