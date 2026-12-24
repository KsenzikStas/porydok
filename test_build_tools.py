import struct
import tempfile
import unittest
from pathlib import Path

from check_pe import verify_pe


class PEBuildCheckTest(unittest.TestCase):
    def test_correct_and_wrong_architecture(self):
        for arch, machine, magic, other in (
            ("x86", 0x14C, 0x10B, "x64"),
            ("x64", 0x8664, 0x20B, "x86"),
        ):
            with self.subTest(arch=arch), tempfile.TemporaryDirectory() as td:
                path = Path(td) / "sample.exe"
                data = bytearray(256)
                data[:2] = b"MZ"
                struct.pack_into("<I", data, 0x3C, 0x40)
                data[0x40:0x44] = b"PE\0\0"
                struct.pack_into("<H", data, 0x44, machine)
                struct.pack_into("<H", data, 0x40 + 24, magic)
                path.write_bytes(data)
                verify_pe(path, arch)
                with self.assertRaises(ValueError):
                    verify_pe(path, other)
                data[:2] = b"XX"
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    verify_pe(path, arch)
