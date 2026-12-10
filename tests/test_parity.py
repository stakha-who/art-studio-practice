import hashlib
from io import BytesIO
import os
from pathlib import Path
import shlex
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4
import zlib

import psycopg
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
BRIEF = ROOT / "examples" / "brief.tsv"
ASSETS = ROOT / "examples" / "assets"


def command(prefix, *args):
    return subprocess.run(
        [*prefix, *map(str, args)],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=25,
    )


class ParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.environ.get("PGDATABASE"):
            raise RuntimeError("Set PGDATABASE to a dedicated test database")
        launcher = os.environ.get("STUDIO_JAVA_COMMAND")
        if not launcher:
            raise RuntimeError("Set STUDIO_JAVA_COMMAND to the Java launcher")
        python = [sys.executable]
        if os.environ.get("STUDIO_COVERAGE") == "1":
            python.extend(["-m", "coverage", "run", "--branch", "--parallel-mode", "--source=python"])
        cls.implementations = {
            "Python": [*python, str(ROOT / "python" / "studio.py")],
            "Java": shlex.split(launcher),
        }
        for executable in cls.implementations.values():
            result = command(executable, "init")
            if result.returncode or result.stdout.strip() != "INITIALIZED":
                raise RuntimeError(result.stderr or result.stdout)

    def compare_scenarios(self, scenario):
        transcripts = []
        for implementation, executable in self.implementations.items():
            with self.subTest(implementation=implementation), TemporaryDirectory() as folder:
                work = Path(folder)
                order = "T" + uuid4().hex[:14].upper()
                seen = []

                def call(expected, *args, diagnostic=None):
                    result = command(executable, *args)
                    self.assertEqual(result.returncode, expected, result.stderr + result.stdout)
                    if expected == 1:
                        self.assertTrue(result.stderr.strip())
                        if diagnostic is not None:
                            self.assertIn(diagnostic, result.stderr)
                        self.assertEqual(result.stdout, "")
                    lines = result.stdout.strip().replace(order, "ORDER")
                    seen.append((expected, lines))
                    return lines

                scenario(work, order, call)
                transcripts.append(seen)
        if len(transcripts) == 2:
            self.assertEqual(*transcripts)

    def prepare(self, work, order, call):
        result = call(0, "prepare", work, order, "Издательство", "Книжная серия", BRIEF)
        self.assertEqual(result, "PREPARED\tORDER\t3")
        self.assertEqual({p.name for p in (work / order).iterdir()}, {"CONCEPT", "ILL-01", "ILL-02"})

    def record(self, work, order, call, item, revision, name, source, approve=True):
        shutil.copyfile(ASSETS / source, work / order / item / name)
        call(0, "add-version", work, order, item, revision, name)
        if approve:
            call(0, "approve-version", order, item, revision)

    def test_invalid_command_line(self):
        def scenario(work, order, call):
            call(1)
            call(1, "prepare", work)
            call(1, "check-delivery")
            call(1, "unknown")
            call(1, "init", "--")

        self.compare_scenarios(scenario)

    def test_occupied_path_leaves_existing_data_intact(self):
        def scenario(work, order, call):
            (work / order).mkdir()
            conflict = work / order / "ILL-01"
            conflict.write_bytes(b"keep")
            call(1, "prepare", work, order, "Издательство", "Книжная серия", BRIEF)
            self.assertEqual(list((work / order).iterdir()), [conflict])
            self.assertEqual(conflict.read_bytes(), b"keep")
            with psycopg.connect() as connection:
                self.assertIsNone(connection.execute(
                    "SELECT code FROM studio_order WHERE code=%s", (order,)
                ).fetchone())
            conflict.unlink()
            self.prepare(work, order, call)

        self.compare_scenarios(scenario)

    def test_file_cannot_be_reused_for_another_revision(self):
        def scenario(work, order, call):
            self.prepare(work, order, call)
            self.record(work, order, call, "CONCEPT", 1, "tiny.png", "concept-v1.png")
            folder = work / order / "CONCEPT"
            if not (folder / "TINY.PNG").exists():
                shutil.copyfile(folder / "tiny.png", folder / "TINY.PNG")
            (folder / "alias.png").hardlink_to(folder / "tiny.png")
            call(0, "add-version", work, order, "CONCEPT", 1, "tiny.png")
            for name in ("tiny.png", "TINY.PNG", "alias.png"):
                call(1, "add-version", work, order, "CONCEPT", 2, name)
            with psycopg.connect() as connection:
                self.assertEqual(connection.execute(
                    "SELECT revision, state FROM artwork_version WHERE order_code=%s", (order,)
                ).fetchall(), [(1, "approved")])

        self.compare_scenarios(scenario)

    def test_invalid_images_block_delivery(self):
        def scenario(work, order, call):
            self.prepare(work, order, call)
            png = bytearray((ASSETS / "illustration.png").read_bytes())
            png[png.index(b"IDAT") + 5] ^= 1
            jpeg = (ASSETS / "illustration.jpg").read_bytes()
            for item, name, data in [
                ("CONCEPT", "tiny.png", png[:8]),
                ("ILL-01", "broken.png", png),
                ("ILL-02", "broken.jpg", jpeg[:40] + jpeg[-2:]),
            ]:
                (work / order / item / name).write_bytes(data)
                call(0, "add-version", work, order, item, 1, name)
                call(0, "approve-version", order, item, 1)
            self.assertEqual(call(2, "check-delivery", work, order).splitlines(), [
                f"BLOCKED\t{item}\tBAD_FORMAT" for item in ("CONCEPT", "ILL-01", "ILL-02")
            ])

        self.compare_scenarios(scenario)

    def test_truncated_jpeg_scan_and_valid_replacement(self):
        image = Image.new("RGB", (160, 160))
        image.putdata([(i % 193, i % 211, i % 241) for i in range(160 * 160)])
        buffer = BytesIO()
        image.save(buffer, format="JPEG")
        original = buffer.getvalue()
        broken = original[:len(original) // 2] + original[-2:]

        def scenario(work, order, call):
            brief = work / "one.tsv"
            brief.write_text("code\ttitle\tformat\nONE\tFrame\tJPEG\n", encoding="utf-8")
            call(0, "prepare", work, order, "Client", "Order", brief)
            for revision, name, data in [(1, "frame.jpg", broken), (2, "okframe.jpg", original)]:
                (work / order / "ONE" / name).write_bytes(data)
                call(0, "add-version", work, order, "ONE", revision, name)
                call(0, "approve-version", order, "ONE", revision)
                if revision == 1:
                    self.assertEqual(call(2, "check-delivery", work, order), "BLOCKED\tONE\tBAD_FORMAT")
                else:
                    self.assertEqual(call(0, "check-delivery", work, order).splitlines(), [
                        "READY\tORDER\t1",
                        "FILE\tONE\t2\tORDER/ONE/okframe.jpg\t" + hashlib.sha256(original).hexdigest(),
                    ])

        self.compare_scenarios(scenario)

    def test_unicode_whitespace_in_order_and_brief(self):
        def scenario(work, order, call):
            brief = work / "spaces.tsv"
            header = "code\ttitle\tformat\n"
            brief.write_text(header + "ONE\t\u00a0\tPNG\n", encoding="utf-8")
            call(1, "prepare", work, order, "Client", "Order", brief)
            self.assertFalse((work / order).exists())
            brief.write_text(header + " \u00a0ONE\t\u202fЭскиз \tPNG\u00a0\n", encoding="utf-8")
            call(1, "prepare", work, order, "\u00a0", "Order", brief)
            call(1, "prepare", work, order, "Client", " \u00a0", brief)
            call(0, "prepare", work, order, " Client\u00a0", "\u00a0Order ", brief)
            call(0, "prepare", work, order, "Client", "Order", brief)
            with psycopg.connect() as connection:
                row = connection.execute(
                    "SELECT o.client, o.title, d.code, d.title, d.required_format FROM studio_order o "
                    "JOIN deliverable d ON d.order_code=o.code WHERE o.code=%s", (order,)
                ).fetchone()
                self.assertEqual(row, ("Client", "Order", "ONE", "Эскиз", "PNG"))
                for sql in [
                    "UPDATE deliverable SET title=%s WHERE order_code=%s",
                    "UPDATE studio_order SET client=%s WHERE code=%s",
                    "UPDATE studio_order SET title=%s WHERE code=%s",
                ]:
                    with self.assertRaises(psycopg.errors.CheckViolation), connection.transaction():
                        connection.execute(sql, (" \u00a0\u202f", order))

        self.compare_scenarios(scenario)

    def test_leading_hyphen_in_artwork_name(self):
        def scenario(work, order, call):
            self.prepare(work, order, call)
            self.record(work, order, call, "CONCEPT", 1, "-draft.png", "concept-v1.png")
            call(0, "add-version", "--", work, order, "CONCEPT", 1, "-draft.png")
            self.assertNotIn("BLOCKED\tCONCEPT", call(2, "check-delivery", work, order))
            with psycopg.connect() as connection:
                self.assertEqual(connection.execute(
                    "SELECT file_name FROM artwork_version WHERE order_code=%s", (order,)
                ).fetchall(), [("-draft.png",)])

        self.compare_scenarios(scenario)

    def test_preparation_is_repeatable_and_conflicting_brief_is_rejected(self):
        def scenario(work, order, call):
            self.prepare(work, order, call)
            (work / order / "ILL-02").rmdir()
            self.prepare(work, order, call)
            changed = work / "changed.tsv"
            changed.write_text("code\ttitle\tformat\nOTHER\tНовая позиция\tPNG\n", encoding="utf-8")
            call(1, "prepare", work, order, "Издательство", "Книжная серия", changed)
            self.assertFalse((work / order / "OTHER").exists())
            with psycopg.connect() as connection:
                self.assertEqual(connection.execute(
                    "SELECT code FROM deliverable WHERE order_code = %s ORDER BY code", (order,)
                ).fetchall(), [("CONCEPT",), ("ILL-01",), ("ILL-02",)])

        self.compare_scenarios(scenario)

    def test_duplicate_brief_leaves_no_order(self):
        def scenario(work, order, call):
            brief = work / "duplicate.tsv"
            brief.write_text("code\ttitle\tformat\nITEM\tЭскиз\tPNG\nITEM\tФинал\tPNG\n", encoding="utf-8")
            call(1, "prepare", work, order, "Издательство", "Книжная серия", brief)
            self.assertFalse((work / order).exists())
            call(1, "check-delivery", work, order)

        self.compare_scenarios(scenario)

    def test_delivery_lists_all_issues_and_only_emits_manifest_when_ready(self):
        def scenario(work, order, call):
            self.prepare(work, order, call)
            self.record(work, order, call, "ILL-01", 1, "figure.png", "illustration.png")
            self.record(work, order, call, "ILL-02", 1, "scene.jpg", "illustration.png")
            (work / order / "ILL-01" / "figure.png").unlink()
            self.assertEqual(
                call(2, "check-delivery", work, order).splitlines(),
                ["BLOCKED\tCONCEPT\tNOT_APPROVED", "BLOCKED\tILL-01\tMISSING_FILE",
                 "BLOCKED\tILL-02\tBAD_FORMAT"],
            )
            self.record(work, order, call, "CONCEPT", 1, "concept.png", "concept-v1.png")
            self.record(work, order, call, "ILL-01", 2, "figure-v2.png", "illustration.png")
            self.record(work, order, call, "ILL-02", 2, "scene-v2.jpg", "illustration.jpg")
            result = call(0, "check-delivery", work, order).splitlines()
            self.assertEqual(result[0], "READY\tORDER\t3")
            expected = [
                ("CONCEPT", 1, "concept.png", "concept-v1.png"),
                ("ILL-01", 2, "figure-v2.png", "illustration.png"),
                ("ILL-02", 2, "scene-v2.jpg", "illustration.jpg"),
            ]
            self.assertEqual(result[1:], [
                f"FILE\t{item}\t{revision}\tORDER/{item}/{name}\t"
                + hashlib.sha256((ASSETS / source).read_bytes()).hexdigest()
                for item, revision, name, source in expected
            ])

        self.compare_scenarios(scenario)

    def test_draft_does_not_replace_approval_and_edited_file_is_rejected(self):
        def scenario(work, order, call):
            self.prepare(work, order, call)
            self.record(work, order, call, "CONCEPT", 1, "concept-v1.png", "concept-v1.png")
            self.record(work, order, call, "CONCEPT", 2, "concept-v2.png", "concept-v2.png", approve=False)
            self.assertNotIn("BLOCKED\tCONCEPT", call(2, "check-delivery", work, order))
            shutil.copyfile(ASSETS / "concept-v2.png", work / order / "CONCEPT" / "concept-v1.png")
            self.assertIn("BLOCKED\tCONCEPT\tCHANGED_FILE", call(2, "check-delivery", work, order))
            call(0, "approve-version", order, "CONCEPT", "2")
            self.assertNotIn("BLOCKED\tCONCEPT", call(2, "check-delivery", work, order))
            with psycopg.connect() as connection:
                rows = connection.execute(
                    "SELECT revision, state FROM artwork_version WHERE order_code=%s ORDER BY revision", (order,)
                ).fetchall()
                self.assertEqual(rows, [(1, "superseded"), (2, "approved")])
                with self.assertRaises(psycopg.errors.UniqueViolation), connection.transaction():
                    connection.execute(
                        "UPDATE artwork_version SET state='approved' WHERE order_code=%s AND revision=1", (order,)
                    )

        self.compare_scenarios(scenario)

    def test_invalid_version_and_invalid_filename_are_rejected(self):
        def scenario(work, order, call):
            self.prepare(work, order, call)
            call(1, "approve-version", order, "CONCEPT", "99")
            shutil.copyfile(ASSETS / "concept-v1.png", work / order / "outside.png")
            shutil.copyfile(ASSETS / "concept-v1.png", work / order / "CONCEPT" / "concept.png")
            for revision in ("0", "01", "-1", "2147483648"):
                call(1, "add-version", work, order, "CONCEPT", revision, "concept.png",
                     diagnostic="Revision must be between 1 and 2147483647")
            call(1, "add-version", work, order, "CONCEPT", 1, "../outside.png")

        self.compare_scenarios(scenario)

    def test_png_stream_and_end_marker(self):
        image = Image.new("RGB", (160, 160))
        image.putdata([(i % 193, i % 211, i % 241) for i in range(160 * 160)])
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        png = buffer.getvalue()
        start = png.index(b"IDAT")
        size = int.from_bytes(png[start - 4:start], "big")
        compressed = png[start + 4:start + 4 + size]

        def chunk(data):
            body = b"IDAT" + data
            return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

        def replace_data(*parts):
            return png[:start - 4] + b"".join(chunk(part) for part in parts) + png[start + size + 8:]

        broken = {
            "A": replace_data(compressed[:-1]),
            "B": replace_data(compressed[:-4]),
            "C": png + png[-12:],
            "D": png + b"ABC" + png[-12:],
        }
        valid = replace_data(compressed[:1], compressed[1:-2], compressed[-2:])

        def scenario(work, order, call):
            brief = work / "png.tsv"
            brief.write_text("code\ttitle\tformat\n" + "".join(
                f"{key}\tFrame\tPNG\n" for key in broken
            ), encoding="utf-8")
            call(0, "prepare", work, order, "Client", "Order", brief)
            for revision in (1, 2):
                for key, data in broken.items():
                    name = f"frame{revision}.png"
                    (work / order / key / name).write_bytes(data if revision == 1 else valid)
                    call(0, "add-version", work, order, key, revision, name)
                    call(0, "approve-version", order, key, revision)
                if revision == 1:
                    self.assertEqual(call(2, "check-delivery", work, order).splitlines(),
                                     [f"BLOCKED\t{key}\tBAD_FORMAT" for key in broken])
                else:
                    digest = hashlib.sha256(valid).hexdigest()
                    self.assertEqual(call(0, "check-delivery", work, order).splitlines(), [
                        "READY\tORDER\t4",
                        *(f"FILE\t{key}\t2\tORDER/{key}/frame2.png\t{digest}" for key in broken),
                    ])

        self.compare_scenarios(scenario)

    def test_utf8_manifest(self):
        def scenario(work, order, call):
            brief = work / "art.tsv"
            brief.write_text("code\ttitle\tformat\nONE\tЭскиз\tPNG\n", encoding="utf-8")
            call(0, "prepare", work, order, "Заказчик", "Заказ", brief)
            self.record(work, order, call, "ONE", 1, "Рисунок-ёж.png", "concept-v1.png")
            digest = hashlib.sha256((ASSETS / "concept-v1.png").read_bytes()).hexdigest()
            self.assertEqual(call(0, "check-delivery", work, order),
                             "READY\tORDER\t1\nFILE\tONE\t1\tORDER/ONE/Рисунок-ёж.png\t" + digest)

        with patch.dict(os.environ, PYTHONUTF8="0", PYTHONIOENCODING="cp1251"):
            self.compare_scenarios(scenario)

    def test_database_constraints(self):
        def scenario(work, order, call):
            self.prepare(work, order, call)
            self.record(work, order, call, "CONCEPT", 1, "one.png", "concept-v1.png")
            self.record(work, order, call, "CONCEPT", 2, "two.png", "concept-v2.png", approve=False)
            invalid = [
                ("deliverable_code='UNKNOWN'", psycopg.errors.ForeignKeyViolation),
                ("revision=0", psycopg.errors.CheckViolation),
                ("file_name='ONE.PNG'", psycopg.errors.UniqueViolation),
                ("sha256='abc'", psycopg.errors.CheckViolation),
                ("state='approved'", psycopg.errors.UniqueViolation),
            ]
            with psycopg.connect() as connection:
                for change, error in invalid:
                    with self.assertRaises(error), connection.transaction():
                        connection.execute(
                            "UPDATE artwork_version SET " + change + " WHERE order_code=%s AND revision=2",
                            (order,),
                        )
                self.assertEqual(connection.execute(
                    "SELECT revision, file_name, state FROM artwork_version WHERE order_code=%s ORDER BY revision",
                    (order,),
                ).fetchall(), [(1, "one.png", "approved"), (2, "two.png", "draft")])

        self.compare_scenarios(scenario)

    def test_blank_lines_and_empty_fields(self):
        def scenario(work, order, call):
            brief = work / "empty.tsv"
            source = "code\ttitle\tformat\nONE\tFrame\tPNG\n"
            for row in ("\t\t", " \t \t ", "TWO\t\tPNG", "TWO\tbad\0name\tPNG", "TWO\tPNG"):
                brief.write_text(source + row + "\n", encoding="utf-8")
                call(1, "prepare", work, order, "Client", "Order", brief, diagnostic="row 3")
                self.assertFalse((work / order).exists())
            brief.write_text(source + "\n   \n", encoding="utf-8")
            self.assertEqual(call(0, "prepare", work, order, "Client", "Order", brief),
                             "PREPARED\tORDER\t1")

        self.compare_scenarios(scenario)

    def test_empty_and_unknown_order(self):
        def scenario(work, order, call):
            call(1, "check-delivery", work, order)
            with psycopg.connect() as connection:
                connection.execute(
                    "INSERT INTO studio_order (code, client, title) VALUES (%s, 'Client', 'Order')", (order,)
                )
            call(1, "check-delivery", work, order)

        self.compare_scenarios(scenario)

    def test_revision_conflict_keeps_original_approval(self):
        def scenario(work, order, call):
            self.prepare(work, order, call)
            self.record(work, order, call, "CONCEPT", 1, "one.png", "concept-v1.png")
            path = work / order / "CONCEPT" / "one.png"
            original = path.read_bytes()
            shutil.copyfile(ASSETS / "concept-v2.png", path)
            call(1, "add-version", work, order, "CONCEPT", 1, "one.png",
                 diagnostic="Revision already exists with different content")
            call(1, "approve-version", order, "CONCEPT", 2, diagnostic="Unknown artwork revision")
            call(1, "approve-version", order, "UNKNOWN", 1, diagnostic="Unknown deliverable")
            self.assertIn("BLOCKED\tCONCEPT\tCHANGED_FILE", call(2, "check-delivery", work, order))
            path.write_bytes(original)
            call(0, "approve-version", order, "CONCEPT", 1)
            self.assertNotIn("BLOCKED\tCONCEPT", call(2, "check-delivery", work, order))
            with psycopg.connect() as connection:
                rows = connection.execute(
                    "SELECT revision, sha256, state FROM artwork_version WHERE order_code=%s", (order,)
                ).fetchall()
                self.assertEqual(rows, [(1, hashlib.sha256(original).hexdigest(), "approved")])

        self.compare_scenarios(scenario)

    def test_database_rejects_invalid_codes_and_paths(self):
        def scenario(work, order, call):
            self.prepare(work, order, call)
            self.record(work, order, call, "CONCEPT", 1, "one.png", "concept-v1.png")
            with psycopg.connect() as connection:
                for name in ("../other.png", "dir\\art.png", "tab\tart.png", "end.", "end ", "bad:name"):
                    with self.assertRaises(psycopg.errors.CheckViolation), connection.transaction():
                        connection.execute(
                            "UPDATE artwork_version SET file_name=%s WHERE order_code=%s", (name, order)
                        )
                for code in ("", "bad", "../", "X" * 33):
                    with self.assertRaises(psycopg.errors.CheckViolation), connection.transaction():
                        connection.execute(
                            "INSERT INTO studio_order (code,client,title) VALUES (%s,'Client','Order')", (code,)
                        )
                    with self.assertRaises(psycopg.errors.CheckViolation), connection.transaction():
                        connection.execute(
                            "INSERT INTO deliverable (order_code,code,title,required_format) "
                            "VALUES (%s,%s,'Frame','PNG')", (order, code)
                        )
                self.assertEqual(connection.execute(
                    "SELECT file_name FROM artwork_version WHERE order_code=%s", (order,)
                ).fetchall(), [("one.png",)])

        self.compare_scenarios(scenario)

    def test_shared_order_between_implementations(self):
        python, java = self.implementations.values()
        with TemporaryDirectory() as folder:
            work = Path(folder)
            order = "T" + uuid4().hex[:14].upper()
            brief = work / "one.tsv"
            brief.write_text("code\ttitle\tformat\nART\tЭскиз\tPNG\n", encoding="utf-8-sig")

            def run(prefix, *args):
                result = command(prefix, *args)
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout.splitlines()

            for prefix in (python, java):
                self.assertEqual(run(prefix, "prepare", work, order, "Client", "Order", brief),
                                 [f"PREPARED\t{order}\t1"])
            for number, artist, reviewer in [(1, python, java), (2, java, python)]:
                name = f"concept-v{number}.png"
                shutil.copyfile(ASSETS / name, work / order / "ART" / name)
                run(artist, "add-version", work, order, "ART", number, name)
                run(reviewer, "approve-version", order, "ART", number)
                digest = hashlib.sha256((ASSETS / name).read_bytes()).hexdigest()
                expected = [f"READY\t{order}\t1", f"FILE\tART\t{number}\t{order}/ART/{name}\t{digest}"]
                for prefix in (python, java):
                    self.assertEqual(run(prefix, "check-delivery", work, order), expected)
                self.assertEqual(sorted(p.name for p in (work / order / "ART").iterdir()),
                                 [f"concept-v{i}.png" for i in range(1, number + 1)])


    def test_png_pixel_count_and_final_padding(self):
        def chunk(kind, body):
            payload = kind + body
            return struct.pack(">I", len(body)) + payload + struct.pack(">I", zlib.crc32(payload))

        def image(width, height, depth, color, interlace, *data):
            header = struct.pack(">IIBBBBB", width, height, depth, color, 0, 0, interlace)
            return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + b"".join(
                chunk(b"IDAT", part) for part in data
            ) + chunk(b"IEND", b"")

        width, height = 31, 19
        line = b"\x00" + b"\x2a" * (width * 3)
        raw = line * height
        compressed = zlib.compress(raw)
        adam7 = bytearray()
        for x, y, dx, dy in [(0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
                             (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)]:
            pass_width = len(range(x, width, dx))
            for _ in range(y, height, dy):
                adam7.extend(b"\x00" + bytes([42]) * (pass_width * 3))

        invalid = {
            "A": image(width, height, 8, 2, 0, zlib.compress(raw + line)),
            "B": image(width, height, 8, 2, 0, zlib.compress(raw[:-1])),
            "C": image(width, height, 8, 2, 0, compressed + b"\x00" * 4, b"\x00"),
            "D": image(width, height, 8, 2, 1, zlib.compress(adam7 + b"\x00")),
        }
        valid = {
            "A": image(width, height, 8, 2, 0, compressed[:-2], compressed[-2:] + b"\x00" * 4),
            "B": image(13, 5, 1, 0, 0, zlib.compress(b"\x00\xaa\xa8" * 5)),
            "C": image(9, 5, 16, 0, 0, zlib.compress((b"\x00" + b"\x10\x80" * 9) * 5)),
            "D": image(width, height, 8, 2, 1, zlib.compress(adam7)),
        }
        self.check_updated_images("PNG", "png", invalid, valid)

    def test_jpeg_end_marker_at_file_end(self):
        im = Image.new("RGB", (64, 48))
        im.putdata([(i % 251, i % 193, i % 113) for i in range(64 * 48)])

        def encode(image, **options):
            data = BytesIO()
            image.save(data, "JPEG", **options)
            return data.getvalue()

        original = encode(im)
        app_payload = b"thumbnail \xff\xd8 content \xff\xd9"
        app = b"\xff\xea" + struct.pack(">H", len(app_payload) + 2) + app_payload
        invalid = {
            "A": original + b"\xff\xd9",
            "B": original + b"trailing data",
            "C": original + original,
            "D": original[:-2],
        }
        valid = {
            "A": original,
            "B": original[:2] + app + original[2:],
            "C": encode(im, progressive=True),
            "D": encode(im, restart_marker_blocks=1),
        }
        self.assertIn(b"\xff\xd0", valid["D"])
        self.check_updated_images("JPEG", "jpg", invalid, valid)

    def check_updated_images(self, file_format, extension, invalid, valid):
        def scenario(work, order, call):
            brief = work / "formats.tsv"
            brief.write_text("code\ttitle\tformat\n" + "".join(
                f"{key}\tFrame\t{file_format}\n" for key in invalid
            ), encoding="utf-8")
            call(0, "prepare", work, order, "Client", "Order", brief)
            for number, images in enumerate((invalid, valid), 1):
                name = f"frame{number}.{extension}"
                for key, data in images.items():
                    (work / order / key / name).write_bytes(data)
                    call(0, "add-version", work, order, key, number, name)
                    call(0, "approve-version", order, key, number)
                if number == 1:
                    self.assertEqual(call(2, "check-delivery", work, order).splitlines(),
                                     [f"BLOCKED\t{key}\tBAD_FORMAT" for key in invalid])
                else:
                    expected = [f"READY\tORDER\t{len(valid)}"]
                    for key, data in valid.items():
                        digest = hashlib.sha256(data).hexdigest()
                        expected.append(f"FILE\t{key}\t2\tORDER/{key}/{name}\t{digest}")
                    self.assertEqual(call(0, "check-delivery", work, order).splitlines(), expected)

        self.compare_scenarios(scenario)


if __name__ == "__main__":
    unittest.main()
