"""TLS, browser cookie auth/CSRF, and desktop transport regressions."""
import json
import os
import shutil
import ssl
import subprocess
import tempfile
import threading
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from unittest.mock import patch

import server
import widget_client as client


class TransportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = os.path.join(self.tmp.name, 'test.db')

    def start_server(self, certfile='', keyfile=''):
        httpd, _, _ = server.create_server(host='127.0.0.1', port=0,
            db_path=self.db_path, legacy_json_path=None, admin_password='FixturePassword123!',
            tls_certfile=certfile, tls_keyfile=keyfile)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        scheme = 'https' if certfile else 'http'
        self.base = f'{scheme}://127.0.0.1:{httpd.server_address[1]}'

    def request(self, method, path, headers=None, body=None, context=None):
        hdrs = dict(headers or {})
        if body is not None:
            hdrs['Content-Type'] = 'application/json'
        req = Request(self.base + path, method=method, headers=hdrs,
                      data=json.dumps(body).encode() if body is not None else None)
        try:
            with urlopen(req, timeout=5, context=context) as resp:
                return resp.status, resp.headers, json.loads(resp.read())
        except HTTPError as err:
            with err:
                return err.code, err.headers, json.loads(err.read())

    def login(self, web=False, remember=False, context=None):
        return self.request('POST', '/api/login', {'X-Poryadok-Web': '1'} if web else {},
            {'login': 'admin', 'password': 'FixturePassword123!', 'remember': remember}, context)

    def test_insecure_network_bind_rejected_before_db_created(self):
        with self.assertRaises(ValueError):
            server.create_server(host='0.0.0.0', port=0, db_path=self.db_path)
        self.assertFalse(os.path.exists(self.db_path))
        with self.assertRaises(ValueError):
            server.create_server(host='127.0.0.1', port=0, db_path=self.db_path, tls_certfile='bad.pem')

    def test_cookie_and_csrf_and_no_query_token(self):
        self.start_server()
        status, headers, response = self.login(web=True, remember=True)
        self.assertEqual(status, 200)
        self.assertNotIn('token', response)
        cookie = headers['Set-Cookie']
        self.assertIn('HttpOnly', cookie)
        self.assertIn('SameSite=Strict', cookie)
        self.assertIn('Max-Age=2592000', cookie)
        cookie = cookie.split(';', 1)[0]
        auth = {'Cookie': cookie, 'X-Poryadok-Web': '1', 'Origin': self.base,
                'X-Poryadok-User': str(response['user']['id'])}
        self.assertEqual(self.request('GET', '/api/me', {'Cookie': cookie})[0], 200)
        with urlopen(Request(self.base + '/api/events?only_mine=false', headers={'Cookie': cookie}), timeout=5) as sse:
            self.assertEqual(sse.status, 200)
            self.assertTrue(sse.readline().startswith(b'data:'))
        self.assertEqual(self.request('POST', '/api/logout', {'Cookie': cookie})[0], 401)
        forged = dict(auth, Origin='https://other.invalid')
        self.assertEqual(self.request('POST', '/api/logout', forged)[0], 401)
        old_tab = dict(auth, **{'X-Poryadok-User': '99999'})
        self.assertEqual(self.request('GET', '/api/me', old_tab)[0], 401)
        self.assertEqual(self.request('POST', '/api/logout', old_tab)[0], 401)
        self.assertEqual(self.request('POST', '/api/logout', {'Cookie': cookie, 'X-Poryadok-Web': '1'})[0], 401)
        # Cookie was not revoked by invalid cross-origin or stale-tab requests.
        self.assertEqual(self.request('GET', '/api/me', {'Cookie': cookie})[0], 200)
        status, _, desktop = self.login()
        self.assertEqual(status, 200)
        token = desktop['token']
        self.assertEqual(self.request('GET', '/api/me?token=' + token)[0], 401)
        self.assertEqual(self.request('GET', '/api/me', {'Authorization': 'Bearer ' + token})[0], 200)
        status, headers, _ = self.request('POST', '/api/logout', auth)
        self.assertEqual(status, 200)
        self.assertIn('Max-Age=0', headers['Set-Cookie'])
        self.assertEqual(self.request('GET', '/api/me', {'Cookie': cookie})[0], 401)

    def test_desktop_rejects_plaintext_lan(self):
        for url in ('http://192.168.1.1:8000/api/me', 'http://example.org/api/me',
                    'https://user:pass@example.org/path', 'file:///etc/hosts'):
            with self.assertRaises(URLError):
                client.http_request('GET', url, {'Authorization': 'Bearer synthetic'}, timeout=1)

    def test_desktop_session_never_persisted(self):
        config = os.path.join(self.tmp.name, 'legacy.json')
        with open(config, 'w', encoding='utf-8') as f:
            json.dump({'session_token': 'legacy_secret', 'user_login': 'testuser', 'theme': 'dark'}, f)
        with patch.object(client, 'CONFIG_FILE', config):
            cfg = client.load_config()
            self.assertEqual(cfg['session_token'], '')
            self.assertEqual(cfg['theme'], 'dark')
            with open(config, encoding='utf-8') as f:
                self.assertNotIn('session_token', json.load(f))
            cfg['session_token'] = 'new_secret'
            client.save_config(cfg)
            with open(config, encoding='utf-8') as f:
                saved = json.load(f)
            self.assertEqual(saved['user_login'], 'testuser')
            self.assertNotIn('session_token', saved)

    @unittest.skipUnless(shutil.which('openssl'), 'openssl is required for generating ephemeral TLS fixture')
    def test_tls_trust_hostname_and_secure_cookie(self):
        cert = os.path.join(self.tmp.name, 'poryadok_ca.pem')
        key = os.path.join(self.tmp.name, 'key.pem')
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                        '-keyout', key, '-out', cert, '-days', '1', '-subj', '/CN=unrelated.invalid',
                        '-addext', 'subjectAltName=IP:127.0.0.1'], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.start_server(cert, key)
        context = ssl.create_default_context(cafile=cert)
        status, headers, response = self.login(web=True, context=context)
        self.assertEqual(status, 200)
        self.assertNotIn('token', response)
        self.assertTrue(headers['Set-Cookie'].startswith('__Host-poryadok_session='))
        self.assertIn('Secure', headers['Set-Cookie'])
        with patch.object(client, 'BASE_DIR', self.tmp.name):
            status, response = client.http_request('POST', self.base + '/api/login', {},
                json_body={'login': 'admin', 'password': 'FixturePassword123!'}, timeout=5)
            self.assertEqual(status, 200)
            self.assertIn('token', response)
            with self.assertRaises(URLError):
                client.http_request('GET', self.base.replace('127.0.0.1', 'localhost') + '/api/me', {}, timeout=5)
        with patch.object(client, 'BASE_DIR', os.path.join(self.tmp.name, 'no-ca')):
            with self.assertRaises(URLError):
                client.http_request('GET', self.base + '/api/me', {}, timeout=5)


if __name__ == '__main__':
    unittest.main()
