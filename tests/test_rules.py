from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image

from python import studio


class RulesTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.brief = self.root / "brief.tsv"

    def test_bom_order_and_internal_spaces(self):
        self.brief.write_bytes(
            "\ufeffcode\ttitle\tformat\r\n B \t\u00a0Синий  лес\u202f\tPNG \r\nA\tFall\tJPEG\r\n".encode("utf-8")
        )
        rows = studio.read_brief(self.brief)
        self.assertEqual(list(rows), ["B", "A"])
        self.assertEqual(rows["B"], ("Синий  лес", "PNG"))

    def test_header_and_empty_brief(self):
        for text in ("", "title\tcode\tformat\nFrame\tX\tPNG", "code\ttitle\tformat\n\n \n"):
            with self.subTest(text=text):
                self.brief.write_text(text, encoding="utf-8")
                with self.assertRaises(ValueError):
                    studio.read_brief(self.brief)

    def test_bad_row_number(self):
        for row in (" X \tNew\tJPEG", "B\tNew\tBMP", "B\tNew\tPNG\textra", "B\t\u202f\tPNG"):
            with self.subTest(row=row):
                self.brief.write_text("code\ttitle\tformat\nX\tFrame\tPNG\n" + row, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "row 3"):
                    studio.read_brief(self.brief)

    def test_code_boundaries(self):
        code = "A12345678901234567890123456789_-"
        self.assertEqual(studio.valid_code(code), code)
        for value in ("", "x", "A/B", "A B", "_A", code + "Z"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                studio.valid_code(value)

    def test_revision_boundaries(self):
        self.assertEqual(studio.version_number("1"), 1)
        self.assertEqual(studio.version_number("2147483647"), 2147483647)
        for value in ("0", "-1", "01", "+2", "1.5", "2147483648"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                studio.version_number(value)

    def test_extension_and_contents(self):
        file = self.root / "frame.PNG"
        image = Image.new("RGB", (320, 240))
        image.save(file, format="PNG")
        self.assertTrue(studio.has_format(file, "PNG"))
        self.assertFalse(studio.has_format(file, "JPEG"))
        image.save(file, format="JPEG")
        self.assertFalse(studio.has_format(file, "PNG"))

    def test_rollback_after_partial_creation(self):
        self.brief.write_text("code\ttitle\tformat\nA\tOne\tPNG\nB\tTwo\tPNG\n", encoding="utf-8")
        order = self.root / "ORDER"
        order.mkdir()
        existing = order / "notes.txt"
        existing.write_bytes(b"keep")
        original = Path.mkdir

        def create(path, *args, **kwargs):
            if path == order / "B":
                raise PermissionError("Access denied")
            return original(path, *args, **kwargs)

        with patch.object(Path, "mkdir", create):
            connection = MagicMock()
            connection.execute.return_value.fetchone.return_value = None
            with self.assertRaises(PermissionError):
                studio.prepare(connection, self.root, "ORDER", "Client", "Title", self.brief)
        self.assertEqual(list(order.iterdir()), [existing])
        self.assertEqual(existing.read_bytes(), b"keep")


if __name__ == "__main__":
    unittest.main()
