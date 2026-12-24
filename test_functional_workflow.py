"""Complete user journeys through real HTTP/HTTPS, with no production data."""
import io
import json
import os
import shutil
import sqlite3
import ssl
import subprocess
import tempfile
import threading
import unittest
import zipfile
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPCookieProcessor, HTTPSHandler, ProxyHandler, Request, build_opener
from unittest.mock import patch

import server
import widget_client


PASSWORD = 'SyntheticWorkflowPass123!'


class Actor:
    """Browser protocol uses browser cookie jar and same-origin request headers.

    Desktop protocol uses the application's own network helpers when possible.
    No browser renderer or Tk GUI is simulated by this helper.
    """
    def __init__(self, base, context, login, web=True):
        self.base = base
        self.web = web
        self.user = None
        self.token = None
        self.opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context), HTTPCookieProcessor(CookieJar()))
        status, response = self.call('POST', '/api/login', {'login': login, 'password': PASSWORD})
        assert status == 200, (login, status)
        self.user = response['user']
        if not web:
            self.token = response['token']
        else:
            assert 'token' not in response

    def call(self, method, path, body=None, raw=None, filename=None, binary=False):
        headers = {}
        if self.web:
            headers.update({'X-Poryadok-Web': '1', 'Origin': self.base})
            if self.user:
                headers['X-Poryadok-User'] = str(self.user['id'])
        elif self.token:
            headers['Authorization'] = 'Bearer ' + self.token
        if filename:
            headers.update({'X-Filename': quote(filename), 'Content-Type': 'application/octet-stream'})
        if not self.web and not binary:
            return widget_client.http_request(method, self.base + path, headers, json_body=body, raw_body=raw, timeout=10)
        if not self.web and binary:
            return widget_client.http_download(self.base + path, headers, timeout=10)
        if body is not None:
            headers['Content-Type'] = 'application/json'
            raw = json.dumps(body, ensure_ascii=False).encode('utf-8')
        req = Request(self.base + path, data=raw, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=10) as response:
                data = response.read()
                return response.status, data if binary else json.loads(data)
        except HTTPError as error:
            with error:
                data = error.read()
                return error.code, data if binary else json.loads(data)


