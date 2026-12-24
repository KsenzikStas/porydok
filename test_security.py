"""Security regression tests, entirely local with temporary synthetic data."""
import datetime
from contextlib import closing
import io
import json
import os
import sqlite3
import tempfile
import threading
import unittest
import zipfile
from unittest.mock import patch
from urllib.request import Request, urlopen

import server
import storage
from test_server import _api


class SecurityRegressionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, 'test.db')
        self.httpd, _, _ = server.create_server('127.0.0.1', 0, self.db, None, 'fixture-password')
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.base = 'http://127.0.0.1:%s' % self.httpd.server_address[1]
        self.store = self.httpd.store
        self.admin_token, self.admin = self.store.authenticate('admin', 'fixture-password')
        self.leader = self.store.create_user('leader', 'fixture-leader', 'Leader', 'unit_head', 1)
        self.leader_token, _ = self.store.authenticate('leader', 'fixture-leader')
        self.employee = self.store.create_user('employee', 'fixture-employee', 'Employee', 'employee', 1)
        self.employee_token, _ = self.store.authenticate('employee', 'fixture-employee')

    def test_hash_expiry_and_password_change_revocation(self):
        with closing(sqlite3.connect(self.db)) as c, c:
            tokens = [r[0] for r in c.execute('SELECT token FROM sessions')]
            self.assertNotIn(self.employee_token, tokens)
            self.assertIn(self.store._session_hash(self.employee_token), tokens)
            old = (datetime.datetime.now() - datetime.timedelta(hours=2)).strftime('%Y-%m-%d %H:%M:%S')
            c.execute('UPDATE sessions SET last_seen_at=? WHERE token=?', (old, self.store._session_hash(self.employee_token)))
        self.assertIsNone(self.store.get_user_by_token(self.employee_token))
        token, _ = self.store.authenticate('employee', 'fixture-employee', remember=True)
        self.assertIsNotNone(self.store.get_user_by_token(token))
        with closing(sqlite3.connect(self.db)) as c, c:
            old = (datetime.datetime.now() - datetime.timedelta(days=31)).strftime('%Y-%m-%d %H:%M:%S')
            c.execute('UPDATE sessions SET created_at=? WHERE token=?', (old, self.store._session_hash(token)))
        self.assertIsNone(self.store.get_user_by_token(token))
        self.employee_token, _ = self.store.authenticate('employee', 'fixture-employee')
        code, _ = _api(self.base, 'PATCH', '/api/users/%s' % self.employee['id'], self.admin_token, {'password': 'fixture-new'})
        self.assertEqual(code, 200)
        self.assertIsNone(self.store.get_user_by_token(self.employee_token))
        self.assertIsNotNone(self.store.authenticate('employee', 'fixture-new'))

    def test_privileged_user_management(self):
        for role in ('admin', 'unit_head'):
            code, _ = _api(self.base, 'POST', '/api/users', self.leader_token,
                           {'login': 'blocked', 'password': 'fixture', 'role': role})
            self.assertEqual(code, 403)
        for body in ({'password': 'fixture-new'}, {'role': 'employee'}, {'is_active': False}):
            code, _ = _api(self.base, 'PATCH', '/api/users/%s' % self.admin['id'], self.leader_token, body)
            self.assertEqual(code, 403)
        code, _ = _api(self.base, 'DELETE', '/api/users/%s' % self.admin['id'], self.leader_token)
        self.assertEqual(code, 403)
        code, _ = _api(self.base, 'PATCH', '/api/users/%s' % self.employee['id'], self.leader_token, {'role': 'admin'})
        self.assertEqual(code, 403)
        code, _ = _api(self.base, 'PATCH', '/api/users/%s' % self.employee['id'], self.leader_token, {'full_name': 'Updated'})
        self.assertEqual(code, 200)
        code, _ = _api(self.base, 'PATCH', '/api/users/%s' % self.admin['id'], self.admin_token, {'is_active': False})
        self.assertEqual(code, 400)

    def test_login_rate_limit(self):
        with patch.object(server, 'LOGIN_ACCOUNT_LIMIT', 3):
            for _ in range(3):
                self.assertEqual(_api(self.base, 'POST', '/api/login', body={'login':'employee','password':'wrong'})[0], 401)
            self.assertEqual(_api(self.base, 'POST', '/api/login', body={'login':'employee','password':'fixture-employee'})[0], 429)
            self.assertEqual(_api(self.base, 'POST', '/api/login', body={'login':'leader','password':'fixture-leader'})[0], 200)

    def test_docx_expansion_bound(self):
        doc = io.BytesIO()
        with zipfile.ZipFile(doc, 'w', compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr('word/document.xml', 'x' * 1025)
        with patch.object(server, 'MAX_DOCX_XML_BYTES', 1024):
            with self.assertRaises(ValueError):
                server.parse_docx_document(doc.getvalue())

    def test_sse_revocation(self):
        req = Request(self.base + '/api/events', headers={'Authorization': 'Bearer ' + self.employee_token})
        with urlopen(req, timeout=5) as response:
            self.assertTrue(response.readline().startswith(b'data: '))
            response.readline()
            self.store.logout(self.employee_token)
            self.httpd.broker.broadcast()
            self.assertEqual(response.readline(), b'')

    def test_web_csp_and_external_theme_script(self):
        with urlopen(self.base, timeout=5) as response:
            self.assertIn("script-src 'self'", response.headers['Content-Security-Policy'])
            html = response.read().decode('utf-8')
            self.assertNotIn('<script>', html)
            self.assertIn('/assets/theme.js', html)
        with urlopen(self.base + '/assets/theme.js', timeout=5) as response:
            self.assertIn(b'tw_theme', response.read())

    def test_backup_omits_sessions(self):
        _, path, _ = self.store.create_backup_zip_file(self.admin)
        try:
            with zipfile.ZipFile(path) as z:
                db_name = next(n for n in z.namelist() if n.endswith('server_tasks.db'))
                dest = os.path.join(self.tmp.name, 'restored.db')
                with open(dest, 'wb') as f:
                    f.write(z.read(db_name))
            with closing(sqlite3.connect(dest)) as conn:
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM sessions').fetchone()[0], 0)
        finally:
            os.remove(path)


if __name__ == '__main__':
    unittest.main()
