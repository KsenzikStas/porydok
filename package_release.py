"""Pack only approved Windows pilot files from an already-built dist/<arch>."""
import argparse
import hashlib
import os
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from check_pe import verify_pe

VERSION = "7.4.0"
ROOT = Path(__file__).resolve().parent
DOCS = (
    "START_HERE.txt", "README.txt", "README_Client.txt", "README_Server.txt",
    "README_Updates.txt", "RELEASE.md", "SECURITY_RELEASE.md", "PERFORMANCE.md",
    "UI_REVIEW.md",
)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def package_release(built_dir, arch, output_dir, source_dir=ROOT):
    if arch not in ("x86", "x64"):
        raise ValueError("Architecture must be x86 or x64.")
    built_dir, output_dir, source_dir = map(Path, (built_dir, output_dir, source_dir))
    name = f"Poryadok-{VERSION}-Windows-{arch}-UNSIGNED-PILOT"
    files = {}

    def add(destination, source):
        source = Path(source)
        if not source.is_file():
            raise FileNotFoundError(f"Required release file is missing: {source}")
        files[str(PurePosixPath(destination))] = source.read_bytes()

    for doc in DOCS:
        add(doc, source_dir / doc)
    for idx, role in (("1_Server", "server"), ("2_Client", "client")):
        target = PurePosixPath(idx) / arch
        exe_name = "Poryadok" + role.title() + ".exe"
        exe = built_dir / exe_name
        verify_pe(exe, arch)
        # One-file PyInstaller bundles are much larger than test DOS/PE headers.
        if exe.stat().st_size < 1024 * 1024:
            raise ValueError(f"{exe}: file is too small to be a PyInstaller one-file application")
        add(target / exe_name, exe)
        add(target / "widget.ico", built_dir / "widget.ico")
        for script in ("install", "start", "uninstall"):
            file = f"{script}_{role}.bat"
            add(target / file, source_dir / file)
        config = "server_config.example.json" if role == "server" else "widget_config.example.json"
        add(target / config, source_dir / config)

    # Signing utilities (only source, never keys) for a separate offline station.
    for file in ("sign_update.py", "update_security.py"):
        add(PurePosixPath("Signing_Station") / file, source_dir / file)
    manifest = "".join(f"{sha256(raw)}  {path}\n" for path, raw in sorted(files.items()))
    files["SHA256SUMS.txt"] = manifest.encode("utf-8")

    output_dir.mkdir(parents=True, exist_ok=True)
    archive = output_dir / (name + ".zip")
    checksum = output_dir / (name + ".zip.sha256")
    if archive.exists() or checksum.exists():
        raise FileExistsError(f"Output already exists: {archive} or {checksum}")
    # Reproducible order/ZIP timestamps; executable bytes and signatures themselves
    # are not claimed reproducible. Build outputs are never taken from runtime dirs.
    fd, temp_name = tempfile.mkstemp(prefix=name + "-", suffix=".tmp", dir=output_dir)
    os.close(fd)
    try:
        with zipfile.ZipFile(temp_name, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for path, raw in sorted(files.items()):
                info = zipfile.ZipInfo(f"{name}/{path}", date_time=(2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.create_system = 0  # Windows-compatible attributes
                zf.writestr(info, raw, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
        with zipfile.ZipFile(temp_name) as zf:
            if zf.testzip() is not None:
                raise ValueError("ZIP CRC verification failed")
            for path, raw in files.items():
                if sha256(zf.read(f"{name}/{path}")) != sha256(raw):
                    raise ValueError(f"ZIP verification failed: {path}")
        digest = hashlib.sha256()
        with open(temp_name, "rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        os.replace(temp_name, archive)
        checksum.write_text(f"{digest.hexdigest()}  {archive.name}\n", encoding="ascii")
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
    return archive, checksum


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arch", required=True, choices=("x86", "x64"))
    parser.add_argument("--built-dir", type=Path)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist" / "release")
    args = parser.parse_args()
    archive, checksum = package_release(args.built_dir or ROOT / "dist" / args.arch,
                                        args.arch, args.output_dir)
    print("Release package (UNSIGNED PILOT):", archive)
    print("Archive SHA-256:", checksum)


if __name__ == "__main__":
    main()
