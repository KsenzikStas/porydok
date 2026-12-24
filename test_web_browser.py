"""Opt-in real Chromium E2E; CI installs the test-only browser separately."""
import os
import tempfile
import threading
import unittest

import server
from test_server import _api


@unittest.skipUnless(os.environ.get('PORYADOK_BROWSER_TEST') == '1', 'opt-in Chromium test')
class WebBrowserTest(unittest.TestCase):
    def test_login_search_live_update_role_isolation_and_logout(self):
        from playwright.sync_api import sync_playwright, expect
        with tempfile.TemporaryDirectory() as td:
            httpd, _, _ = server.create_server('127.0.0.1', 0, os.path.join(td, 'browser.db'), None, 'fixture-admin-password')
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                base = 'http://127.0.0.1:%s' % httpd.server_address[1]
                token, admin = httpd.store.authenticate('admin','fixture-admin-password')
                employee = httpd.store.create_user('employee','fixture-employee-password','Тестовый сотрудник','employee',1)
                other = httpd.store.create_user('other','fixture-other-password','Другой сотрудник','employee',1)
                tasks = [httpd.store.create_task(admin, {'title': 'Browser fixture %s' % i, 'date':'2027-01-15', 'assignee_id':employee['id']})[0] for i in range(8)]
                restricted = httpd.store.create_task(admin, {'title':'Only other employee fixture', 'date':'2027-01-15', 'assignee_id':other['id']})[0]
                task_id = tasks[0]['id']
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True)
                    try:
                        page = browser.new_page(viewport={'width':1440,'height':900})
                        page_errors = []
                        page.on('pageerror', lambda error: page_errors.append(str(error)))
                        def login(login_name, password):
                            page.goto(base, wait_until='domcontentloaded')
                            expect(page.locator('#loginForm')).to_be_visible(timeout=10000)
                            page.locator('#loginInput').fill(login_name)
                            page.locator('#passInput').fill(password)
                            page.locator('#loginForm button[type=submit]').click()
                            expect(page.locator('.user-chip-name')).to_be_visible(timeout=10000)
                            expect(page.locator('#liveText')).to_have_text('В сети • SSE', timeout=10000)
                            page.locator('.sidebar-nav [data-nav=tasks]').click()
                        login('admin','fixture-admin-password')
                        row = page.locator('tr[data-open-task="%s"]' % task_id)
                        expect(row).to_be_visible()
                        expect(page.locator('tr[data-open-task="%s"]' % restricted['id'])).to_be_visible()
                        page.locator('#globalSearch').fill('Browser fixture 0')
                        expect(row).to_be_visible()
                        expect(page.locator('tr[data-open-task="%s"]' % restricted['id'])).to_have_count(0)
                        page.locator('#globalSearch').fill('')
                        row.click()
                        expect(page.locator('#drawerTitle')).to_have_text('Browser fixture 0')
                        code, _ = _api(base, 'PATCH', '/api/tasks/'+task_id, token, {'title':'Browser fixture updated'})
                        self.assertEqual(code, 200)
                        expect(page.locator('#drawerTitle')).to_have_text('Browser fixture updated', timeout=10000)
                        page.locator('[data-action=close-drawer]').click()
                        before = page.locator('html').get_attribute('data-theme')
                        page.locator('.sidebar-footer-actions [data-action=toggle-theme]').click()
                        self.assertNotEqual(page.locator('html').get_attribute('data-theme'), before)
                        page.locator('.sidebar-footer-actions [data-action=logout]').click()
                        expect(page.locator('#loginForm')).to_be_visible(timeout=10000)
                        login('employee','fixture-employee-password')
                        expect(page.locator('tr[data-open-task="%s"]' % task_id)).to_be_visible()
                        expect(page.locator('tr[data-open-task="%s"]' % restricted['id'])).to_have_count(0)
                        page.locator('.sidebar-footer-actions [data-action=logout]').click()
                        expect(page.locator('#loginForm')).to_be_visible(timeout=10000)
                        self.assertEqual(page_errors, [])
                    finally:
                        browser.close()
            finally:
                httpd.shutdown(); httpd.server_close()


if __name__ == '__main__':
    unittest.main()
