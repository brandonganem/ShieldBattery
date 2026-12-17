"""Read Windows game installations without starting Wine or loading their executables."""

from __future__ import annotations

import os
import struct
import sys
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import BinaryIO, Iterator, Optional


MIN_STARCRAFT_BUILD = 11026
GAME_FILES = ("x86/StarCraft.exe", "x86/ClientSdk.dll", "x86_64/StarCraft.exe")
PROGRAM_FILES = ("Program Files (x86)", "Program Files")
PRODUCT_DB = Path("ProgramData/Battle.net/Agent/product.db")
MAX_DATABASE_SIZE = 16 * 1024 * 1024
FileVersion = tuple[int, int, int, int]


def wine_path(root: Path, relative: Path) -> Optional[Path]:
    """Resolve a path component by component; don't guess between case collisions."""
    if relative.is_absolute() or ".." in relative.parts:
        return None
    try:
        for part in relative.parts:
            matches = [p for p in root.iterdir() if p.name.casefold() == part.casefold()]
            if not matches:
                return None
            if len(matches) > 1:
                raise OSError("ambiguous filename")
            root = matches[0]
        return root
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        reason = error.strerror or str(error) or type(error).__name__
        print(f"Cannot inspect {relative.name}: {reason}", file=sys.stderr)
        return None


def wine_file(root: Path, relative: Path) -> Optional[Path]:
    path = wine_path(root, relative)
    try:
        if path and path.is_file() and os.access(path, os.R_OK):
            return path
    except OSError:
        pass
    return None


def _pe_version(file: BinaryIO) -> FileVersion:
    def read(offset: int, size: int) -> bytes:
        file.seek(offset)
        data = file.read(size)
        if len(data) != size:
            raise ValueError("short PE read")
        return data

    dos = read(0, 64)
    if dos[:2] != b"MZ":
        raise ValueError("missing DOS header")
    pe = struct.unpack_from("<I", dos, 0x3C)[0]
    signature, count, size = struct.unpack("<4s2xH12xH2x", read(pe, 24))
    if signature != b"PE\0\0":
        raise ValueError("invalid PE signature")
    optional = read(pe + 24, size)
    magic = struct.unpack_from("<H", optional)[0]
    directories = {0x10B: 96, 0x20B: 112}.get(magic)
    if not directories or struct.unpack_from("<I", optional, directories - 4)[0] <= 2:
        raise ValueError("missing PE data directories")
    resource_rva = struct.unpack_from("<I", optional, directories + 2 * 8)[0]
    if not resource_rva:
        raise ValueError("missing resource directory")

    table = read(pe + 24 + size, count * 40)

    def map_rva(rva: int) -> tuple[int, int]:
        for virtual_size, address, raw_size, offset in struct.iter_unpack("<8x4I16x", table):
            delta = rva - address
            if 0 <= delta < max(virtual_size, raw_size) and delta < raw_size:
                return offset + delta, raw_size - delta
        raise ValueError("unmapped resource")

    # Tree offsets are relative to the resource root; the leaf contains a separate RVA.
    root, available = map_rva(resource_rva)

    def resource(offset: int, length: int) -> bytes:
        if offset + length > available:
            raise ValueError("resource outside section")
        return read(root + offset, length)

    subdirectory = 0x80000000

    def entry(offset: int, wanted: Optional[int] = None) -> int:
        names, ids = struct.unpack("<HH", resource(offset + 12, 4))
        entries = resource(offset + 16, (names + ids) * 8)
        for name, value in struct.iter_unpack("<II", entries):
            if wanted is None or name == wanted:
                return value
        raise ValueError("missing resource entry")

    directory = 0
    for wanted in (16, None):  # RT_VERSION, then the first name
        value = entry(directory, wanted)
        if not value & subdirectory:
            raise ValueError("expected resource directory")
        directory = value & ~subdirectory
    language = entry(directory)
    if language & subdirectory:
        raise ValueError("expected resource data")
    rva, length = struct.unpack("<II", resource(language, 8))
    offset, remaining = map_rva(rva)
    # VS_VERSIONINFO.wLength is a WORD. Never allocate an untrusted DWORD-sized buffer.
    if length > remaining or length > 65536:
        raise ValueError("invalid version resource length")
    info = read(offset, length)
    for i in range(0, len(info) - 15, 4):
        if struct.unpack_from("<I", info, i)[0] == 0xFEEF04BD:
            high, low = struct.unpack_from("<II", info, i + 8)
            return high >> 16, high & 0xFFFF, low >> 16, low & 0xFFFF
    raise ValueError("missing VS_FIXEDFILEINFO")


