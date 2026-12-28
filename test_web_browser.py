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
                        task_gets = []
                        page.on('request', lambda req: task_gets.append(req.url)
                                if req.method == 'GET' and '/api/tasks?' in req.url else None)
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
                        self.assertEqual(task_gets, [], "SSE already supplied the initial list")
                        page.evaluate("document.querySelector('#globalSearch').dataset.kept = 'true'")
                        code, _ = _api(base, 'PATCH', '/api/tasks/'+restricted['id'], token, {'title':'Changed in place'})
                        self.assertEqual(code, 200)
                        expect(page.locator('tr[data-open-task="%s"]' % restricted['id'])).to_contain_text('Changed in place')
                        expect(page.locator('#globalSearch')).to_have_attribute('data-kept', 'true')
                        page.locator('#globalSearch').fill('Browser fixture 0')
                        expect(row).to_be_visible()
                        expect(page.locator('tr[data-open-task="%s"]' % restricted['id'])).to_have_count(0)
                        page.locator('#globalSearch').fill('')
                        row.click()
                        expect(page.locator('#drawerTitle')).to_have_text('Browser fixture 0')
                        code, _ = _api(base, 'PATCH', '/api/tasks/'+task_id, token, {'title':'Browser fixture updated'})
                        self.assertEqual(code, 200)
                        expect(page.locator('#drawerTitle')).to_have_text('Browser fixture updated', timeout=10000)
                        # The edit form sends only the changed field; a parallel change of another field survives.
                        page.locator('[data-action=open-edit-task][data-task-id="%s"]' % task_id).last.click()
                        page.locator('#taskModalForm [name=tag]').fill('Из формы')
                        code, _ = _api(base, 'PATCH', '/api/tasks/'+task_id, token, {'project':'Параллельно'})
                        self.assertEqual(code, 200)
                        page.locator('#taskModalForm button[type=submit]').click()
                        expect(page.locator('#taskModalForm')).to_have_count(0)
                        saved = next(t for t in httpd.store.list_tasks_for_user(admin) if t['id'] == task_id)
                        self.assertEqual((saved['tag'], saved['project'], saved['assignee_id']),
                                         ('Из формы', 'Параллельно', employee['id']))
                        page.locator('[data-action=close-drawer]').click()
                        before = page.locator('html').get_attribute('data-theme')
                        page.locator('.sidebar-footer-actions [data-action=toggle-theme]').click()
                        self.assertNotEqual(page.locator('html').get_attribute('data-theme'), before)
                        page.locator('.sidebar-footer-actions [data-action=logout]').click()
                        expect(page.locator('#loginForm')).to_be_visible(timeout=10000)
                        login('employee','fixture-employee-password')
                        expect(page.locator('[data-nav=server]')).to_have_count(0)
                        expect(page.locator('tr[data-open-task="%s"]' % task_id)).to_be_visible()
                        expect(page.locator('tr[data-open-task="%s"]' % restricted['id'])).to_have_count(0)
                        page.locator('.sidebar-footer-actions [data-action=change-password]').click()
                        if os.environ.get('UI_SCREENSHOT_DIR'):
                            page.screenshot(path=os.path.join(os.environ['UI_SCREENSHOT_DIR'], 'web-password.png'), animations='disabled')
                        page.locator('#pwOld').fill('fixture-employee-password')
                        page.locator('#pwNew').fill('changed-employee-password')
                        page.locator('#pwRepeat').fill('changed-employee-password')
                        page.locator('#passwordModalForm button[type=submit]').click()
                        expect(page.locator('#passwordModalForm')).to_have_count(0)
                        expect(page.locator('.user-chip-name')).to_be_visible()
                        page.locator('.sidebar-footer-actions [data-action=logout]').click()
                        expect(page.locator('#loginForm')).to_be_visible(timeout=10000)
                        # Without EventSource an ordinary HTTP read must still populate the list.
                        page.add_init_script("window.EventSource = undefined")
                        page.goto(base, wait_until='domcontentloaded')
                        page.locator('#loginInput').fill('employee')
                        page.locator('#passInput').fill('changed-employee-password')
                        page.locator('#loginForm button[type=submit]').click()
                        page.locator('.sidebar-nav [data-nav=tasks]').click()
                        expect(row).to_be_visible(timeout=10000)
                        self.assertTrue(task_gets)
                        self.assertEqual(page_errors, [])
                    finally:
                        browser.close()
            finally:
                httpd.shutdown(); httpd.server_close()


    def test_theme_controls_all_routes_and_preserve_drafts(self):
        """Real Chromium computes styles in both themes, including native controls.

        Set UI_SCREENSHOT_DIR to retain screenshots of this synthetic fixture.
        """
        import datetime
        from pathlib import Path
        from playwright.sync_api import sync_playwright, expect
        screenshot_dir = os.environ.get('UI_SCREENSHOT_DIR')
        target = Path(screenshot_dir) if screenshot_dir else None
        if target:
            target.mkdir(parents=True, exist_ok=True)

        with tempfile.TemporaryDirectory() as td:
            httpd, _, _ = server.create_server('127.0.0.1', 0, os.path.join(td, 'theme.db'), None, 'fixture-admin-password')
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                base = 'http://127.0.0.1:%s' % httpd.server_address[1]
                _, admin = httpd.store.authenticate('admin', 'fixture-admin-password')
                employee = httpd.store.create_user('employee_theme', 'fixture-employee-password', 'Анна Волкова', 'employee', 1)
                today = datetime.date.today()

                def fixture(title, date, personal=False):
                    body = {'title': title, 'date': date.isoformat(), 'project': 'Рабочий план', 'tag': 'Организация', 'assignee_id': employee['id'], 'is_personal': personal}
                    return httpd.store.create_task(admin, body)[0]

                new = fixture('Подготовить материалы к совещанию', today)
                active = fixture('Согласовать график работ', today + datetime.timedelta(days=1))
                reviewing = fixture('Проверить квартальный отчёт', today + datetime.timedelta(days=2))
                done = fixture('Актуализировать реестр документов', today)
                returned = fixture('Уточнить состав мероприятий', today - datetime.timedelta(days=1))
                fixture('Личная заметка по проекту', today, personal=True)
                httpd.store.update_task(admin, active['id'], {}, action='start')
                httpd.store.update_task(admin, reviewing['id'], {}, action='submit')
                httpd.store.update_task(admin, done['id'], {}, action='submit')
                httpd.store.update_task(admin, done['id'], {}, action='accept')
                httpd.store.update_task(admin, returned['id'], {}, action='submit')
                httpd.store.update_task(admin, returned['id'], {}, action='return', reason='Добавить сведения по срокам')
                httpd.store.add_question(admin, reviewing['id'], 'Проверьте итоговые показатели перед согласованием.')

                with sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True)
                    try:
                        context = browser.new_context(viewport={'width': 1440, 'height': 900}, color_scheme='light', reduced_motion='reduce')
                        page = context.new_page()
                        page_errors = []
                        page.on('pageerror', lambda error: page_errors.append(str(error)))

                        # Resolve transparent ancestors to their actual background;
                        # contrast is measured against the rendered surface, not raw CSS tokens.
                        computed_js = """(el, pseudo) => {
                          function rgba(v) {
                            const m = v.match(/[\\d.]+/g).map(Number);
                            return [m[0]/255,m[1]/255,m[2]/255,m.length > 3 ? m[3] : 1];
                          }
                          function blend(f,b) {
                            return [0,1,2].map(i=>f[i]*f[3]+b[i]*(1-f[3])).concat(1);
                          }
                          function luminance(c) {
                            const v=c.slice(0,3).map(x=>x<=0.04045 ? x/12.92 : Math.pow((x+0.055)/1.055,2.4));
                            return v[0]*0.2126+v[1]*0.7152+v[2]*0.0722;
                          }
                          const ratio=(f,b)=>{const a=luminance(f),z=luminance(b);return (Math.max(a,z)+.05)/(Math.min(a,z)+.05);};
                          const nodes=[]; for (let n=el;n;n=n.parentElement) nodes.unshift(n);
                          let bg=[1,1,1,1]; for(const n of nodes) bg=blend(rgba(getComputedStyle(n).backgroundColor),bg);
                          const style=getComputedStyle(el), ink=getComputedStyle(el,pseudo||null);
                          if(pseudo) bg=blend(rgba(ink.backgroundColor),bg);
                          return {bg:style.backgroundColor, effective:bg.slice(0,3), color:ink.color,
                            contrast:ratio(blend(rgba(ink.color),bg),bg), scheme:style.colorScheme,
                            outline:style.outlineStyle, outlineWidth:style.outlineWidth,
                            outlineContrast:ratio(blend(rgba(style.outlineColor),bg),bg),
                            border:style.borderTopColor, borderContrast:ratio(blend(rgba(style.borderTopColor),bg),bg),
                            accent:style.accentColor, scrollbar:style.scrollbarColor};
                        }"""

                        def computed(selector, pseudo=None):
                            loc = page.locator(selector).first
                            expect(loc).to_be_visible(timeout=10000)
                            return loc.evaluate(computed_js, pseudo)

                        def set_theme(theme, control=None, via=None):
                            other_page = via or page
                            if other_page.locator('html').get_attribute('data-theme') != theme:
                                if control:
                                    other_page.locator(control).click()
                                else:
                                    other_page.locator('.sidebar-footer-actions [data-action=toggle-theme]').click()
                            expect(page.locator('html')).to_have_attribute('data-theme', theme, timeout=10000)
                            # Observe the actual paint styles (not merely the attribute).
                            # This also waits for CSS inheritance/style invalidation to settle.
                            page.wait_for_function("""theme => {
                              const root = getComputedStyle(document.documentElement);
                              const body = getComputedStyle(document.body);
                              const rgb = hex => 'rgb(' + hex.slice(1).match(/.{2}/g).map(x => parseInt(x, 16)).join(', ') + ')';
                              const expected = theme === 'dark' ? ['#0f141e', '#f1f5fb'] : ['#f4f6fb', '#17263c'];
                              return root.colorScheme === theme &&
                                root.getPropertyValue('--bg-app').trim() === expected[0] &&
                                root.getPropertyValue('--text-primary').trim() === expected[1] &&
                                body.backgroundColor === rgb(expected[0]) && body.color === rgb(expected[1]);
                            }""", arg=theme, timeout=10000)
                            self.assertEqual(page.evaluate("localStorage.getItem('tw_theme')"), theme)

                        def screenshot(label, theme, full_page=False):
                            if target:
                                page.screenshot(path=str(target / ('web-%s-%s.png' % (label, theme))), full_page=full_page, animations='disabled')

                        # Assert each representative surface/foreground actually changes, not merely data-theme.
                        def check_pair(label, selectors, text_selectors=(), control=None, via=None, full_page=False, hover_selectors=()):
                            styles = {}
                            for theme in ('light', 'dark'):
                                set_theme(theme, control, via)
                                styles[theme] = {selector: computed(selector) for selector in selectors}
                                for selector in text_selectors:
                                    actual = computed(selector)
                                    self.assertGreaterEqual(actual['contrast'], 4.5, (label, theme, selector, actual))
                                for selector in hover_selectors:
                                    page.locator(selector).first.hover()
                                    actual = computed(selector)
                                    self.assertGreaterEqual(actual['contrast'], 4.5, (label, theme, selector, 'hover', actual))
                                page.mouse.move(0, 0)
                                screenshot(label, theme, full_page)
                            for selector in selectors:
                                light, dark = styles['light'][selector], styles['dark'][selector]
                                self.assertNotEqual((light['effective'], light['color']), (dark['effective'], dark['color']), (label, selector))
                            return styles

                        page.goto(base, wait_until='domcontentloaded')
                        expect(page.locator('#loginForm')).to_be_visible(timeout=10000)
                        login_toggle = '.auth-topbar [data-action=toggle-theme]'
                        set_theme('light', login_toggle)
                        page.locator('#loginInput').fill('admin')
                        page.locator('#passInput').fill('fixture-admin-password')
                        page.locator('input[name=remember]').uncheck()
                        set_theme('dark', login_toggle)
                        expect(page.locator('#loginInput')).to_have_value('admin')
                        expect(page.locator('#passInput')).to_have_value('fixture-admin-password')
                        expect(page.locator('input[name=remember]')).not_to_be_checked()
                        # Screenshot login empty; test preserves actual typed fields separately.
                        page.locator('#loginInput').fill('')
                        page.locator('#passInput').fill('')
                        login_styles = check_pair('login', ['body', '.auth-card', '#loginInput', '#passInput'],
                            ['.auth-title', '.auth-subtitle', '.field-label', '#loginInput', '#loginForm button[type=submit]'], control=login_toggle, hover_selectors=['#loginForm button[type=submit]'])
                        for theme in ('light', 'dark'):
                            set_theme(theme, login_toggle)
                            page.locator('#loginInput').focus()
                            focus = computed('#loginInput')
                            self.assertEqual(focus['outline'], 'solid')
                            self.assertGreaterEqual(float(focus['outlineWidth'].replace('px', '')), 2)
                            self.assertGreaterEqual(focus['outlineContrast'], 3)
                            self.assertGreaterEqual(computed('#loginInput', '::placeholder')['contrast'], 4.5)
                            self.assertGreaterEqual(login_styles[theme]['#loginInput']['borderContrast'], 3)
                            native_checkbox = computed('input[name=remember]')
                            self.assertEqual(native_checkbox['scheme'], theme)
                            self.assertNotEqual(native_checkbox['accent'], 'auto')
                            page.keyboard.press('Tab')
                            page.keyboard.press('Tab')
                            expect(page.locator('#togglePassBtn')).to_be_focused()
                            self.assertEqual(computed('#togglePassBtn')['outline'], 'solid')
                        page.reload(wait_until='domcontentloaded')
                        expect(page.locator('#loginForm')).to_be_visible(timeout=10000)
                        expect(page.locator('html')).to_have_attribute('data-theme', 'dark')
                        page.locator('#loginInput').fill('admin')
                        page.locator('#passInput').fill('fixture-admin-password')
                        page.locator('#loginForm button[type=submit]').click()
                        expect(page.locator('.user-chip-name')).to_be_visible(timeout=10000)
                        expect(page.locator('#liveText')).to_have_text('В сети • SSE', timeout=10000)
                        expect(page.locator('html')).to_have_attribute('data-theme', 'dark')
                        check_pair('dashboard', ['body', '.sidebar', '.topbar', '.nav-item.active', '.kpi-card', '.card'],
                                   ['.nav-item.active', '.kpi-top', '.kpi-value', '.card-title', '.card-subtitle'])

                        def nav(route):
                            page.locator('.sidebar-nav [data-nav=%s]' % route).click()
                            expect(page.locator('.sidebar-nav [data-nav=%s]' % route)).to_have_attribute('aria-current', 'page')
                            page.evaluate('window.scrollTo(0, 0)')

                        nav('tasks')
                        page.locator('[data-set-view=table]').click()
                        table_styles = check_pair('tasks-table', ['.card', '.table-wrap', '.data-table th', '.task-title-main', '.pill.active', '.toolbar-controls .select'],
                            ['.data-table th', '.task-title-main', '.badge-success', '.badge-warning', '.badge-danger', '.badge-info', '.badge-violet', '.badge-neutral', '.pill.active'])
                        self.assertNotEqual(table_styles['light']['.card']['bg'], table_styles['dark']['.card']['bg'])
                        self.assertNotEqual(table_styles['light']['.table-wrap']['scrollbar'], 'auto')
                        self.assertNotEqual(table_styles['light']['.table-wrap']['scrollbar'], table_styles['dark']['.table-wrap']['scrollbar'])
                        page.locator('[data-set-view=cards]').click()
                        check_pair('tasks-cards', ['.task-card', '.task-card-title', '.task-card-footer', '.badge-success'],
                            ['.task-card-title', '.task-card-footer', '.badge-success', '.badge-warning', '.badge-danger', '.badge-info', '.badge-violet', '.badge-neutral'])

                        # Open drawer and modal; change theme from another tab of this browser
                        # and ensure the visible dialog and all unsaved text/input state survive.
                        second = page.context.new_page()
                        second.goto(base, wait_until='domcontentloaded')
                        expect(second.locator('.user-chip-name')).to_be_visible(timeout=10000)
                        expect(second.locator('#liveText')).to_have_text('В сети • SSE', timeout=10000)
                        page.locator('.task-card[data-open-task="%s"]' % reviewing['id']).click()
                        expect(page.locator('#drawerTitle')).to_have_text(reviewing['title'])
                        page.locator('#commentInput').fill('Черновик комментария')
                        page.locator('#drawerCompletionRef').fill('Черновик реквизита')
                        drawer_styles = check_pair('drawer', ['.drawer', '.drawer-backdrop', '.meta-grid', '.comment-item.manager', '#commentInput', '#drawerCompletionRef', '.drawer .btn-success-soft', '.drawer .btn-danger-soft'],
                            ['.comment-author', '.comment-time', '.comment-text', '#commentInput', '#drawerCompletionRef', '.drawer .btn-success-soft', '.drawer .btn-danger-soft'], via=second, hover_selectors=['.drawer .btn-success-soft', '.drawer .btn-danger-soft'])
                        expect(page.locator('#commentInput')).to_have_value('Черновик комментария')
                        expect(page.locator('#drawerCompletionRef')).to_have_value('Черновик реквизита')
                        self.assertNotEqual(drawer_styles['light']['.drawer-backdrop']['bg'], drawer_styles['dark']['.drawer-backdrop']['bg'])
                        page.locator('[data-action=open-return]').click()
                        expect(page.locator('#returnModalForm')).to_be_visible()
                        return_reason = page.locator('#returnModalForm textarea')
                        return_reason.fill('Черновик причины возврата')
                        check_pair('modal', ['.modal', '.modal-backdrop', '#returnModalForm textarea'],
                                   ['.modal-title', '#returnModalForm textarea', '#returnModalForm .btn-danger'], via=second, hover_selectors=['#returnModalForm .btn-danger'])
                        expect(return_reason).to_have_value('Черновик причины возврата')
                        page.locator('[data-action=close-modal]').first.click()
                        page.locator('[data-action=close-drawer]').click()
                        second.close()

                        nav('calendar')
                        calendar_styles = check_pair('calendar', ['.calendar-layout .card', '.cal-dow', '.cal-cell:not(.other-month)'],
                                   ['.cal-dow', '.cal-cell:not(.other-month) .cal-day-num', '.cal-cell.today .cal-day-num'])
                        self.assertNotEqual(calendar_styles['light']['.cal-dow']['bg'], calendar_styles['dark']['.cal-dow']['bg'])

                        nav('import')
                        expect(page.locator('#startImportBtn')).to_be_disabled()
                        page.locator('#importPlanNameInp').fill('Черновик импортируемого плана')
                        import_styles = check_pair('import', ['.dropzone', '#importPlanNameInp', '#importDeptSel', '#startImportBtn'],
                                   ['.field-label', '.field-hint', '#importPlanNameInp', '#importDeptSel', '#startImportBtn'])
                        expect(page.locator('#importPlanNameInp')).to_have_value('Черновик импортируемого плана')
                        options = {}
                        for theme in ('light', 'dark'):
                            set_theme(theme)
                            options[theme] = page.locator('#importDeptSel option').first.evaluate(computed_js, None)
                            self.assertGreaterEqual(options[theme]['contrast'], 4.5)
                            self.assertEqual(import_styles[theme]['#importDeptSel']['scheme'], theme)
                            self.assertEqual(import_styles[theme]['#startImportBtn']['scheme'], theme)
                        self.assertNotEqual(options['light']['bg'], options['dark']['bg'])
                        nav('reports')
                        report_styles = check_pair('reports', ['.card', '#repMonth', '#repDateFrom', '#repDateTo'],
                                   ['.card-title', '.card-subtitle', '#repMonth', '#repDateFrom', '#repDateTo'])
                        for theme in ('light', 'dark'):
                            self.assertEqual(report_styles[theme]['#repDateFrom']['scheme'], theme)
                            self.assertEqual(report_styles[theme]['#repMonth']['scheme'], theme)

                        with page.expect_response(lambda response: response.url.endswith('/api/client/update')) as update_response:
                            nav('admin')
                        update_response.value.finished()
                        admin_styles = check_pair('admin', ['.card', '.data-table th', '.avatar', '#updArch', '#updFile'],
                                   ['.card-title', '.card-subtitle', '.avatar', '.badge-success', '.badge-neutral', '#updArch', '#updVersion'], full_page=True)
                        page.locator('#updFile').set_input_files({'name':'test-only.zip','mimeType':'application/zip','buffer':b'fixture-not-to-upload'})
                        page.locator('#updVersion').fill('9.9.9')
                        set_theme('light')
                        self.assertEqual(page.locator('#updFile').evaluate('(el)=>el.files[0].name'), 'test-only.zip')
                        expect(page.locator('#updVersion')).to_have_value('9.9.9')
                        self.assertEqual(admin_styles['dark']['#updFile']['scheme'], 'dark')
                        for theme in ('light', 'dark'):
                            set_theme(theme)
                            self.assertGreaterEqual(computed('#updFile', '::file-selector-button')['contrast'], 4.5)

                        nav('server')
                        expect(page.locator('#serverMetrics .server-grid .card')).to_have_count(6)
                        check_pair('server', ['.server-grid .card', '.server-number'],
                                   ['.server-number', '.server-grid .card-title', '.server-grid .card-subtitle'])
                        # Mobile uses a quick theme button without losing the current page.
                        nav('tasks')
                        page.locator('[data-set-view=cards]').click()
                        page.set_viewport_size({'width':390, 'height':844})
                        expect(page.locator('.theme-quick')).to_be_visible()
                        expect(page.locator('#globalSearch')).to_be_visible()
                        for theme in ('light', 'dark'):
                            set_theme(theme, '.theme-quick')
                            expect(page.locator('.task-card').first).to_be_visible()
                            self.assertLessEqual(page.locator('.task-card').first.evaluate('(el)=>el.getBoundingClientRect().right'), 390)
                            screenshot('mobile-tasks', theme)
                        page.set_viewport_size({'width':1440, 'height':900})
                        page.reload(wait_until='domcontentloaded')
                        expect(page.locator('.user-chip-name')).to_be_visible(timeout=10000)
                        expect(page.locator('html')).to_have_attribute('data-theme', 'dark')
                        page.locator('.sidebar-footer-actions [data-action=logout]').click()
                        expect(page.locator('#loginForm')).to_be_visible(timeout=10000)
                        expect(page.locator('html')).to_have_attribute('data-theme', 'dark')
                        self.assertEqual(page_errors, [])
                    finally:
                        browser.close()
            finally:
                httpd.shutdown(); httpd.server_close()

if __name__ == '__main__':
    unittest.main()
