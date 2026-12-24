"""Prepare immutable pilot binaries and test both installers on Windows."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare():
    # Only the verified 7.4 pilot pair, never a floating branch or latest build.
    for arch, aid, expected in (
        ("x64", 17773665775, "cd6735237a4cac035fcca28382ffed6a83ebd5117182bbfd80738046ac80edfc"),
        ("x86", 17773129876, "74b7f0482679faf056934044a511fe943c32dce781767c6f9d9d72b526ffb4a4"),
    ):
        dest = Path("dist") / arch
        dest.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as td:
            outer = Path(td) / "build.zip"
            with outer.open("wb") as stream:
                subprocess.run(["gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/artifacts/{aid}/zip"],
                               stdout=stream, check=True)
            if digest(outer) != expected:
                raise RuntimeError("Unexpected build digest for " + arch)
            name = f"Poryadok-7.4.0-Windows-{arch}-UNSIGNED-PILOT"
            with zipfile.ZipFile(outer) as archive:
                inner = Path(td) / "pilot.zip"
                inner.write_bytes(archive.read(name + ".zip"))
            with zipfile.ZipFile(inner) as pilot:
                for folder, role in (("1_Server", "Server"), ("2_Client", "Client")):
                    exe = f"Poryadok{role}.exe"
                    (dest / exe).write_bytes(pilot.read(f"{name}/{folder}/{arch}/{exe}"))


def run_setup(exe, *args):
    subprocess.run([str(exe), "/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES", *args],
                   check=True, timeout=100)


def verify():
    with tempfile.TemporaryDirectory(prefix="setup-test-") as tmp:
        root = Path(tmp)
        smoke = root / "installed"
        smoke.mkdir()
        for role, config, key in (("Server","server_config.json","host"), ("Client","widget_config.json","server_url")):
            setup = Path(f"dist/setup/Poryadok{role}Setup-7.4.0.exe").resolve()
            target = root / ("Проверка " + role)
            exe = target / ("Poryadok" + role + ".exe")
            args = ["/DIR=" + str(target), "/TASKS=desktopicon,!autostart"]
            run_setup(setup, *args)
            assert digest(exe) == digest(Path("dist/x64") / exe.name)
            shutil.copy2(exe, smoke / exe.name)
            cfg = target / config
            data = json.loads(cfg.read_text(encoding="utf-8-sig"))
            assert data[key] == ("127.0.0.1" if role == "Server" else "http://127.0.0.1:8000")
            data["test_marker"] = 42
            cfg.write_text(json.dumps(data), encoding="utf-8")
            fixture = target / ("server_tasks.db" if role == "Server" else "tasks_cache.json")
            fixture.write_bytes(b"synthetic-data-marker")
            before = (digest(cfg), digest(fixture))
            run_setup(setup, *args)
            assert before == (digest(cfg), digest(fixture))
            assert digest(exe) == digest(Path("dist/x64") / exe.name)
            run_setup(target / "unins000.exe")
            assert not exe.exists()
            assert before == (digest(cfg), digest(fixture))
            print(role, "install / reinstall / uninstall / preservation OK", digest(setup))
        shutil.copy2("widget.ico", smoke)
        subprocess.run([sys.executable, "-B", "smoke_release.py", str(smoke), "x64"], check=True, timeout=190)


if __name__ == "__main__":
    {"prepare": prepare, "verify": verify}[sys.argv[1]]()
