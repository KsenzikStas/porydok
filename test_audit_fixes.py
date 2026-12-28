"""Regression tests for the 7.4 audit findings: one check per fixed failure."""
import contextlib
import datetime
import http.client
import io
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

import server
import storage
from test_security import _api


class ParsingTest(unittest.TestCase):
    def test_period_deadline_is_its_last_day(self):
        for text, expected in (
            ("с 10 января по 15 февраля", "2027-02-15"),
            ("10.01.2027 - 15.02.2027", "2027-02-15"),
            ("10.01–15.01", "2027-01-15"),
            ("с 10 января 2027 г. по 15 февраля 2027 г.", "2027-02-15"),
            ("с 10 по 15 января", "2027-01-15"),
            ("с 28 декабря по 15.01.2027", "2027-01-15"),
            ("10.01, 20.01", "2027-01-10"),
            ("До 20 января (с 1 января по 5 февраля)", "2027-01-20"),
        ):
            with self.subTest(text):
                self.assertEqual(server.parse_ru_dates_for_plan(text, 2027, 1), [expected])
        for bad in ("с 31 февраля по 15 марта", "с 10 января по 31 февраля", "15.02.2027 - 10.01.2027"):
            with self.subTest(bad), self.assertRaises(ValueError):
                server.parse_ru_dates_for_plan(bad, 2027, 1)

    def test_only_done_with_a_reference_closes_a_task(self):
        for text in ("Выполнено", "Выполнено, акт №5", "Исполнено (дело №4-15, л. 23)", "Выполнено 15.01.2027",
                     "Готово: исх. 12/3", "Выполнено. Приказ от 15 января", "Выполнено №7"):
            with self.subTest(text):
                self.assertTrue(server.classify_docx_status(text)["done"])
        for text in ("Выполнено частично", "Готово к проверке", "Исполнено на 50%", "Выполнено 50%",
                     "Завершено не полностью", "Выполнено, отчёт готовится", "Выполнено, акт №5 не подписан",
                     "Выполнено частично, акт №5"):
            with self.subTest(text):
                result = server.classify_docx_status(text)
                self.assertFalse(result["done"])
                self.assertEqual(result["completion_ref"], text)
                self.assertTrue(result["warning"])

    def test_broken_config_stops_the_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "server_config.json")
            for raw in (b'{"tls_certfile": "C:\\certs\\a.pem"}', b"[]", b'{"host": "\xcf\xf0"}', b'{"port": 1,}'):
                with self.subTest(raw):
                    with open(path, "wb") as f:
                        f.write(raw)
                    with self.assertRaisesRegex(ValueError, "Файл настроек"):
                        server.load_server_config(path)


class AuditServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "test.db")
        self.httpd, _, _ = server.create_server("127.0.0.1", 0, self.db, None, "fixture-password")
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.base = "http://127.0.0.1:%s" % self.httpd.server_address[1]
        self.store = self.httpd.store
        self.a = self.store.create_department("Отдел А", 1)["id"]
        self.b = self.store.create_department("Отдел Б", 1)["id"]
        self.users, self.tokens = {}, {}
        self.tokens["admin"], self.users["admin"] = self.store.authenticate("admin", "fixture-password")
        for login, name, role, dept in (
            ("unit", "Директоров Д.Д.", "unit_head", 1),
            ("head_a", "Начальников А.А.", "dept_head", self.a), ("head_b", "Командиров Б.Б.", "dept_head", self.b),
            ("emp_a", "Иванов А.А.", "employee", self.a), ("emp_a2", "Орлов А.А.", "employee", self.a),
            ("emp_b", "Сидоров Б.Б.", "employee", self.b),
        ):
            self.store.create_user(login, "fixture-" + login, name, role, dept)
            self.tokens[login], self.users[login] = self.store.authenticate(login, "fixture-" + login)

    def call(self, method, path, login, body=None):
        return _api(self.base, method, path, self.tokens[login], body)

    def task(self, login="admin", **body):
        body.setdefault("title", "Поручение")
        body.setdefault("date", "2027-01-15")
        return self.store.create_task(self.users[login], body)[0]

    def sql(self, query, *params):
        with contextlib.closing(sqlite3.connect(self.db)) as conn, conn:
            return conn.execute(query, params).fetchall()

    def visible(self, login):
        return {t["id"] for t in self.call("GET", "/api/tasks", login)[1]}

    def test_open_desktop_stream_keeps_the_session(self):
        for header, kept in (("Authorization", True), ("Cookie", False)):
            token, user = self.store.authenticate("emp_a", "fixture-emp_a")
            digest = self.store._session_hash(token)
            value = "Bearer " + token if kept else "poryadok_session=" + token
            conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=10)
            self.addCleanup(conn.close)
            with self.subTest(header), patch.object(server, "SSE_TOUCH_SECONDS", 0):
                conn.request("GET", "/api/events", headers={header: value})
                resp = conn.getresponse()
                self.assertTrue(resp.readline().startswith(b"data:"))
                resp.readline()
                old = (datetime.datetime.now() - datetime.timedelta(minutes=20)).strftime("%Y-%m-%d %H:%M:%S")
                self.sql("UPDATE sessions SET last_seen_at = ? WHERE token = ?", old, digest)
                self.httpd.broker.broadcast(only_user_id=user["id"])
                self.assertTrue(resp.readline().startswith(b"data:"))
                seen = self.sql("SELECT last_seen_at FROM sessions WHERE token = ?", digest)[0][0]
                self.assertEqual(seen > old, kept)

    def test_deleted_department_does_not_publish_its_tasks(self):
        shared = self.task(shared_scope="department", department_id=self.a)
        self.assertNotIn(shared["id"], self.visible("emp_b"))
        self.assertEqual(self.call("DELETE", "/api/departments/%d" % self.a, "admin")[0], 200)
        self.assertNotIn(shared["id"], self.visible("emp_b"))
        self.assertNotIn(shared["id"], self.visible("head_b"))
        found = [t for t in self.call("GET", "/api/tasks", "admin")[1] if t["id"] == shared["id"]]
        self.assertTrue(found[0]["needs_binding"])

    def test_stale_form_does_not_overwrite_another_edit(self):
        task = self.task(assignee_id=self.users["emp_a"]["id"])
        url = "/api/tasks/" + task["id"]
        self.assertEqual(self.call("PATCH", url, "unit", {"title": "Новое"})[0], 200)
        code, data = self.call("PATCH", url, "head_a", {"title": "Старое", "expected": {"title": task["title"]}})
        self.assertEqual(code, 409)
        self.assertIn("название", data["detail"])
        # Another field was not touched by anybody else: both edits survive.
        code, data = self.call("PATCH", url, "head_a", {"tag": "Срочно", "expected": {"tag": task["tag"]}})
        self.assertEqual((code, data["title"], data["tag"]), (200, "Новое", "Срочно"))
        code, _ = self.call("PATCH", url, "admin", {"assignee_id": self.users["emp_a2"]["id"], "expected": {"assignee_id": None}})
        self.assertEqual(code, 409)
        code, _ = self.call("PATCH", url, "admin", {"coassignee_ids": [], "expected": {"coassignee_ids": [1]}})
        self.assertEqual(code, 409)

    def test_dept_head_sees_a_task_as_coassignee(self):
        task = self.task(assignee_id=self.users["emp_b"]["id"], coassignee_ids=[self.users["head_a"]["id"]])
        self.assertIn(task["id"], self.visible("head_a"))
        self.assertEqual(self.call("GET", "/api/tasks/%s/history" % task["id"], "head_a")[0], 200)

    def test_word_import_stays_inside_the_department(self):
        head = self.users["head_a"]
        item = {"title": "Импорт", "date": "2027-01-15", "assignee": "Сидоров Б.Б.", "coassignee_names": ["Командиров Б.Б."]}
        stats = self.store.merge_imported(head, [item])
        self.assertEqual((stats["added"], stats["needs_binding"]), (1, 1))
        self.assertIn("другого отдела", stats["unrecognized_assignees"][0]["reason"])
        row = self.sql("SELECT assignee_id, department_id FROM tasks WHERE title = 'Импорт'")[0]
        self.assertEqual(row, (None, self.a))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM task_coassignees")[0][0], 0)
        preview = self.store.preview_plan_replacement(head, [dict(item, title="План")], "0" * 64, "План", "2027-01")
        self.assertEqual(len(preview["unrecognized_assignees"]), 2)
        with self.assertRaises(PermissionError):
            self.store.merge_imported(head, [dict(item, department_id=self.b)])
        with self.assertRaises(ValueError):
            self.store.merge_imported(head, [item], plan_id=999)
        self.sql("INSERT INTO plans(name, period, department_id, created_at) VALUES ('Чужой', '2027-01', ?, '2027-01-01')", self.b)
        plan_id = self.sql("SELECT MAX(id) FROM plans")[0][0]
        with self.assertRaises(PermissionError):
            self.store.merge_imported(head, [item], plan_id=plan_id)
        self.assertEqual(self.store.merge_imported(self.users["admin"], [dict(item, title="Общий")])["needs_binding"], 0)

    def test_login_limit_counts_failures_per_address(self):
        good = {"login": "emp_a", "password": "fixture-emp_a"}
        for _ in range(server.LOGIN_ACCOUNT_LIMIT + 2):
            self.assertEqual(_api(self.base, "POST", "/api/login", body=good)[0], 200)
        for _ in range(server.LOGIN_IP_LIMIT + 5):
            self.httpd.allow_login("emp_a", "10.0.0.66")
        self.assertFalse(self.httpd.allow_login("emp_a", "10.0.0.66"))
        self.assertEqual(_api(self.base, "POST", "/api/login", body=good)[0], 200)
        with patch.object(server, "LOGIN_ACCOUNT_TOTAL_LIMIT", 3):
            results = [self.httpd.allow_login("emp_b", "10.0.1.%d" % i) for i in range(4)]
        self.assertEqual(results, [True, True, True, False])

    def test_attachment_names_do_not_collide(self):
        task = self.task()
        ids = ["abcdef00-0000-4000-8000-%012d" % i for i in range(2)]
        with patch.object(storage.uuid, "uuid4", side_effect=ids):
            for text in (b"first", b"second"):
                self.store.add_attachment(self.users["admin"], task["id"], "a.txt", text)
        for att_id, text in zip(ids, (b"first", b"second")):
            _meta, path, _size = self.store.get_attachment_file_info(self.users["admin"], att_id)
            with open(path, "rb") as f:
                self.assertEqual(f.read(), text)

    def test_password_rules_and_self_change(self):
        for body in ({"password": "short"}, {"password": ""}):
            body.update(login="new", full_name="Новый", role="employee")
            self.assertEqual(self.call("POST", "/api/users", "admin", body)[0], 400)
        self.assertEqual(self.call("PATCH", "/api/users/%d" % self.users["emp_a"]["id"], "admin", {"password": "short"})[0], 400)
        other, _ = self.store.authenticate("emp_a", "fixture-emp_a")

        def change(old, new):
            return self.call("POST", "/api/me/password", "emp_a", {"old_password": old, "new_password": new})[0]
        self.assertEqual(change("wrong-password", "brand-new-1"), 403)
        self.assertEqual(change("fixture-emp_a", "short"), 400)
        self.assertEqual(change("fixture-emp_a", "fixture-emp_a"), 400)
        self.assertEqual(change("fixture-emp_a", "brand-new-1"), 200)
        self.assertEqual(self.call("GET", "/api/me", "emp_a")[0], 200)
        self.assertIsNone(self.store.get_user_by_token(other))
        self.assertIsNone(self.store.authenticate("emp_a", "fixture-emp_a"))
        self.assertIsNotNone(self.store.authenticate("emp_a", "brand-new-1"))
        with patch.object(server, "LOGIN_ACCOUNT_LIMIT", 3):
            self.assertEqual([change("wrong-password", "brand-new-2") for _ in range(3)], [403, 403, 429])

    def test_new_executor_starts_afresh(self):
        emp, emp2 = self.users["emp_a"], self.users["emp_a2"]
        task = self.task("unit", assignee_id=emp["id"])
        self.assertTrue(task["direct_from_unit_head"])
        url = "/api/tasks/" + task["id"]
        self.assertEqual(self.call("PATCH", url, "emp_a", {"action": "request_reschedule", "new_date": "2027-02-01", "reason": "Болезнь"})[0], 200)
        self.assertEqual(self.call("PATCH", url, "emp_a", {"action": "submit"})[0], 200)
        # Saving the same executor changes nothing.
        self.assertTrue(self.call("PATCH", url, "admin", {"assignee_id": emp["id"]})[1]["review"])
        code, moved = self.call("PATCH", url, "admin", {"assignee_id": emp2["id"]})
        self.assertEqual(code, 200)
        self.assertEqual([moved[k] for k in ("review", "review_stage", "requested_date", "direct_from_unit_head", "reviewer_id")],
                         [False, "", "", False, None])
        self.sql("UPDATE tasks SET done = 1 WHERE id = ?", task["id"])
        self.assertEqual(self.call("PATCH", url, "admin", {"assignee_id": emp["id"]})[0], 409)

    def test_binding_keeps_imported_progress(self):
        self.store.merge_imported(self.users["admin"], [
            {"title": "Готовое", "date": "2027-01-15", "assignee": "Неизвестный Н.Н.", "done": True, "completion_ref": "акт №1"}])
        tid = self.sql("SELECT id FROM tasks WHERE title = 'Готовое'")[0][0]
        code, bound = self.call("PATCH", "/api/tasks/" + tid, "admin", {"assignee_id": self.users["emp_a"]["id"]})
        self.assertEqual((code, bound["done"], bound["needs_binding"]), (200, True, False))

    def test_unknown_executor_needs_binding(self):
        task = self.task(assignee="Неизвестный Н.Н.")
        self.assertTrue(task["needs_binding"])
        code, saved = self.call("PATCH", "/api/tasks/" + task["id"], "admin", {"title": "Иначе", "assignee_id": None})
        self.assertEqual((code, saved["needs_binding"]), (200, True))
        self.assertFalse(self.task(assignee="Все сотрудники")["needs_binding"])

    def test_shared_task_build_matches_a_personal_one(self):
        task = self.task(assignee_id=self.users["emp_a"]["id"], coassignee_ids=[self.users["emp_b"]["id"]])
        self.task(shared_scope="unit")
        private = self.task("emp_a", is_personal=True)
        self.store.add_question(self.users["admin"], task["id"], "Вопрос")
        self.store.add_question(self.users["emp_a"], task["id"], "Ответ")
        for step in range(2):
            for login, user in self.users.items():
                with self.subTest(login, step=step):
                    shared = self.store.list_tasks_for_user(user)
                    # A paged request does not use the shared build.
                    paged = json.loads(self.store.list_tasks_json_for_user(user, limit=100).decode("utf-8"))
                    self.assertEqual(json.loads(json.dumps(shared)), paged)
                    self.assertEqual(private["id"] in {t["id"] for t in shared}, login == "emp_a")
            self.store.mark_task_read(self.users["emp_b"], task["id"])
            self.store.update_task(self.users["admin"], task["id"], {"title": "Изменено"})

    def test_unexpected_error_is_a_json_500(self):
        with contextlib.redirect_stderr(io.StringIO()) as log:
            code, data = self.call("POST", "/api/tasks", "admin", {"title": "x", "assignee_id": [1]})
        self.assertEqual(code, 500)
        self.assertIn("detail", data)
        self.assertIn("Traceback", log.getvalue())

    def test_unknown_department_is_named_in_the_error(self):
        user = {"login": "new", "password": "long-enough", "full_name": "Новый", "department_id": 999}
        for method, path, body in (
            ("POST", "/api/users", user),
            ("PATCH", "/api/users/%d" % self.users["emp_a"]["id"], {"department_id": 999}),
            ("POST", "/api/departments", {"name": "Новый отдел", "parent_id": 999}),
        ):
            with self.subTest(path):
                code, data = self.call(method, path, "admin", body)
                self.assertEqual(code, 400)
                self.assertIn("не найден", data["detail"])


class LoginWindowTest(unittest.TestCase):
    def test_login_window_is_hidden_until_the_form_is_ready(self):
        import tkinter as tk
        import widget_client
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        try:
            states = []
            with patch.object(widget_client, "apply_win11_dark_titlebar", lambda win, dark: states.append(win.state())):
                widget_client.start_client(root, dict(widget_client.DEFAULT_CONFIG))
            self.assertEqual(states, ["withdrawn"])
            self.assertEqual(root.state(), "normal")
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
