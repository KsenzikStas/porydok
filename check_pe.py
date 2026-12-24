"""Check both Windows build outputs are PE binaries for the requested architecture."""
import struct
import sys
from pathlib import Path

MACHINE = {"x86": (0x14C, 0x10B), "x64": (0x8664, 0x20B)}


def verify_pe(path, architecture):
    with path.open("rb") as stream:
        if stream.read(2) != b"MZ":
            raise ValueError(f"{path}: missing DOS signature")
        stream.seek(0x3C)
        offset, = struct.unpack("<I", stream.read(4))
        stream.seek(offset)
        if stream.read(4) != b"PE\0\0":
            raise ValueError(f"{path}: missing PE signature")
        machine, = struct.unpack("<H", stream.read(2))
        stream.seek(offset + 24)
        magic, = struct.unpack("<H", stream.read(2))
        if (machine, magic) != MACHINE[architecture]:
            raise ValueError(f"{path}: unexpected machine or optional header")
    print(f"{path}: {architecture} OK")


if __name__ == "__main__":
    directory, arch = Path(sys.argv[1]), sys.argv[2]
    for name in ("PoryadokServer.exe", "PoryadokClient.exe"):
        verify_pe(directory / name, arch)
