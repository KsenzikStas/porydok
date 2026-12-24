"""Wire-level SSE delta regression tests against temporary synthetic data."""
import json
import os
import queue
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen

import server
import widget_client
from test_server import _api


def read_event(response):
    while True:
        line = response.readline()
        if not line:
            raise AssertionError('SSE closed before event')
        if line.startswith(b'data: '):
            value = json.loads(line[6:])
            response.readline()
            return value, len(line)


class SSEDeltaTest(unittest.TestCase):
    def test_patch_order_removal_and_fallback(self):
        before = [{'id': str(i), 'title': 'old'} for i in range(10)]
        after = [dict(t) for t in before]
        after[5]['title'] = 'updated'
        after.append(after.pop(0))
        after.pop(1)
        payload = {'type':'sync', 'tasks':after, 'total_visible':len(after), 'event': {'kind':'test'}}
        wire = server.sse_delta(before, payload)
        self.assertEqual(wire['type'], 'delta')
        self.assertEqual(widget_client.reconstruct_sse_tasks(before, wire), after)
        self.assertEqual(wire['event'], payload['event'])
        with self.assertRaises(ValueError):
            widget_client.reconstruct_sse_tasks(None, wire)
        bad = dict(wire, order=['0'] * len(after))
        with self.assertRaises(ValueError):
            widget_client.reconstruct_sse_tasks(before, bad)
        empty = dict(payload, tasks=[], total_visible=0)
        self.assertIs(server.sse_delta(before, empty), empty)

    def test_desktop_stops_retrying_expired_session(self):
        with tempfile.TemporaryDirectory() as td:
            httpd, _, _ = server.create_server('127.0.0.1', 0, os.path.join(td, 'test.db'), None, 'fixture-pass')
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            messages = queue.Queue()
            worker = widget_client.SSEWorker('http://127.0.0.1:%s' % httpd.server_address[1], 'invalid-fixture-token', 'fixture', False, messages)
            try:
                worker.start()
                worker.join(timeout=3)
                self.assertFalse(worker.is_alive())
                message = messages.get_nowait()
                self.assertEqual(message[:2], ('status', False))
                self.assertIn('Сессия истекла', message[2])
            finally:
                worker.stop(); worker.join(timeout=3)
                httpd.shutdown(); httpd.server_close()

    def test_live_delta_legacy_and_reconnect(self):
        with tempfile.TemporaryDirectory() as td:
            httpd, _, _ = server.create_server('127.0.0.1', 0, os.path.join(td, 'test.db'), None, 'fixture-pass')
            try:
                token, user = httpd.store.authenticate('admin','fixture-pass')
                for i in range(12):
                    httpd.store.create_task(user, {'title': 'Поручение %s' % i, 'date': '2027-01-05'})
                thread = threading.Thread(target=httpd.serve_forever, daemon=True)
                thread.start()
                base = 'http://127.0.0.1:%s' % httpd.server_address[1]
                header = {'Authorization': 'Bearer ' + token}
                with urlopen(Request(base + '/api/events?delta=1', headers=header), timeout=5) as delta, \
                     urlopen(Request(base + '/api/events', headers=header), timeout=5) as legacy:
                    initial, _ = read_event(delta)
                    old, _ = read_event(legacy)
                    self.assertEqual(initial['tasks'], old['tasks'])
                    tid = initial['tasks'][0]['id']
                    code, _ = _api(base,'PATCH','/api/tasks/'+tid,token,{'title':'Updated title'})
                    self.assertEqual(code,200)
                    change, count_delta = read_event(delta)
                    full, count_full = read_event(legacy)
                    self.assertEqual(change['type'], 'delta')
                    self.assertEqual(full['type'], 'sync')
                    self.assertEqual(widget_client.reconstruct_sse_tasks(initial['tasks'], change), full['tasks'])
                    self.assertLess(count_delta, count_full)
                with urlopen(Request(base + '/api/events?delta=1', headers=header), timeout=5) as again:
                    fresh, _ = read_event(again)
                    self.assertEqual(fresh['type'],'sync')
                    self.assertEqual(fresh['tasks'],full['tasks'])
            finally:
                httpd.shutdown()
                httpd.server_close()


if __name__ == '__main__':
    unittest.main()
