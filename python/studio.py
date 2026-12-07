import argparse
from contextlib import closing, suppress
import hashlib
import os
from pathlib import Path
import re
import struct
import sys
import zlib

import psycopg
import turbojpeg
from PIL import Image


SCHEMA = Path(__file__).resolve().parents[1] / "database" / "schema.sql"
CODE = re.compile(r"[A-Z0-9][A-Z0-9_-]{0,31}")
FORMATS = {"PNG": {".png"}, "JPEG": {".jpg", ".jpeg"}}


def valid_code(code):
    if not CODE.fullmatch(code):
        raise ValueError(f"Invalid code: {code}")
    return code


def read_brief(path):
    rows = path.read_text(encoding="utf-8-sig").split("\n")
    if not rows or rows[0] != "code\ttitle\tformat":
        raise ValueError("Expected TSV header: code, title, format")
    items = {}
    for number, row in enumerate(rows[1:], 2):
        if "\t" not in row and not row.strip():
            continue
        fields = row.split("\t")
        if len(fields) != 3 or "\x00" in row:
            raise ValueError(f"Invalid brief row {number}")
        code, title, file_format = (value.strip() for value in fields)
        if not CODE.fullmatch(code) or code in items or not title or file_format not in FORMATS:
            raise ValueError(f"Invalid or duplicate deliverable in row {number}: {code}")
        items[code] = (title, file_format)
    if not items:
        raise ValueError("Brief has no deliverables")
    return items


def connect():
    return psycopg.connect(
        host=os.getenv("PGHOST", "127.0.0.1"),
        port=os.getenv("PGPORT", "5432"),
        dbname=os.getenv("PGDATABASE", "studio_practice"),
        user=os.getenv("PGUSER", "postgres"),
        connect_timeout=5,
        autocommit=True,
    )


def require_order(connection, code):
    valid_code(code)
    if not connection.execute(
        "SELECT 1 FROM studio_order WHERE code = %s", (code,)
    ).fetchone():
        raise ValueError(f"Unknown order: {code}")


def prepare(connection, root, code, client, title, brief):
    valid_code(code)
    client, title = client.strip(), title.strip()
    if not client or not title:
        raise ValueError("Enter both client and order title")
    items = read_brief(brief)

    created = []
    try:
        with connection.transaction():
            connection.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (code,))
            order = connection.execute(
                "SELECT client, title FROM studio_order WHERE code = %s", (code,)
            ).fetchone()
            if order is not None:
                saved = {
                    key: (name, file_format)
                    for key, name, file_format in connection.execute(
                        "SELECT code, title, required_format FROM deliverable WHERE order_code = %s",
                        (code,),
                    )
                }
                if order != (client, title) or saved != items:
                    raise ValueError("Order already exists with a different brief")
            else:
                connection.execute(
                    "INSERT INTO studio_order (code, client, title) VALUES (%s, %s, %s)",
                    (code, client, title),
                )
                with connection.cursor() as cursor:
                    cursor.executemany(
                        "INSERT INTO deliverable (order_code, code, title, required_format) "
                        "VALUES (%s, %s, %s, %s)",
                        ((code, key, *item) for key, item in items.items()),
                    )
            root.mkdir(parents=True, exist_ok=True)
            directories = [root.resolve() / code]
            directories.extend(work_directory(root, code, key) for key in items)
            for directory in directories:
                if not directory.exists():
                    directory.mkdir()
                    created.append(directory)
    except (OSError, ValueError, psycopg.Error):
        for directory in reversed(created):
            with suppress(OSError):
                directory.rmdir()
        raise
    return len(items)


def work_directory(root, code, item):
    directory = root.resolve()
    for component in (code, item):
        directory = directory / valid_code(component)
        if directory.is_symlink() or directory.is_junction():
            raise ValueError(f"Linked work directory: {component}")
        if directory.exists() and not directory.is_dir():
            raise NotADirectoryError(directory)
    return directory


def artwork_path(root, code, item, name):
    if not name or name.endswith((" ", ".")) or re.search(r'[\\/:*?"<>|\x00-\x1f\x7f]', name):
        raise ValueError("Expected a plain artwork file name")
    directory = work_directory(root, code, item)
    path = directory / name
    if path.is_symlink() or path.resolve().parent != directory or not path.is_file():
        raise FileNotFoundError(name)
    return path


def version_number(value):
    if not re.fullmatch(r"[1-9][0-9]{0,9}", value) or int(value) > 2147483647:
        raise ValueError("Revision must be between 1 and 2147483647")
    return int(value)


