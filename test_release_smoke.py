"""Contract check for the frozen release smoke helper against real source server.

This test uses the same HTTP requests as the actual Windows EXE smoke gate.
It does not replace the real frozen application test.
"""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from io import StringIO

import server
import smoke_release


class ReleaseSmokeContractTest(unittest.TestCase):
    def test_api_round_trip(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            secret = "SyntheticTestOnly-password"
            httpd, _, _ = server.create_server("127.0.0.1", 0, str(folder / "test.db"),
                                               admin_password=secret)
            thread = threading.Thread(target=httpd.serve_forever)
            thread.start()
            try:
                base = "http://127.0.0.1:" + str(httpd.server_address[1])
                task_id = smoke_release.exercise_server_api(base, secret)
                self.assertTrue(task_id)
            finally:
                httpd.shutdown()
                httpd.server_close()
                thread.join(5)
                self.assertFalse(thread.is_alive())

    def test_diagnostics_omit_credentials(self):
        with tempfile.TemporaryDirectory() as work:
            log = Path(work) / "smoke.log"
            log.write_text("status 200\nPassword: NeverPrint\nBearer ABC123\n"
                           "token=abc\nSmokeOnly-Aa1!test\ntraceback detail\n")
            output = StringIO()
            with patch("sys.stdout", output):
                smoke_release.print_safe_diagnostic(log)
            text = output.getvalue()
            self.assertIn("status 200", text)
            self.assertIn("traceback detail", text)
            for value in ("NeverPrint", "ABC123", "token=abc", "SmokeOnly"):
                self.assertNotIn(value, text)


if __name__ == "__main__":
    unittest.main()
