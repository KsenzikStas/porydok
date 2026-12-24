"""Regression tests for the allowlisted package; fixtures are not real EXEs."""
from pathlib import Path
import tempfile
import struct
import unittest
import zipfile

from package_release import VERSION, DOCS, package_release, sha256


def fake_pe(path, architecture):
    # Synthetic PE header + padding, only in a temporary directory.
    data = bytearray(1024 * 1024)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 0x3c, 0x80)
    data[0x80:0x84] = b"PE\0\0"
    machine, magic = (0x14C, 0x10B) if architecture == "x86" else (0x8664, 0x20B)
    struct.pack_into("<H", data, 0x84, machine)
    struct.pack_into("<H", data, 0x80 + 24, magic)
    path.write_bytes(data)


class ReleasePackageTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.source = base / "source"
        self.built = base / "built"
        self.out = base / "out"
        self.source.mkdir()
        self.built.mkdir()
        for source in DOCS + ("sign_update.py", "update_security.py"):
            (self.source / source).write_text("Synthetic fixture only", encoding="utf-8")
        for role in ("server", "client"):
            for action in ("install", "start", "uninstall"):
                (self.source / f"{action}_{role}.bat").write_bytes(b"synthetic fixture")
        for file in ("server_config.example.json", "widget_config.example.json"):
            (self.source / file).write_text("{}", encoding="utf-8")
        (self.built / "widget.ico").write_bytes(b"synthetic icon")
        # A nearby runtime file or secret must NEVER be included.
        (self.built / "server_tasks.db").write_bytes(b"synthetic private data")
        (self.source / "release-private.pem").write_bytes(b"synthetic private key")
        (self.source / "widget_config.json").write_bytes(b"synthetic config")

    def build(self, architecture):
        for role in ("Server", "Client"):
            fake_pe(self.built / f"Poryadok{role}.exe", architecture)

    def test_exact_allowlist_and_hashes_both_architectures(self):
        for arch in ("x86", "x64"):
            with self.subTest(arch=arch):
                self.build(arch)
                archive, checksum = package_release(self.built, arch, self.out, self.source)
                name = f"Poryadok-{VERSION}-Windows-{arch}-UNSIGNED-PILOT"
                self.assertEqual(archive.name, name + ".zip")
                self.assertEqual(checksum.read_text().split()[0], sha256(archive.read_bytes()))
                prefix = name + "/"
                expected = set(DOCS)
                for section, role in (("1_Server", "server"), ("2_Client", "client")):
                    root = f"{section}/{arch}/"
                    expected.update(root + file for file in (
                        f"Poryadok{role.title()}.exe", "widget.ico",
                        f"install_{role}.bat", f"start_{role}.bat", f"uninstall_{role}.bat",
                        "server_config.example.json" if role == "server" else "widget_config.example.json",
                    ))
                expected.update(("Signing_Station/sign_update.py", "Signing_Station/update_security.py"))
                with zipfile.ZipFile(archive) as zf:
                    self.assertIsNone(zf.testzip())
                    self.assertEqual(set(zf.namelist()), {prefix + p for p in expected | {"SHA256SUMS.txt"}})
                    manifest = dict((path, digest) for digest, path in (
                        line.split("  ", 1) for line in zf.read(prefix + "SHA256SUMS.txt").decode().splitlines()
                    ))
                    self.assertEqual(set(manifest), expected)
                    for path, digest in manifest.items():
                        self.assertEqual(digest, sha256(zf.read(prefix + path)))
                with self.assertRaises(FileExistsError):
                    package_release(self.built, arch, self.out, self.source)

    def test_wrong_architecture_and_incomplete_build_refused(self):
        self.build("x86")
        with self.assertRaises(ValueError):
            package_release(self.built, "x64", self.out, self.source)
        self.assertFalse(self.out.exists())
        (self.built / "PoryadokClient.exe").unlink()
        with self.assertRaises(FileNotFoundError):
            package_release(self.built, "x86", self.out, self.source)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