def add_version(connection, root, code, item, revision, name):
    require_order(connection, code)
    path = artwork_path(root, code, item, name)
    with path.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    with connection.transaction():
        lock_deliverable(connection, code, item)
        saved = connection.execute(
            "SELECT file_name, sha256 FROM artwork_version "
            "WHERE order_code = %s AND deliverable_code = %s AND revision = %s",
            (code, item, revision),
        ).fetchone()
        if saved is None:
            for (previous,) in connection.execute(
                "SELECT file_name FROM artwork_version WHERE order_code = %s AND deliverable_code = %s",
                (code, item),
            ):
                prior = path.with_name(previous)
                if previous.lower() == name.lower() or (prior.exists() and prior.samefile(path)):
                    raise ValueError("This file already belongs to a revision")
            connection.execute(
                "INSERT INTO artwork_version (order_code, deliverable_code, revision, file_name, sha256) "
                "VALUES (%s, %s, %s, %s, %s)",
                (code, item, revision, name, digest),
            )
        elif saved != (name, digest):
            raise ValueError("Revision already exists with different content")


def lock_deliverable(connection, code, item):
    if not connection.execute(
        "SELECT 1 FROM deliverable WHERE order_code = %s AND code = %s FOR UPDATE",
        (code, item),
    ).fetchone():
        raise ValueError("Unknown deliverable")


def approve_version(connection, code, item, revision):
    valid_code(code)
    valid_code(item)
    with connection.transaction():
        lock_deliverable(connection, code, item)
        if not connection.execute(
            "SELECT 1 FROM artwork_version "
            "WHERE order_code = %s AND deliverable_code = %s AND revision = %s",
            (code, item, revision),
        ).fetchone():
            raise ValueError("Unknown artwork revision")
        connection.execute(
            "UPDATE artwork_version SET state = 'superseded' WHERE order_code = %s "
            "AND deliverable_code = %s AND state = 'approved' AND revision <> %s",
            (code, item, revision),
        )
        connection.execute(
            "UPDATE artwork_version SET state = 'approved' "
            "WHERE order_code = %s AND deliverable_code = %s AND revision = %s",
            (code, item, revision),
        )