class FunctionalWorkflow(unittest.TestCase):
    def run_setup(self, https=False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = tmp.name
        cert = key = ''
        context = ssl.create_default_context()
        if https:
            cert = os.path.join(tmp.name, 'poryadok_ca.pem')
            key = os.path.join(tmp.name, 'key.pem')
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                            '-keyout', key, '-out', cert, '-days', '1', '-subj', '/CN=fixture.invalid',
                            '-addext', 'subjectAltName=IP:127.0.0.1'], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            context = ssl.create_default_context(cafile=cert)
        patcher = patch.object(widget_client, 'BASE_DIR', tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        server_instance, _, _ = server.create_server(host='127.0.0.1', port=0,
            db_path=os.path.join(tmp.name, 'server_tasks.db'), legacy_json_path=None,
            admin_password=PASSWORD, tls_certfile=cert, tls_keyfile=key)
        thread = threading.Thread(target=server_instance.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server_instance.server_close)
        self.addCleanup(server_instance.shutdown)
        self.base = ('https' if https else 'http') + '://127.0.0.1:' + str(server_instance.server_address[1])
        self.admin = Actor(self.base, context, 'admin')
        dept_a = self.ok(self.admin.call('POST', '/api/departments', {'name': 'Отдел испытаний А', 'parent_id': 1}), 201)
        dept_b = self.ok(self.admin.call('POST', '/api/departments', {'name': 'Отдел испытаний Б', 'parent_id': 1}), 201)

        def role(login, name, role_name, department, web=True):
            self.ok(self.admin.call('POST', '/api/users', {'login': login, 'full_name': name,
                'role': role_name, 'department_id': department, 'password': PASSWORD}), 201)
            return Actor(self.base, context, login, web=web)

        self.unit = role('director_test', 'Руководитель тест', 'unit_head', 1)
        self.head = role('head_test', 'Начальник тест', 'dept_head', dept_a['id'])
        self.employee = role('emp_test', 'Сотрудник тест', 'employee', dept_a['id'], web=False)
        self.outsider = role('other_test', 'Другой сотрудник тест', 'employee', dept_b['id'])

    def ok(self, result, expected=200):
        status, body = result
        self.assertEqual(status, expected, body)
        return body

    def task(self, actor, task_id, archived=False):
        tasks = self.ok(actor.call('GET', '/api/tasks?archived=' + ('only' if archived else 'active')))
        return next((t for t in tasks if t['id'] == task_id), None)

    def assigned(self, title):
        return self.ok(self.head.call('POST', '/api/tasks', {'title': title, 'date': '2030-01-15',
            'assignee_id': self.employee.user['id']}))

    def journey(self):
        task = self.assigned('Проверка бизнес-процесса')
        path = '/api/tasks/' + task['id']
        self.assertIsNotNone(self.task(self.employee, task['id']))
        self.assertIsNone(self.task(self.outsider, task['id']))
        self.assertEqual(self.outsider.call('GET', path + '/history')[0], 403)
        self.assertTrue(self.ok(self.employee.call('PATCH', path, {'action': 'start'}))['in_progress'])
        self.ok(self.employee.call('POST', path + '/questions', {'text': 'Уточнение исполнителя'}))
        self.ok(self.head.call('POST', path + '/questions', {'text': 'Ответ начальника'}))
        self.assertGreaterEqual(self.task(self.employee, task['id'])['unread_count'], 1)
        self.ok(self.employee.call('POST', path + '/read'))
        self.assertEqual(self.task(self.employee, task['id'])['unread_count'], 0)
        attachment = self.ok(self.employee.call('POST', path + '/attachments', raw=b'fixture attachment', filename='отчёт.txt'), 201)
        attachment_path = '/api/attachments/' + attachment['id']
        self.assertEqual(self.ok(self.head.call('GET', attachment_path, binary=True)), b'fixture attachment')
        self.assertEqual(self.outsider.call('GET', attachment_path, binary=True)[0], 403)
        response = self.ok(self.employee.call('PATCH', path, {'action': 'request_reschedule',
            'new_date': '2030-01-17', 'reason': 'Нужны дополнительные данные'}))
        self.assertEqual(response['date'], '2030-01-15')
        self.assertEqual(response['requested_date'], '2030-01-17')
        self.assertEqual(self.employee.call('PATCH', path, {'action': 'approve_reschedule'})[0], 403)
        response = self.ok(self.head.call('PATCH', path, {'action': 'reject_reschedule', 'reason': 'Критичный срок'}))
        self.assertEqual(response['date'], '2030-01-15')
        self.assertEqual(response['requested_date'], '')
        self.ok(self.employee.call('PATCH', path, {'action': 'request_reschedule', 'new_date': '2030-01-16', 'reason': 'Согласованная дата'}))
        response = self.ok(self.head.call('PATCH', path, {'action': 'approve_reschedule'}))
        self.assertEqual(response['date'], '2030-01-16')
        response = self.ok(self.employee.call('PATCH', path, {'action': 'submit', 'completion_ref': 'Акт №42'}))
        self.assertEqual(response['review_stage'], 'dept_head')
        response = self.ok(self.head.call('PATCH', path, {'action': 'accept'}))
        self.assertEqual(response['review_stage'], 'unit_head')
        self.assertEqual(self.head.call('PATCH', path, {'action': 'accept'})[0], 403)
        returned = self.ok(self.unit.call('PATCH', path, {'action': 'return', 'reason': 'Уточнить расчёт'}))
        self.assertTrue(returned['returned'])
        self.ok(self.employee.call('PATCH', path, {'action': 'submit', 'completion_ref': 'Акт №43'}))
        self.ok(self.head.call('PATCH', path, {'action': 'accept'}))
        finalized = self.ok(self.unit.call('PATCH', path, {'action': 'accept'}))
        self.assertTrue(finalized['done'])
        self.assertEqual(finalized['completion_ref'], 'Акт №43')
        hist = self.ok(self.unit.call('GET', path + '/history'))
        self.assertEqual(hist[-1]['action'], 'accept')
        self.assertIn('return', [h['action'] for h in hist])
        archive = self.ok(self.unit.call('GET', path + '/archive', binary=True))
        with zipfile.ZipFile(io.BytesIO(archive)) as f:
            self.assertEqual(f.read('файлы/отчёт.txt'), b'fixture attachment')
        self.ok(self.head.call('DELETE', path))
        self.assertIsNone(self.task(self.employee, task['id']))
        self.assertTrue(self.task(self.head, task['id'], archived=True)['archived'])
        self.ok(self.head.call('PATCH', path, {'action': 'restore'}))
        self.assertFalse(self.task(self.employee, task['id'])['archived'])
        self.assertEqual(self.employee.call('GET', '/api/admin/backup', binary=True)[0], 403)
        backup = self.ok(self.admin.call('GET', '/api/admin/backup', binary=True))
        with zipfile.ZipFile(io.BytesIO(backup)) as f:
            with open(os.path.join(self.directory, 'backup-verify.db'), 'wb') as db:
                db.write(f.read('server_tasks.db'))
            self.assertIn('backup_manifest.json', f.namelist())
            self.assertTrue(any(f.read(n) == b'fixture attachment' for n in f.namelist() if n.startswith('server_uploads/') and not n.endswith('/')))
        conn = sqlite3.connect(os.path.join(self.directory, 'backup-verify.db'))
        try:
            self.assertEqual(conn.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            self.assertEqual(conn.execute('SELECT done, completion_ref FROM tasks WHERE id=?', (task['id'],)).fetchone(), (1, 'Акт №43'))
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM sessions').fetchone()[0], 0)
        finally:
            conn.close()
        self.ok(self.employee.call('POST', '/api/logout'))
        self.assertEqual(self.employee.call('GET', '/api/me')[0], 401)
        self.ok(self.head.call('POST', '/api/logout'))
        self.assertEqual(self.head.call('GET', '/api/me')[0], 401)

    def test_journey_http(self):
        self.run_setup()
        self.journey()

    @unittest.skipUnless(shutil.which('openssl'), 'openssl is required for generating ephemeral TLS fixture')
    def test_journey_https(self):
        self.run_setup(https=True)
        self.journey()

    def test_task_invariants(self):
        self.run_setup()
        own = self.ok(self.employee.call('POST', '/api/tasks', {'title': 'Собственная задача'}))
        own_path = '/api/tasks/' + own['id']
        self.assertEqual(own['assignee_id'], self.employee.user['id'])
        # Creation already forbids assigning a task to other workers; editing must agree.
        self.assertEqual(self.employee.call('POST', '/api/tasks', {'title': 'Чужая задача', 'assignee_id': self.outsider.user['id']})[0], 403)
        self.assertEqual(self.employee.call('PATCH', own_path, {'assignee_id': self.outsider.user['id']})[0], 403)
        self.assertEqual(self.employee.call('POST', '/api/tasks', {'title': 'Неявное назначение', 'assignee': 'Все сотрудники (подразделение)'})[0], 403)
        self.assertEqual(self.employee.call('PATCH', own_path, {'assignee': 'Все сотрудники (подразделение)'})[0], 403)
        self.assertEqual(self.ok(self.employee.call('PATCH', own_path, {'assignee_id': None}))['assignee_id'], self.employee.user['id'])
        self.assertEqual(self.task(self.employee, own['id'])['assignee_id'], self.employee.user['id'])
        self.assertEqual(self.head.call('POST', '/api/tasks', {'title': 'Ошибка даты', 'date': '2030-02-31'})[0], 400)
        task = self.assigned('История должна быть сохранна')
        path = '/api/tasks/' + task['id']
        self.assertEqual(self.head.call('PATCH', path, {'title': '  '})[0], 409)
        self.assertEqual(self.head.call('PATCH', path, {'date': '2030-02-31'})[0], 409)
        attachment = self.ok(self.employee.call('POST', path + '/attachments', raw=b'original', filename='original.txt'), 201)
        self.ok(self.head.call('DELETE', path))
        self.assertEqual(self.head.call('PATCH', path, {'title': 'Нежелательная правка'})[0], 409)
        self.assertEqual(self.employee.call('PATCH', path, {'completion_ref': 'Нежелательная правка'})[0], 409)
        self.assertEqual(self.employee.call('POST', path + '/questions', {'text': 'Нежелательная правка'})[0], 403)
        self.assertEqual(self.employee.call('POST', path + '/attachments', raw=b'extra', filename='extra.txt')[0], 403)
        self.assertEqual(self.employee.call('DELETE', '/api/attachments/' + attachment['id'])[0], 403)
        self.assertEqual(self.ok(self.head.call('GET', '/api/attachments/' + attachment['id'], binary=True)), b'original')
        self.ok(self.head.call('PATCH', path, {'action': 'restore'}))
        self.ok(self.employee.call('PATCH', path, {'action': 'request_reschedule', 'new_date': '2030-01-17', 'reason': 'В работе'}))
        self.ok(self.employee.call('PATCH', path, {'action': 'submit'}))
        self.ok(self.head.call('PATCH', path, {'action': 'accept'}))
        final = self.ok(self.unit.call('PATCH', path, {'action': 'accept'}))
        self.assertEqual(final['requested_date'], '')
        self.assertIsNone(final['requested_date_by_id'])
        self.assertEqual(self.unit.call('PATCH', path, {'action': 'approve_reschedule'})[0], 409)
        self.assertEqual(final['date'], '2030-01-15')
        reopened = self.ok(self.head.call('PATCH', path, {'action': 'reopen'}))
        self.assertFalse(reopened['accepted'])
        self.assertIsNone(reopened['accepted_by_id'])


if __name__ == '__main__':
    unittest.main()
