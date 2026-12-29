"""Prepare immutable pilot binaries and test both installers on Windows."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare():
    # Only the verified 7.4 pilot pair, never a floating branch or latest build.
    for arch, aid, expected in (
        ("x64", 18122033785, "771da98798ac2a45ccc891595ec637dec388edc81911a8a166639266d7a5f2aa"),
        ("x86", 18122711947, "7b37ff44fd6f979db8b5a30170cdb6b1fd610d443474268f3afc87ab9432f8bb"),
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
            setup = Path(f"dist/setup/Poryadok{role}Setup-7.4.0-r4.exe").resolve()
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
            for _ in range(100):
                if not list(target.glob("unins*.exe")):
                    break
                time.sleep(.1)
            assert not exe.exists()
            assert before == (digest(cfg), digest(fixture))
            for keep_extra in (False, True):
                run_setup(setup, *args)
                fixture.write_bytes(b"synthetic-data-marker")
                names = (["server_tasks.db-wal","server_tasks.db-shm","server_tasks.db-journal",
                          "server_tasks.json","initial_admin_password.txt","server_uploads/Отчёт_f01abc.pdf",
                          "server_uploads/Отчёт_0f8fad5b-d9cb-469f-a165-70867728950e.pdf",
                          "client_updates/manifest.json","client_updates/PoryadokClient_x64_" + "a"*64 + ".exe",
                          "server_backups/pre_plan_replace_1234abcd.zip"]
                         if role == "Server" else ["tasks_cache.json.tmp","widget_config.json.tmp","client_error.log"])
                names.extend(exe.name + suffix for suffix in (".previous",".old",".new"))
                for name in names:
                    path = target / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(b"test")
                extras = ["my-report.txt", "private.pem"]
                if role == "Server":
                    extras.extend(["server_uploads/notes.txt", "server_backups/manual.zip"])
                if keep_extra:
                    for name in extras:
                        (target / name).write_bytes(b"keep")
                (uninstaller,) = list(target.glob("unins*.exe"))
                run_setup(uninstaller, "/PURGE=" + role + "-DELETE-DATA")
                for _ in range(120):
                    if not target.exists() or (keep_extra and not uninstaller.exists()):
                        break
                    time.sleep(.1)
                assert not exe.exists() and not cfg.exists() and not fixture.exists()
                assert not any((target / name).exists() for name in names)
                if keep_extra:
                    assert all((target / name).read_bytes() == b"keep" for name in extras)
                else:
                    assert not target.exists(), list(target.rglob("*"))
            print(role, "full cleanup and unrelated files OK")
            print(role, "install / reinstall / uninstall / preservation OK", digest(setup))
        shutil.copy2("widget.ico", smoke)
        subprocess.run([sys.executable, "-B", "smoke_release.py", str(smoke), "x64"], check=True, timeout=190)


if __name__ == "__main__":
    {"prepare": prepare, "verify": verify}[sys.argv[1]]()