def png_pixel_bytes(header):
    width, height, depth, color, compression, filtering, interlace = struct.unpack(">IIBBBBB", header)
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
    depths = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
    if (not 0 < width <= 0x7fffffff or not 0 < height <= 0x7fffffff
            or depth not in depths.get(color, ()) or compression or filtering or interlace not in (0, 1)):
        return None
    bits_per_pixel = depth * channels[color]
    passes = ((0, 0, 1, 1),) if interlace == 0 else (
        (0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
        (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2),
    )
    total = 0
    for x, y, dx, dy in passes:
        columns = (width - x + dx - 1) // dx
        rows = (height - y + dy - 1) // dy
        if columns > 0 and rows > 0:
            row_bytes = (columns * bits_per_pixel + 7) // 8 + 1
            total += rows * row_bytes
    return total


def valid_png_stream(file):
    if file.read(16) != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR":
        return False
    header = file.read(13)
    if len(header) != 13 or file.read(4) != zlib.crc32(b"IHDR" + header).to_bytes(4, "big"):
        return False
    remaining = png_pixel_bytes(header)
    if remaining is None:
        return False
    decoder = zlib.decompressobj()
    started = closed = padded = False
    while True:
        chunk = file.read(8)
        if len(chunk) != 8:
            return False
        size = int.from_bytes(chunk[:4], "big")
        kind = chunk[4:]
        is_data = kind == b"IDAT"
        if size > 0x7fffffff or kind == b"IHDR" or (is_data and (closed or padded)):
            return False
        if is_data:
            started = True
        elif started:
            closed = True
        crc = zlib.crc32(kind)
        unread = size
        while unread:
            block = file.read(min(8192, unread))
            if not block:
                return False
            unread -= len(block)
            crc = zlib.crc32(block, crc)
            if is_data:
                while block and not decoder.eof:
                    remaining -= len(decoder.decompress(block, 65536))
                    if remaining < 0:
                        return False
                    block = decoder.unconsumed_tail
                if decoder.eof and (block or decoder.unused_data):
                    padded = True
        if file.read(4) != crc.to_bytes(4, "big"):
            return False
        if kind == b"IEND":
            return size == 0 and decoder.eof and remaining == 0 and not file.read(1)


def next_jpeg_marker(file, in_scan):
    while True:
        byte = file.read(1)
        if in_scan:
            while byte and byte != b"\xff":
                byte = file.read(1)
        if byte != b"\xff":
            return None
        byte = file.read(1)
        while byte == b"\xff":
            byte = file.read(1)
        if not byte:
            return None
        marker = byte[0]
        if not in_scan or (marker != 0 and not 0xd0 <= marker <= 0xd7):
            return marker


def valid_jpeg_stream(file):
    if file.read(2) != b"\xff\xd8":
        return False
    in_scan = False
    saw_scan = False
    while True:
        marker = next_jpeg_marker(file, in_scan)
        if marker is None or marker in (0, 0xd8) or 0xd0 <= marker <= 0xd7:
            return False
        if marker == 0xd9:
            return saw_scan and not file.read(1)
        if marker == 0x01:
            continue
        length = int.from_bytes(file.read(2), "big")
        if length < 2:
            return False
        file.seek(length - 2, 1)
        in_scan = marker == 0xda
        saw_scan = saw_scan or in_scan


def has_format(path, file_format):
    if path.suffix.lower() not in FORMATS[file_format]:
        return False
    with path.open("rb") as file:
        try:
            if file_format == "JPEG":
                if not valid_jpeg_stream(file):
                    return False
                file.seek(0)
                with Image.open(file, formats=["JPEG"]) as image:
                    image.verify()
                file.seek(0)
                turbojpeg.decompress(file.read(), raise_on_warnings=True)
            else:
                if not valid_png_stream(file):
                    return False
                file.seek(0)
                with Image.open(file, formats=["PNG"]) as image:
                    image.load()
        except (OSError, SyntaxError, ValueError, RuntimeError, zlib.error, Image.DecompressionBombError):
            return False
    return True


def check_delivery(connection, root, code):
    require_order(connection, code)
    rows = connection.execute(
        "SELECT d.code, d.required_format, v.revision, v.file_name, v.sha256 "
        "FROM deliverable d LEFT JOIN artwork_version v ON v.order_code = d.order_code "
        "AND v.deliverable_code = d.code AND v.state = 'approved' "
        "WHERE d.order_code = %s ORDER BY d.code COLLATE \"C\"",
        (code,),
    ).fetchall()
    if not rows:
        raise ValueError("Order has no deliverables")
    issues = []
    files = []
    for item, file_format, revision, file_name, digest in rows:
        if revision is None:
            issues.append((item, "NOT_APPROVED"))
            continue
        try:
            path = artwork_path(root, code, item, file_name)
            if not has_format(path, file_format):
                issues.append((item, "BAD_FORMAT"))
                continue
            with path.open("rb") as file:
                current_digest = hashlib.file_digest(file, "sha256").hexdigest()
        except FileNotFoundError:
            issues.append((item, "MISSING_FILE"))
            continue
        if current_digest != digest:
            issues.append((item, "CHANGED_FILE"))
            continue
        files.append((item, revision, f"{code}/{item}/{file_name}", digest))
    return issues, files


def parse_args():
    parser = argparse.ArgumentParser(description="Art studio order workflow")
    commands = parser.add_subparsers(dest="command", required=True)
    parameters = {
        "init": (),
        "prepare": ("root", "order", "client", "title", "brief"),
        "add-version": ("root", "order", "item", "revision", "file"),
        "approve-version": ("order", "item", "revision"),
        "check-delivery": ("root", "order"),
    }
    for name, names in parameters.items():
        command = commands.add_parser(name)
        for argument in names:
            command.add_argument(
                argument, type=Path if argument in {"root", "brief"} else str
            )
    args = sys.argv[1:]
    if args[:1] == ["init"] and len(args) > 1:
        parser.error("init accepts no arguments")
    if len(args) > 1 and args[0] in parameters and args[1] != "--":
        args.insert(1, "--")
    return parser.parse_args(args)


def main():
    try:
        args = parse_args()
    except SystemExit as stop:
        return 0 if stop.code == 0 else 1
    try:
        with closing(connect()) as connection:
            if args.command == "init":
                connection.execute(SCHEMA.read_text(encoding="utf-8"))
                print("INITIALIZED")
            elif args.command == "prepare":
                count = prepare(connection, args.root, args.order, args.client, args.title, args.brief)
                print(f"PREPARED\t{args.order}\t{count}")
            elif args.command == "add-version":
                add_version(connection, args.root, args.order, args.item, version_number(args.revision), args.file)
                print(f"RECORDED\t{args.item}\t{args.revision}")
            elif args.command == "approve-version":
                approve_version(connection, args.order, args.item, version_number(args.revision))
                print(f"APPROVED\t{args.item}\t{args.revision}")
            else:
                issues, files = check_delivery(connection, args.root, args.order)
                if issues:
                    for item, problem in issues:
                        print(f"BLOCKED\t{item}\t{problem}")
                    return 2
                print(f"READY\t{args.order}\t{len(files)}")
                for item, revision, relative, digest in files:
                    print(f"FILE\t{item}\t{revision}\t{relative}\t{digest}")
    except (OSError, ValueError, psycopg.Error) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
