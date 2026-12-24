"""Regression for Russian startup/log output with a legacy redirected code page."""
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import server
import smoke_release


class ServerConsoleEncodingTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        source = Path(server.__file__).resolve().parent
        for name in ("server.py", "storage.py", "web_ui.py", "web_app.py", "web_styles.py", "update_security.py"):
            shutil.copy2(source / name, self.work / name)
        self.env = dict(os.environ, TASKWIDGET_ADMIN_PASSWORD="SyntheticConsoleTest-Aa1!",
                        PYTHONIOENCODING="cp1252:strict", PYTHONUTF8="0",
                        PYTHONUNBUFFERED="1")

    def config(self, host, port):
        (self.work / "server_config.json").write_text(json.dumps({
            "host": host, "port": port, "tls_certfile": "", "tls_keyfile": "",
        }), encoding="utf-8")

    def command(self):
        return [sys.executable, "-B", str(self.work / "server.py")]

    def test_real_source_server_with_legacy_redirected_encoding(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.config("127.0.0.1", port)
        with (self.work / "startup.log").open("wb") as stream:
            proc = subprocess.Popen(self.command(), cwd=self.work, env=self.env,
                                    stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT)
            try:
                def ready():
                    if proc.poll() is not None:
                        self.fail(f"Source server exited during redirected startup: {proc.returncode}")
                    try:
                        status, body = smoke_release.request(f"http://127.0.0.1:{port}", "/")
                        return status == 200 and b"theme.js" in body
                    except OSError:
                        return False
                smoke_release.wait_for(ready, 15, "Source server did not start.")
                self.assertTrue(smoke_release.exercise_server_api(
                    f"http://127.0.0.1:{port}", self.env["TASKWIDGET_ADMIN_PASSWORD"]))
            finally:
                # The process and database are disposable, unique to this test.
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=10)
        output = (self.work / "startup.log").read_text(encoding="utf-8")
        self.assertIn("Сервер «Порядок» запущен", output)
        self.assertNotIn("UnicodeEncodeError", output)

    def test_startup_error_is_utf8_and_noninteractive_exit(self):
        self.config("0.0.0.0", 0)  # TLS is required for LAN; fail before database creation.
        proc = subprocess.run(self.command(), cwd=self.work, env=self.env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15)
        self.assertNotEqual(proc.returncode, 0)
        output = proc.stdout.decode("utf-8")
        self.assertIn("ОШИБКА ЗАПУСКА СЕРВЕРА", output)
        self.assertIn("TLS", output)
        self.assertNotIn("UnicodeEncodeError", output)

    def test_interactive_encoding_is_preserved(self):
        class Console(io.TextIOWrapper):
            def isatty(self):
                return True
        with Console(io.BytesIO(), encoding="cp1252", errors="strict") as interactive, \
             io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict") as redirected:
            with patch("sys.stdout", interactive), patch("sys.stderr", redirected):
                server.configure_console_output()
            self.assertEqual(interactive.encoding, "cp1252")
            self.assertEqual(interactive.errors, "backslashreplace")
            self.assertEqual(redirected.encoding, "utf-8")
            self.assertEqual(redirected.errors, "backslashreplace")


if __name__ == "__main__":
    unittest.main()