def read_file_version(path: Path) -> Optional[FileVersion]:
    try:
        with path.open("rb") as file:
            return _pe_version(file)
    except (OSError, ValueError, struct.error, OverflowError):
        return None


def _fields(data: bytes) -> Iterator[tuple[int, bytes]]:
    """Yield length-delimited protobuf fields, skipping scalar fields."""
    pos = 0

    def varint() -> int:
        nonlocal pos
        result = 0
        for shift in range(0, 64, 7):
            if pos >= len(data) or (shift == 63 and data[pos] > 1):
                raise ValueError("invalid varint")
            byte = data[pos]
            pos += 1
            result |= (byte & 0x7F) << shift
            if byte < 128:
                return result
        raise ValueError("oversized varint")

    while pos < len(data):
        number, wire = divmod(varint(), 8)
        if not 0 < number < (1 << 29):
            raise ValueError("invalid field number")
        if wire == 0:
            varint()
            continue
        if wire == 2:
            size = varint()
        elif wire in (1, 5):
            size = 8 if wire == 1 else 4
        else:
            raise ValueError("unsupported wire type")
        if size > len(data) - pos:
            raise ValueError("truncated field")
        if wire == 2:
            yield number, data[pos:pos + size]
        pos += size


def parse_product_db(data: bytes) -> Optional[str]:
    try:
        for field, install in _fields(data):
            if field != 1:
                continue
            product = {k: v for k, v in _fields(install) if k in (1, 2, 3)}
            if product.get(1) == b"s1" or product.get(2) == b"s1":
                for key, value in _fields(product.get(3, b"")):
                    if key == 1 and value and b"\0" not in value:
                        return value.decode("utf-8")
    except ValueError:
        pass
    return None


def product_install(drive: Path) -> Optional[Path]:
    db = wine_file(drive, PRODUCT_DB)
    if not db:
        return None
    try:
        with db.open("rb") as file:
            data = file.read(MAX_DATABASE_SIZE + 1)
    except OSError:
        return None
    if len(data) > MAX_DATABASE_SIZE:
        return None
    path = PureWindowsPath(parse_product_db(data) or "")
    root = {"C:": drive, "Z:": Path("/")}.get(path.drive.upper())
    if not root or not path.is_absolute():
        return None
    return wine_path(root, Path(*path.parts[1:]))


@dataclass
class Game:
    path: Optional[Path]
    source: str
    missing: list[str]
    versions: dict[str, Optional[FileVersion]]


def find_game(drive: Optional[Path], custom: Optional[Path], source: str) -> Game:
    def candidates() -> Iterator[tuple[Optional[Path], str]]:
        if custom:
            yield custom, source
            return
        if not drive:
            return
        yield product_install(drive), "product.db"
        for folder in PROGRAM_FILES:
            yield wine_path(drive, Path(folder, "StarCraft")), folder

    best = Game(None, "not found", list(GAME_FILES), {})
    for path, origin in candidates():
        if not path:
            continue
        files = {name: wine_file(path, Path(name)) for name in GAME_FILES}
        missing = [name for name, file in files.items() if not file]
        if best.path and len(missing) >= len(best.missing):
            continue
        versions = {
            name.split("/")[0]: read_file_version(file) if file else None
            for name, file in files.items() if name.endswith(".exe")
        }
        best = Game(path, origin, missing, versions)
        if not missing:
            break
    return best
