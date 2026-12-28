"""End-to-end tests for SQLite storage, auth, RBAC, personal tasks, 2-stage workflow, and JSON migration."""
from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import threading
import unittest
import zipfile
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

import server
import storage


def _api(base_url: str, method: str, path: str, token: str = "", body=None, raw_body: bytes | None = None):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = raw_body
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = Request(base_url + path, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=5) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw and resp.headers.get_content_type() == "application/json" else raw)
    except HTTPError as err:
        raw = err.read().decode("utf-8")
        try:
            return err.code, json.loads(raw)
        except json.JSONDecodeError:
            return err.code, raw


def _make_sample_docx() -> bytes:
    xml = """<?xml version="1.0" encoding="UTF-8"?>
    <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:body>
        <w:tbl>
          <w:tr><w:tc><w:p><w:r><w:t>Отдел 1</w:t></w:r></w:p></w:tc></w:tr>
          <w:tr>
            <w:tc><w:p><w:r><w:t>1</w:t></w:r></w:p></w:tc>
            <w:tc><w:p><w:r><w:t>Подготовить план</w:t></w:r></w:p></w:tc>
            <w:tc><w:p><w:r><w:t>20.12.2026</w:t></w:r></w:p></w:tc>
            <w:tc><w:p><w:r><w:t>Иванов С.И.</w:t></w:r></w:p></w:tc>
            <w:tc><w:p><w:r><w:t>В работе</w:t></w:r></w:p></w:tc>
          </w:tr>
          <w:tr>
            <w:tc><w:p><w:r><w:t>2</w:t></w:r></w:p></w:tc>
            <w:tc><w:p><w:r><w:t>Неоднозначное поручение</w:t></w:r></w:p></w:tc>
            <w:tc><w:p><w:r><w:t>21.12.2026</w:t></w:r></w:p></w:tc>
            <w:tc><w:p><w:r><w:t>Петров</w:t></w:r></w:p></w:tc>
            <w:tc><w:p><w:r><w:t>На проверке</w:t></w:r></w:p></w:tc>
          </w:tr>
        </w:tbl>
      </w:body>
    </w:document>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", xml.encode("utf-8"))
    return buf.getvalue()


class ServerRBACWorkflowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "test.db")
        self.legacy_path = os.path.join(self.tmp.name, "server_tasks.json")
        legacy_data = [
            {
                "id": "leg-1",
                "title": "Старая задача с кириллицей",
                "date": "2026-12-20",
                "assignee": "Неизвестный С.С.",
                "project": "Архив",
                "done": False,
                "questions": [{"id": "q-1", "author": "Иванов", "text": "Старый вопрос", "created_at": "10.12.2026 10:00", "is_admin": False}],
            }
        ]
        with open(self.legacy_path, "w", encoding="utf-8") as f:
            json.dump(legacy_data, f, ensure_ascii=False)

        self.httpd, _gen, self.migration = server.create_server(
            host="127.0.0.1",
            port=0,
            db_path=self.db_path,
            legacy_json_path=self.legacy_path,
            admin_password="AdminStrongPassword1!",
        )
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

        # Login as admin and set up hierarchy: Unit -> Dept A & Dept B + users
        st, data = _api(self.base, "POST", "/api/login", body={"login": "admin", "password": "AdminStrongPassword1!"})
        self.assertEqual(st, 200)
        self.admin_tok = data["token"]

        st, dept_a = _api(self.base, "POST", "/api/departments", self.admin_tok, {"name": "Отдел А", "parent_id": 1})
        self.assertEqual(st, 201)
        st, dept_b = _api(self.base, "POST", "/api/departments", self.admin_tok, {"name": "Отдел Б", "parent_id": 1})
        self.assertEqual(st, 201)
        self.dept_a_id = dept_a["id"]
        self.dept_b_id = dept_b["id"]

        def make_user(login, full_name, role, dept_id, pwd):
            code, u = _api(self.base, "POST", "/api/users", self.admin_tok, {
                "login": login, "full_name": full_name, "role": role, "department_id": dept_id, "password": pwd
            })
            self.assertEqual(code, 201, u)
            c2, auth = _api(self.base, "POST", "/api/login", body={"login": login, "password": pwd})
            self.assertEqual(c2, 200)
            return u, auth["token"]

        self.unit_head, self.unit_tok = make_user("director", "Директор А.А.", "unit_head", 1, "PassDir1!")
        self.head_a, self.head_a_tok = make_user("head_a", "Начальник А.А.", "dept_head", self.dept_a_id, "PassHeadA1!")
        self.head_b, self.head_b_tok = make_user("head_b", "Начальник Б.Б.", "dept_head", self.dept_b_id, "PassHeadB1!")
        self.emp_a, self.emp_a_tok = make_user("ivanov", "Иванов С.И.", "employee", self.dept_a_id, "PassEmpA1!")
        self.emp_b, self.emp_b_tok = make_user("sidorov", "Сидоров П.П.", "employee", self.dept_b_id, "PassEmpB1!")
        # Two Petrovs for ambiguous FIO test
        self.petrov1, self.petrov1_tok = make_user("petrov1", "Петров А.А.", "employee", self.dept_a_id, "PassPet1!")
        make_user("petrov2", "Петров Б.Б.", "employee", self.dept_b_id, "PassPet2!")

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp.cleanup()

    def test_auth_and_web_panel_no_secret_leak(self) -> None:
        st, html_page = _api(self.base, "GET", "/")
        self.assertEqual(st, 200)
        self.assertNotIn("office-secret-2026", html_page)
        self.assertNotIn("AdminStrongPassword1!", html_page)
        self.assertIn("/assets/app.css", html_page)
        self.assertIn("/assets/app.js", html_page)

        st_css, css_body = _api(self.base, "GET", "/assets/app.css")
        self.assertEqual(st_css, 200)
        self.assertIn("--bg-app", css_body)
        self.assertIn('[data-theme="dark"]', css_body)

        st_js, js_body = _api(self.base, "GET", "/assets/app.js")
        self.assertEqual(st_js, 200)
        self.assertNotIn("AdminStrongPassword1!", js_body)
        self.assertIn("/api/login", js_body)

        st, _ = _api(self.base, "GET", "/api/tasks")
        self.assertEqual(st, 401)

        st, _ = _api(self.base, "POST", "/api/login", body={"login": "ivanov", "password": "wrong"})
        self.assertEqual(st, 401)

        st, _ = _api(self.base, "POST", "/api/logout", self.emp_a_tok)
        self.assertEqual(st, 200)
        st, _ = _api(self.base, "GET", "/api/me", self.emp_a_tok)
        self.assertEqual(st, 401)

    def test_legacy_json_migration_preserves_source_and_flags_unbound(self) -> None:
        self.assertEqual(self.migration["migrated"], 1)
        self.assertEqual(self.migration["needs_binding"], 1)
        self.assertTrue(os.path.exists(self.legacy_path))

        st, tasks = _api(self.base, "GET", "/api/tasks", self.admin_tok)
        self.assertEqual(st, 200)
        leg = next(t for t in tasks if t["id"] == "leg-1")
        self.assertTrue(leg["needs_binding"])
        self.assertEqual(leg["assignee"], "Неизвестный С.С.")
        self.assertEqual(len(leg["questions"]), 1)
        self.assertEqual(leg["questions"][0]["text"], "Старый вопрос")

        # Admin binds legacy task to Ivanov
        st, updated = _api(self.base, "PATCH", "/api/tasks/leg-1", self.admin_tok, {"assignee_id": self.emp_a["id"]})
        self.assertEqual(st, 200)
        self.assertFalse(updated["needs_binding"])
        self.assertEqual(updated["assignee_id"], self.emp_a["id"])

    def test_personal_task_invisible_to_everyone_else(self) -> None:
        st, ptask = _api(self.base, "POST", "/api/tasks", self.emp_a_tok, {
            "title": "Личное дело Иванова",
            "is_personal": True,
        })
        self.assertEqual(st, 200)
        self.assertTrue(ptask["is_personal"])
        pid = ptask["id"]

        # Owner sees it and can close it directly
        st, mine = _api(self.base, "GET", "/api/tasks", self.emp_a_tok)
        self.assertTrue(any(t["id"] == pid for t in mine))

        # Nobody else (dept_head, unit_head, admin) sees or can touch it
        for tok in (self.head_a_tok, self.unit_tok, self.admin_tok, self.emp_b_tok):
            st, lst = _api(self.base, "GET", "/api/tasks", tok)
            self.assertEqual(st, 200)
            self.assertFalse(any(t["id"] == pid for t in lst))
            st_p, _ = _api(self.base, "PATCH", f"/api/tasks/{pid}", tok, {"action": "start"})
            self.assertEqual(st_p, 403)
            st_d, _ = _api(self.base, "DELETE", f"/api/tasks/{pid}", tok)
            self.assertEqual(st_d, 403)

        # Owner completes personal task directly without manager review
        st, done_p = _api(self.base, "PATCH", f"/api/tasks/{pid}", self.emp_a_tok, {"action": "submit"})
        self.assertEqual(st, 200)
        self.assertTrue(done_p["done"])
        self.assertTrue(done_p["accepted"])

    def test_department_isolation_and_two_stage_workflow(self) -> None:
        # Head A creates task for Employee A
        st, t = _api(self.base, "POST", "/api/tasks", self.head_a_tok, {
            "title": "Отчёт отдела А",
            "assignee_id": self.emp_a["id"],
        })
        self.assertEqual(st, 200)
        tid = t["id"]

        # Head B and Employee B cannot see Dept A's task
        for tok in (self.head_b_tok, self.emp_b_tok):
            st, lst = _api(self.base, "GET", "/api/tasks", tok)
            self.assertFalse(any(x["id"] == tid for x in lst))

        # Employee A cannot delete manager-assigned task
        st, _ = _api(self.base, "DELETE", f"/api/tasks/{tid}", self.emp_a_tok)
        self.assertEqual(st, 403)

        # Stage 1: Employee A starts & submits -> goes to dept_head
        st, t = _api(self.base, "PATCH", f"/api/tasks/{tid}", self.emp_a_tok, {"action": "start"})
        self.assertEqual(st, 200)
        self.assertTrue(t["in_progress"])
        st, t = _api(self.base, "PATCH", f"/api/tasks/{tid}", self.emp_a_tok, {"action": "submit"})
        self.assertEqual(st, 200)
        self.assertTrue(t["review"])
        self.assertEqual(t["review_stage"], "dept_head")

        # Employee A cannot self-accept
        st, _ = _api(self.base, "PATCH", f"/api/tasks/{tid}", self.emp_a_tok, {"action": "accept"})
        self.assertEqual(st, 403)

        # Head A accepts -> escalates to Stage 2 (unit_head)!
        st, t = _api(self.base, "PATCH", f"/api/tasks/{tid}", self.head_a_tok, {"action": "accept"})
        self.assertEqual(st, 200)
        self.assertFalse(t["done"])
        self.assertTrue(t["review"])
        self.assertEqual(t["review_stage"], "unit_head")

        # Head A cannot accept Stage 2
        st, _ = _api(self.base, "PATCH", f"/api/tasks/{tid}", self.head_a_tok, {"action": "accept"})
        self.assertEqual(st, 403)

        # Unit Head returns with empty reason -> 409; with reason -> returned + message
        st, _ = _api(self.base, "PATCH", f"/api/tasks/{tid}", self.unit_tok, {"action": "return", "reason": "  "})
        self.assertEqual(st, 409)
        st, t = _api(self.base, "PATCH", f"/api/tasks/{tid}", self.unit_tok, {"action": "return", "reason": "Уточнить цифры"})
        self.assertEqual(st, 200)
        self.assertTrue(t["returned"])
        self.assertTrue(any("На доработку: Уточнить цифры" in q["text"] for q in t["questions"]))

        # Resubmit -> Head A accepts -> Unit Head accepts finally
        _api(self.base, "PATCH", f"/api/tasks/{tid}", self.emp_a_tok, {"action": "submit"})
        _api(self.base, "PATCH", f"/api/tasks/{tid}", self.head_a_tok, {"action": "accept"})
        st, t = _api(self.base, "PATCH", f"/api/tasks/{tid}", self.unit_tok, {"action": "accept"})
        self.assertEqual(st, 200)
        self.assertTrue(t["done"])
        self.assertTrue(t["accepted"])

        # History recorded every transition
        st, hist = _api(self.base, "GET", f"/api/tasks/{tid}/history", self.unit_tok)
        self.assertEqual(st, 200)
        actions = [h["action"] for h in hist]
        self.assertIn("return", actions)
        self.assertEqual(actions[-1], "accept")

    def test_direct_assignment_from_unit_head_and_manager_own_tasks(self) -> None:
        # Unit Head assigns directly to Employee A
        st, dt = _api(self.base, "POST", "/api/tasks", self.unit_tok, {
            "title": "Срочно сверху",
            "assignee_id": self.emp_a["id"],
        })
        self.assertEqual(st, 200)
        self.assertTrue(dt["direct_from_unit_head"])
        did = dt["id"]

        # Dept Head A sees the direct task
        st, head_tasks = _api(self.base, "GET", "/api/tasks", self.head_a_tok)
        self.assertTrue(any(t["id"] == did for t in head_tasks))

        # Employee A submits -> goes straight to unit_head
        st, dt = _api(self.base, "PATCH", f"/api/tasks/{did}", self.emp_a_tok, {"action": "submit"})
        self.assertEqual(st, 200)
        self.assertEqual(dt["review_stage"], "unit_head")

        # Dept Head A cannot accept direct assignment from above
        st, _ = _api(self.base, "PATCH", f"/api/tasks/{did}", self.head_a_tok, {"action": "accept"})
        self.assertEqual(st, 403)

        # Unit Head accepts it directly
        st, dt = _api(self.base, "PATCH", f"/api/tasks/{did}", self.unit_tok, {"action": "accept"})
        self.assertEqual(st, 200)
        self.assertTrue(dt["done"])

        # Dept Head's own task must be accepted by Unit Head (not self)
        st, ht = _api(self.base, "POST", "/api/tasks", self.head_a_tok, {
            "title": "Задача начальника отдела",
            "assignee_id": self.head_a["id"],
        })
        self.assertEqual(st, 200)
        st, ht = _api(self.base, "PATCH", f"/api/tasks/{ht['id']}", self.head_a_tok, {"action": "submit"})
        self.assertEqual(st, 200)
        self.assertEqual(ht["review_stage"], "unit_head")
        st, _ = _api(self.base, "PATCH", f"/api/tasks/{ht['id']}", self.head_a_tok, {"action": "accept"})
        self.assertEqual(st, 403)
        st, ht = _api(self.base, "PATCH", f"/api/tasks/{ht['id']}", self.unit_tok, {"action": "accept"})
        self.assertEqual(st, 200)
        self.assertTrue(ht["done"])

        # Unit Head's own task closes directly by themselves
        st, ut = _api(self.base, "POST", "/api/tasks", self.unit_tok, {
            "title": "Задача директора",
            "assignee_id": self.unit_head["id"],
        })
        self.assertEqual(st, 200)
        st, ut = _api(self.base, "PATCH", f"/api/tasks/{ut['id']}", self.unit_tok, {"action": "submit"})
        self.assertEqual(st, 200)
        self.assertTrue(ut["done"])
        self.assertTrue(ut["accepted"])

    def test_docx_import_rbac_and_ambiguous_fio(self) -> None:
        docx = _make_sample_docx()
        # Employee is forbidden to import DOCX
        st, _ = _api(self.base, "POST", "/api/import-docx?replace=false", self.emp_a_tok, raw_body=docx)
        self.assertEqual(st, 403)

        # Unit head imports DOCX: Ivanov binds cleanly, ambiguous 'Петров' gets needs_binding=True
        st, res = _api(self.base, "POST", "/api/import-docx?replace=false", self.unit_tok, raw_body=docx)
        self.assertEqual(st, 200)
        self.assertEqual(res["added"], 2)
        self.assertEqual(res["needs_binding"], 1)

        st, all_t = _api(self.base, "GET", "/api/tasks", self.unit_tok)
        by_title = {t["title"]: t for t in all_t}
        self.assertEqual(by_title["Подготовить план"]["assignee_id"], self.emp_a["id"])
        self.assertFalse(by_title["Подготовить план"]["needs_binding"])
        self.assertIsNone(by_title["Неоднозначное поручение"]["assignee_id"])
        self.assertTrue(by_title["Неоднозначное поручение"]["needs_binding"])

    def test_attachments_limits_security_archive_and_cleanup(self) -> None:
        # Unit-check 50 MiB limit directly without allocating huge HTTP body
        with self.assertRaises(ValueError):
            storage.validate_attachment("big.txt", b"a" * (storage.MAX_ATTACHMENT_BYTES + 1))

        # Head A creates a task for Ivanov
        st, task = _api(self.base, "POST", "/api/tasks", self.head_a_tok, {
            "title": "Квартальный отчёт отдела",
            "assignee_id": self.emp_a["id"],
        })
        self.assertEqual(st, 200)
        tid = task["id"]

        def upload(tok: str, fname: str, raw: bytes):
            req = Request(
                f"{self.base}/api/tasks/{tid}/attachments",
                data=raw,
                headers={
                    "Authorization": f"Bearer {tok}",
                    "X-Filename": quote(fname),
                    "Content-Type": "application/octet-stream",
                },
                method="POST",
            )
            try:
                with urlopen(req, timeout=5) as resp:
                    return resp.status, json.loads(resp.read().decode("utf-8"))
            except HTTPError as err:
                return err.code, json.loads(err.read().decode("utf-8"))

        # Blocked files: .exe, mismatched magic bytes, path traversal
        self.assertEqual(upload(self.emp_a_tok, "virus.exe", b"MZ\x90\x00")[0], 400)
        self.assertEqual(upload(self.emp_a_tok, "fake.png", b"#!/bin/sh\necho hi")[0], 400)
        self.assertEqual(upload(self.emp_a_tok, "../../escape.txt", b"hello")[0], 400)

        # Dept B cannot upload to Dept A's task
        self.assertEqual(upload(self.emp_b_tok, "note.txt", b"secret")[0], 403)

        # Upload 5 valid files across requested categories (Word, Excel, PDF, PNG, TXT)
        samples = [
            ("отчёт.docx", _make_sample_docx()),
            ("таблица.xlsx", b"PK\x03\x04fake-xlsx-body"),
            ("акт.pdf", b"%PDF-1.7\n%test\n"),
            ("схема.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 16),
            ("пояснение.txt", "Комментарий к задаче".encode("utf-8")),
        ]
        uploaded_ids = []
        for fname, raw in samples:
            c, att = upload(self.emp_a_tok, fname, raw)
            self.assertEqual(c, 201, att)
            self.assertEqual(att["original_name"], fname)
            uploaded_ids.append(att["id"])

        # 6th file rejected (max 5 files per task)
        c6, err6 = upload(self.emp_a_tok, "шестой.zip", b"PK\x03\x04extra")
        self.assertEqual(c6, 400)
        self.assertIn("5", err6["detail"])

        # Download single attachment & check IDOR protection
        req_dl = Request(f"{self.base}/api/attachments/{uploaded_ids[4]}", headers={"Authorization": f"Bearer {self.head_a_tok}"})
        with urlopen(req_dl, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.read(), "Комментарий к задаче".encode("utf-8"))
            self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")

        with self.assertRaises(HTTPError) as ctx:
            urlopen(Request(f"{self.base}/api/attachments/{uploaded_ids[4]}", headers={"Authorization": f"Bearer {self.emp_b_tok}"}), timeout=5)
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()

        # Download task ZIP archive (named after task + contains description + all 5 files)
        req_arc = Request(f"{self.base}/api/tasks/{tid}/archive", headers={"Authorization": f"Bearer {self.head_a_tok}"})
        with urlopen(req_arc, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            cd = resp.headers.get("Content-Disposition", "")
            self.assertIn(quote("Квартальный отчёт отдела.zip", safe=""), cd)
            arc_bytes = resp.read()

        with zipfile.ZipFile(io.BytesIO(arc_bytes), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("описание_задачи.txt", names)
            desc_text = zf.read("описание_задачи.txt").decode("utf-8")
            self.assertIn("Квартальный отчёт отдела", desc_text)
            for fname, raw in samples:
                self.assertIn(f"файлы/{fname}", names)
                self.assertEqual(zf.read(f"файлы/{fname}"), raw)

        # Dept B cannot download archive
        with self.assertRaises(HTTPError) as ctx2:
            urlopen(Request(f"{self.base}/api/tasks/{tid}/archive", headers={"Authorization": f"Bearer {self.emp_b_tok}"}), timeout=5)
        self.assertEqual(ctx2.exception.code, 403)
        ctx2.exception.close()

        # Soft-archiving preserves all 5 stored files on disk; permanent delete by unit_head removes them
        uploads_dir = self.httpd.store.uploads_dir
        self.assertEqual(len(os.listdir(uploads_dir)), 5)
        st_arc, res_arc = _api(self.base, "DELETE", f"/api/tasks/{tid}", self.head_a_tok)
        self.assertEqual(st_arc, 200)
        self.assertEqual(res_arc.get("status"), "archived")
        self.assertEqual(len(os.listdir(uploads_dir)), 5)

        # Dept head cannot permanently delete archived task (403); unit_head can
        st_forb, _ = _api(self.base, "DELETE", f"/api/tasks/{tid}?permanent=true", self.head_a_tok)
        self.assertEqual(st_forb, 403)
        st_perm, res_perm = _api(self.base, "DELETE", f"/api/tasks/{tid}?permanent=true", self.unit_tok)
        self.assertEqual(st_perm, 200)
        self.assertEqual(res_perm.get("status"), "deleted")
        self.assertEqual(len(os.listdir(uploads_dir)), 0)

    def test_soft_archive_restore_and_online_backup(self) -> None:
        import sqlite3

        st, task = _api(self.base, "POST", "/api/tasks", self.head_a_tok, {
            "title": "Архивируемая задача",
            "assignee_id": self.emp_a["id"],
        })
        self.assertEqual(st, 200)
        tid = task["id"]

        # Attach a file so backup includes server_uploads/
        req_up = Request(
            f"{self.base}/api/tasks/{tid}/attachments",
            data=b"backup-check-text",
            headers={"Authorization": f"Bearer {self.emp_a_tok}", "X-Filename": quote("чек.txt")},
            method="POST",
        )
        with urlopen(req_up, timeout=5) as resp:
            self.assertEqual(resp.status, 201)

        # Archive task
        st, res = _api(self.base, "DELETE", f"/api/tasks/{tid}", self.head_a_tok)
        self.assertEqual(st, 200)
        self.assertEqual(res["status"], "archived")

        # Hidden from active list, visible in archived=only
        _, active = _api(self.base, "GET", "/api/tasks", self.head_a_tok)
        self.assertFalse(any(t["id"] == tid for t in active))
        _, archived = _api(self.base, "GET", "/api/tasks?archived=only", self.head_a_tok)
        self.assertTrue(any(t["id"] == tid for t in archived))

        # Restore task
        st, restored = _api(self.base, "PATCH", f"/api/tasks/{tid}", self.head_a_tok, {"action": "restore"})
        self.assertEqual(st, 200)
        self.assertFalse(restored["archived"])
        _, active2 = _api(self.base, "GET", "/api/tasks", self.head_a_tok)
        self.assertTrue(any(t["id"] == tid for t in active2))

        # History contains archived & restored
        _, hist = _api(self.base, "GET", f"/api/tasks/{tid}/history", self.head_a_tok)
        actions = [h["action"] for h in hist]
        self.assertIn("archived", actions)
        self.assertIn("restored", actions)

        # Online backup RBAC: employee and dept_head -> 403
        for tok in (self.emp_a_tok, self.head_a_tok):
            with self.assertRaises(HTTPError) as ctx:
                urlopen(Request(f"{self.base}/api/admin/backup", headers={"Authorization": f"Bearer {tok}"}), timeout=5)
            self.assertEqual(ctx.exception.code, 403)
            ctx.exception.close()

        # Admin downloads valid backup ZIP with working SQLite DB + uploads + manifest
        with urlopen(Request(f"{self.base}/api/admin/backup", headers={"Authorization": f"Bearer {self.admin_tok}"}), timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            bbytes = resp.read()

        with zipfile.ZipFile(io.BytesIO(bbytes), "r") as zf:
            names = zf.namelist()
            self.assertIn("backup_manifest.json", names)
            self.assertIn("server_tasks.db", names)
            self.assertTrue(any(n.startswith("server_uploads/") for n in names))
            manifest = json.loads(zf.read("backup_manifest.json").decode("utf-8"))
            self.assertGreaterEqual(manifest["counts"]["attachments"], 1)
            # Extract backed-up DB and verify integrity via sqlite3
            db_check_path = os.path.join(self.tmp.name, "restored_check.db")
            with open(db_check_path, "wb") as f:
                f.write(zf.read("server_tasks.db"))
            conn = sqlite3.connect(db_check_path)
            try:
                cnt = conn.execute("SELECT COUNT(*) FROM tasks WHERE id = ?", (tid,)).fetchone()[0]
                self.assertEqual(cnt, 1)
            finally:
                conn.close()

    def test_coassignees_and_reschedule_approval(self) -> None:
        # Head A cannot add co-assignee from Dept B (403)
        st_forb, _ = _api(self.base, "POST", "/api/tasks", self.head_a_tok, {
            "title": "Чужой соисполнитель",
            "assignee_id": self.emp_a["id"],
            "coassignee_ids": [self.emp_b["id"]],
        })
        self.assertEqual(st_forb, 403)

        # Head A creates task with lead Ivanov + co-assignee Petrov1 (Dept A)
        st, task = _api(self.base, "POST", "/api/tasks", self.head_a_tok, {
            "title": "Совместная задача отдела А",
            "date": "2026-12-20",
            "assignee_id": self.emp_a["id"],
            "coassignee_ids": [self.petrov1["id"], self.emp_a["id"]],  # duplicate lead ignored
        })
        self.assertEqual(st, 200)
        tid = task["id"]
        self.assertEqual(task["coassignee_ids"], [self.petrov1["id"]])
        self.assertEqual(task["coassignees"], ["Петров А.А."])

        # Co-assignee sees the task, cannot delete it, can start & request reschedule
        st, co_tasks = _api(self.base, "GET", "/api/tasks", self.petrov1_tok)
        self.assertTrue(any(t["id"] == tid for t in co_tasks))
        self.assertEqual(_api(self.base, "DELETE", f"/api/tasks/{tid}", self.petrov1_tok)[0], 403)

        st, started = _api(self.base, "PATCH", f"/api/tasks/{tid}", self.petrov1_tok, {"action": "start"})
        self.assertEqual(st, 200)
        self.assertTrue(started["in_progress"])

        # Reschedule validation: missing reason -> 409; bad date -> 409
        self.assertEqual(_api(self.base, "PATCH", f"/api/tasks/{tid}", self.petrov1_tok, {
            "action": "request_reschedule", "new_date": "2026-12-28", "reason": "  "
        })[0], 409)
        self.assertEqual(_api(self.base, "PATCH", f"/api/tasks/{tid}", self.petrov1_tok, {
            "action": "request_reschedule", "new_date": "not-a-date", "reason": "Ждём данные"
        })[0], 409)

        # Valid reschedule request from co-assignee
        st, req_t = _api(self.base, "PATCH", f"/api/tasks/{tid}", self.petrov1_tok, {
            "action": "request_reschedule", "new_date": "2026-12-28", "reason": "Ждём данные смежников"
        })
        self.assertEqual(st, 200)
        self.assertEqual(req_t["requested_date"], "2026-12-28")
        self.assertEqual(req_t["date"], "2026-12-20")

        # Employee cannot self-approve reschedule (403)
        self.assertEqual(_api(self.base, "PATCH", f"/api/tasks/{tid}", self.emp_a_tok, {"action": "approve_reschedule"})[0], 403)

        # Head A rejects first -> date stays 2026-12-20
        st, rej_t = _api(self.base, "PATCH", f"/api/tasks/{tid}", self.head_a_tok, {
            "action": "reject_reschedule", "reason": "Срок критичен"
        })
        self.assertEqual(st, 200)
        self.assertEqual(rej_t["date"], "2026-12-20")
        self.assertEqual(rej_t["requested_date"], "")

        # Ivanov requests again -> Head A approves -> date updates to 2026-12-25
        _api(self.base, "PATCH", f"/api/tasks/{tid}", self.emp_a_tok, {
            "action": "request_reschedule", "new_date": "2026-12-25", "reason": "Уточнение расчётов"
        })
        st, app_t = _api(self.base, "PATCH", f"/api/tasks/{tid}", self.head_a_tok, {"action": "approve_reschedule"})
        self.assertEqual(st, 200)
        self.assertEqual(app_t["date"], "2026-12-25")
        self.assertEqual(app_t["requested_date"], "")

        # Co-assignee submits common result for the whole task
        st, sub_t = _api(self.base, "PATCH", f"/api/tasks/{tid}", self.petrov1_tok, {"action": "submit"})
        self.assertEqual(st, 200)
        self.assertTrue(sub_t["review"])

        # History contains all reschedule events
        _, hist = _api(self.base, "GET", f"/api/tasks/{tid}/history", self.head_a_tok)
        actions = [h["action"] for h in hist]
        for expected in ("reschedule_requested", "reschedule_rejected", "reschedule_approved"):
            self.assertIn(expected, actions)

        # Direct assignment from Unit Head: only Unit Head can approve reschedule (Dept Head -> 403)
        _, dt = _api(self.base, "POST", "/api/tasks", self.unit_tok, {
            "title": "Прямая задача с переносом",
            "date": "2026-12-20",
            "assignee_id": self.emp_a["id"],
        })
        _api(self.base, "PATCH", f"/api/tasks/{dt['id']}", self.emp_a_tok, {
            "action": "request_reschedule", "new_date": "2026-12-29", "reason": "Согласование"
        })
        self.assertEqual(_api(self.base, "PATCH", f"/api/tasks/{dt['id']}", self.head_a_tok, {"action": "approve_reschedule"})[0], 403)
        st_ok, dt2 = _api(self.base, "PATCH", f"/api/tasks/{dt['id']}", self.unit_tok, {"action": "approve_reschedule"})
        self.assertEqual(st_ok, 200)
        self.assertEqual(dt2["date"], "2026-12-29")

    def test_reports_export_docx_and_csv_security(self) -> None:
        import xml.etree.ElementTree as ET

        # Create tasks in Dept A (including formula-like title), Dept B, and a personal task
        _api(self.base, "POST", "/api/tasks", self.head_a_tok, {
            "title": "=SUM(1,2) Отчёт А",
            "date": "2026-12-20",
            "assignee_id": self.emp_a["id"],
            "coassignee_ids": [self.petrov1["id"]],
        })
        _api(self.base, "POST", "/api/tasks", self.head_b_tok, {
            "title": "Секрет отдела Б",
            "date": "2026-12-21",
            "assignee_id": self.emp_b["id"],
        })
        _api(self.base, "POST", "/api/tasks", self.head_a_tok, {
            "title": "Личное дело начальника",
            "date": "2026-12-20",
            "is_personal": True,
        })

        # Employee is forbidden to export organizational reports (403)
        with self.assertRaises(HTTPError) as ctx:
            urlopen(Request(f"{self.base}/api/reports/export?format=csv", headers={"Authorization": f"Bearer {self.emp_a_tok}"}), timeout=5)
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()

        # Dept Head A exports CSV: UTF-8 BOM, formula escaped, no Dept B, no personal tasks
        with urlopen(Request(f"{self.base}/api/reports/export?format=csv", headers={"Authorization": f"Bearer {self.head_a_tok}"}), timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            raw_csv = resp.read()
        self.assertTrue(raw_csv.startswith(b"\xef\xbb\xbf"))
        csv_text = raw_csv.decode("utf-8-sig")
        self.assertIn("'=SUM(1,2) Отчёт А", csv_text)
        self.assertIn("Петров А.А.", csv_text)
        self.assertNotIn("Секрет отдела Б", csv_text)
        self.assertNotIn("Личное дело начальника", csv_text)

        # Unit Head exports DOCX with date filter: valid OOXML, parses cleanly, includes Dept A & B, excludes personal
        with urlopen(Request(
            f"{self.base}/api/reports/export?format=docx&date_from=2026-12-20&date_to=2026-12-21",
            headers={"Authorization": f"Bearer {self.unit_tok}"},
        ), timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            raw_docx = resp.read()

        with zipfile.ZipFile(io.BytesIO(raw_docx), "r") as zf:
            names = set(zf.namelist())
            self.assertEqual(names, {"[Content_Types].xml", "_rels/.rels", "word/document.xml"})
            doc_xml = zf.read("word/document.xml")
            ET.fromstring(doc_xml)  # must be strictly well-formed XML
            doc_str = doc_xml.decode("utf-8")
            self.assertIn("Отчёт по поручениям", doc_str)
            self.assertIn("Отчёт А", doc_str)
            self.assertIn("Секрет отдела Б", doc_str)
            self.assertNotIn("Личное дело начальника", doc_str)

    def test_role_targeted_notifications(self):
        store = self.httpd.store
        head_a = store.get_user_by_token(self.head_a_tok)
        emp_a = store.get_user_by_token(self.emp_a_tok)
        unit = store.get_user_by_token(self.unit_tok)
        emp_b = store.get_user_by_token(self.emp_b_tok)
        assert head_a and emp_a and unit and emp_b

        # Personal task never produces notifications
        personal, p_ev = store.create_task(emp_a, {"title": "Личная заметка", "date": "2026-12-22", "is_personal": True})
        self.assertIsNone(p_ev)
        self.assertEqual(store.get_task_notification_targets(emp_a, personal["id"]), [])

        # Work task assigned by dept_head -> notifies assignee, not actor or other dept
        task, ev_create = store.create_task(
            head_a, {"title": "Подготовить справку", "date": "2026-12-22", "assignee_id": emp_a["id"]}
        )
        self.assertIsNotNone(ev_create)
        self.assertEqual(ev_create["kind"], "task_assigned")
        self.assertEqual(ev_create["notify_user_ids"], [emp_a["id"]])
        self.assertNotIn(emp_b["id"], ev_create["notify_user_ids"])

        # Submit by employee -> notifies dept_head
        _, ev_sub = store.update_task(emp_a, task["id"], {}, action="submit")
        self.assertEqual(ev_sub["kind"], "task_submitted")
        self.assertIn(head_a["id"], ev_sub["notify_user_ids"])
        self.assertNotIn(emp_a["id"], ev_sub["notify_user_ids"])

        # Return by dept_head -> notifies employee with reason
        _, ev_ret = store.update_task(head_a, task["id"], {}, action="return", reason="Уточнить цифры")
        self.assertEqual(ev_ret["kind"], "task_returned")
        self.assertEqual(ev_ret["reason"], "Уточнить цифры")
        self.assertEqual(ev_ret["notify_user_ids"], [emp_a["id"]])

        # Resubmit -> stage1 accept by dept_head notifies unit_head + employee -> final accept notifies employee
        store.update_task(emp_a, task["id"], {}, action="submit")
        _, ev_st1 = store.update_task(head_a, task["id"], {}, action="accept")
        self.assertEqual(ev_st1["kind"], "task_stage1_approved")
        self.assertIn(unit["id"], ev_st1["notify_user_ids"])
        self.assertIn(emp_a["id"], ev_st1["notify_user_ids"])

        _, ev_ok = store.update_task(unit, task["id"], {}, action="accept")
        self.assertEqual(ev_ok["kind"], "task_approved")
        self.assertIn(emp_a["id"], ev_ok["notify_user_ids"])
        self.assertNotIn(unit["id"], ev_ok["notify_user_ids"])

        # Question targets only task participants (never unrelated emp_b)
        q_targets = store.get_task_notification_targets(emp_a, task["id"])
        self.assertIn(head_a["id"], q_targets)
        self.assertNotIn(emp_a["id"], q_targets)
        self.assertNotIn(emp_b["id"], q_targets)

        # Reassignment removes task from old assignee (even if old assignee originally created it)
        emp_task, _ = store.create_task(emp_a, {"title": "Передать другому", "date": "2026-12-23"})
        self.assertTrue(any(t["id"] == emp_task["id"] for t in store.list_tasks_for_user(emp_a, only_mine=True)))
        _, ev_re = store.update_task(unit, emp_task["id"], {"assignee_id": emp_b["id"]})
        self.assertEqual(ev_re["kind"], "task_assigned")
        self.assertEqual(ev_re["notify_user_ids"], [emp_b["id"]])
        self.assertFalse(any(t["id"] == emp_task["id"] for t in store.list_tasks_for_user(emp_a, only_mine=False)))
        self.assertTrue(any(t["id"] == emp_task["id"] for t in store.list_tasks_for_user(emp_b, only_mine=True)))

    def test_word_fio_coassignees_completion_ref_and_monthly_report(self):
        # 1. Smart FIO extraction strips titles/ranks/parentheses and splits multiple people into lead + coassignees
        self.assertEqual(server.extract_assignees_from_text("Инженер Иванов С.И. (работники отдела)"), ["Иванов С.И."])
        self.assertEqual(server.extract_assignees_from_text("Инж. Петров И.В."), ["Петров И.В."])
        self.assertEqual(
            server.extract_assignees_from_text("Ст. л-т. Петров И.В.\nибешник, пт-т Иванов С.А."),
            ["Петров И.В.", "Иванов С.А."],
        )

        # 2. Build a synthetic DOCX matching the user's exact table layout (including continuation row)
        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:tbl>'
            '<w:tr><w:tc><w:p><w:r><w:t>№ п.п.</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>Мероприятия</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>Срок проведения</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>Ответственные за выполнение</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>Отметка об исполнении</w:t></w:r></w:p></w:tc></w:tr>'
            '<w:tr><w:tc><w:p><w:r><w:t>1</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>Мероприятие 1</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>До 26 ноября 2026</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>Инженер Иванов С.И. (работники отдела)</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t></w:t></w:r></w:p></w:tc></w:tr>'
            '<w:tr><w:tc><w:p><w:r><w:t>2</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>Мероприятие 2</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>До 25 октября 2026</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>Ст. л-т. Петров А.А.</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>ибешник, пт-т Сидоров Б.Б.</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>Акт №15</w:t></w:r></w:p></w:tc></w:tr>'
            '</w:tbl></w:body></w:document>'
        )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
        parsed = server.parse_docx_tasks(buf.getvalue())
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["assignee"], "Иванов С.И.")
        self.assertEqual(parsed[0]["coassignee_names"], [])
        self.assertEqual(parsed[1]["assignee"], "Петров А.А.")
        self.assertEqual(parsed[1]["coassignee_names"], ["Сидоров Б.Б."])
        self.assertEqual(parsed[1]["completion_ref"], "Акт №15")

        # 3. Employee can save completion_ref on their own task, and monthly DOCX report outputs exact 4-column table
        store = self.httpd.store
        head_a = store.get_user_by_token(self.head_a_tok)
        emp_a = store.get_user_by_token(self.emp_a_tok)
        assert head_a and emp_a
        t1, _ = store.create_task(head_a, {"title": "Сдать акт сверки", "date": "2026-11-18", "assignee_id": emp_a["id"]})
        t2, _ = store.create_task(head_a, {"title": "Декабрьский отчёт", "date": "2026-12-10", "assignee_id": emp_a["id"]})
        updated, _ = store.update_task(emp_a, t1["id"], {"completion_ref": "Дело №4-15, л. 23"})
        self.assertEqual(updated["completion_ref"], "Дело №4-15, л. 23")

        # Also verify HTTP PATCH saves completion_ref on submit (allowed set in server.py)
        patch_req = Request(
            f"{self.base}/api/tasks/{t2['id']}",
            data=json.dumps({"action": "submit", "completion_ref": "Акт №77 от 18.12.2026"}).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.emp_a_tok}", "Content-Type": "application/json"},
            method="PATCH",
        )
        with urlopen(patch_req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            sub_res = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(sub_res["review"])
        self.assertEqual(sub_res["completion_ref"], "Акт №77 от 18.12.2026")

        # Request report strictly for November 2026
        with urlopen(Request(
            f"{self.base}/api/reports/export?format=docx&month=2026-11",
            headers={"Authorization": f"Bearer {self.head_a_tok}"},
        ), timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            raw_docx = resp.read()
        with zipfile.ZipFile(io.BytesIO(raw_docx), "r") as zf:
            doc_str = zf.read("word/document.xml").decode("utf-8")
        self.assertIn("Ноябрь 2026", doc_str)
        self.assertIn("Дата", doc_str)
        self.assertIn("Поручение", doc_str)
        self.assertIn("Исполнитель", doc_str)
        self.assertIn("Реквизит выполнения", doc_str)
        self.assertIn("Сдать акт сверки", doc_str)
        self.assertIn("Дело №4-15, л. 23", doc_str)
        self.assertNotIn("Декабрьский отчёт", doc_str)

    @unittest.skipUnless(shutil.which("openssl"), "OpenSSL CLI required to sign temporary test releases")
    def test_client_update_distribution_security_and_sha256(self):
        import hashlib
        from test_update_security import fake_pe, make_keys, signed_release, package_release
        import update_security

        path = "/api/admin/client-update?arch=x64&version=7.3.0"
        status, initial = _api(self.base, "GET", "/api/client/update?arch=x64", self.emp_a_tok)
        self.assertEqual(status, 200)
        self.assertFalse(initial["available"])
        raw = fake_pe()
        private, public = make_keys(self.tmp.name)
        manifest, signature = signed_release(raw, "x64", "7.3.0", private)
        package = package_release(raw, manifest, signature)
        for token in (self.emp_a_tok, self.unit_tok):
            status, _ = _api(self.base, "POST", path, token, raw_body=package)
            self.assertEqual(status, 403)
        status, _ = _api(self.base, "POST", path, self.admin_tok, raw_body=b"MZ" + b"0" * 2048)
        self.assertEqual(status, 400)
        status, _ = _api(self.base, "POST", path, self.admin_tok,
                         raw_body=package_release(raw[:-1] + b"x", manifest, signature))
        self.assertEqual(status, 400)
        status, up_info = _api(self.base, "POST", path, self.admin_tok, raw_body=package)
        self.assertEqual(status, 201)
        self.assertTrue(up_info["available"])
        self.assertEqual(up_info["version"], "7.3.0")
        self.assertEqual(up_info["sha256"], hashlib.sha256(raw).hexdigest())
        update_security.verify_info(up_info, public, "x64")
        status, _ = _api(self.base, "POST", path, self.admin_tok, raw_body=package)
        self.assertEqual(status, 400)  # same version cannot replace an already published package
        status, emp_info = _api(self.base, "GET", "/api/client/update?arch=x64", self.emp_a_tok)
        self.assertEqual(status, 200)
        self.assertTrue(emp_info["available"])
        release = update_security.verify_info(emp_info, public, "x64")
        with urlopen(Request(f"{self.base}/api/client/update/download?arch=x64", headers={"Authorization": f"Bearer {self.emp_a_tok}"}), timeout=5) as resp:
            dl_bytes = resp.read()
        self.assertEqual(dl_bytes, raw)
        update_security.verify_payload(dl_bytes, release)
        # A local disk modification cannot be downloaded by even an older client.
        with open(os.path.join(self.httpd.store.updates_dir, emp_info["filename"]), "r+b") as f:
            f.seek(-1, os.SEEK_END)
            f.write(b"x")
        with self.assertRaises(HTTPError) as ctx:
            urlopen(Request(f"{self.base}/api/client/update/download?arch=x64", headers={"Authorization": f"Bearer {self.emp_a_tok}"}), timeout=5)
        self.assertEqual(ctx.exception.code, 404)
        ctx.exception.close()

    def test_org_management_and_plan_deadlines(self):
        # 1. Word plan header ('январь 2027 года') + weekly + monthly + fallback deadlines
        self.assertEqual(server.parse_ru_dates_for_plan("До 13 января", 2027, 1), ["2027-01-13"])
        self.assertEqual(server.parse_ru_dates_for_plan("До 20 января (по состоянию на 1 января текущего года)", 2027, 1), ["2027-01-20"])
        self.assertEqual(server.parse_ru_dates_for_plan("Еженедельно по пятницам", 2027, 1), ["2027-01-01", "2027-01-08", "2027-01-15", "2027-01-22", "2027-01-29"])
        self.assertEqual(server.parse_ru_dates_for_plan("Еженедельно", 2027, 1), ["2027-01-01", "2027-01-08", "2027-01-15", "2027-01-22", "2027-01-29"])
        self.assertEqual(server.parse_ru_dates_for_plan("В течение месяца", 2027, 1), ["2027-01-31"])
        self.assertEqual(server.parse_ru_dates_for_plan("В течении месяца", 2027, 1), ["2027-01-31"])
        self.assertEqual(server.parse_ru_dates_for_plan("Постоянно", 2027, 1), ["2027-01-31"])
        self.assertEqual(server.parse_ru_dates_for_plan("В необходимых случаях", 2027, 1), ["2027-01-31"])
        self.assertEqual(server.parse_ru_dates_for_plan("Ежемесячно, последний рабочий день месяца", 2027, 1), ["2027-01-29"])
        self.assertEqual(server.parse_ru_dates_for_plan("Январь-февраль", 2027, 1), ["2027-02-28"])

        # Synthetic DOCX with header 'ПЛАН работы подразделения на январь 2027 года'
        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
            '<w:p><w:r><w:t>ПЛАН работы подразделения на январь 2027 года</w:t></w:r></w:p>'
            '<w:tbl>'
            '<w:tr><w:tc><w:p><w:r><w:t>№</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>Мероприятия</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>Срок проведения</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>Ответственные за выполнение</w:t></w:r></w:p></w:tc></w:tr>'
            '<w:tr><w:tc><w:p><w:r><w:t>1</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>Еженедельный контроль</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>Еженедельно (по пятницам)</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>Инж. Петров И.В.</w:t></w:r></w:p></w:tc></w:tr>'
            '<w:tr><w:tc><w:p><w:r><w:t>2</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>Месячное мероприятие</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>В течение месяца</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>Инж. Петров И.В.</w:t></w:r></w:p></w:tc></w:tr>'
            '</w:tbl></w:body></w:document>'
        )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
        parsed = server.parse_docx_tasks(buf.getvalue())
        self.assertEqual(len(parsed), 6)  # 5 Fridays + 1 end-of-month
        self.assertEqual(parsed[-1]["date"], "2027-01-31")

        # 2. Department reparent + cycle block + delete
        req_p = Request(
            f"{self.base}/api/departments/{self.dept_b_id}",
            data=json.dumps({"name": "Отдел Б2", "parent_id": self.dept_a_id}).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.admin_tok}", "Content-Type": "application/json"},
            method="PATCH",
        )
        with urlopen(req_p, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            d_upd = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(d_upd["name"], "Отдел Б2")
        self.assertEqual(d_upd["parent_id"], self.dept_a_id)

        # Cycle check: cannot set dept_a parent_id = dept_b
        with self.assertRaises(HTTPError) as ctx:
            urlopen(Request(
                f"{self.base}/api/departments/{self.dept_a_id}",
                data=json.dumps({"parent_id": self.dept_b_id}).encode("utf-8"),
                headers={"Authorization": f"Bearer {self.admin_tok}", "Content-Type": "application/json"},
                method="PATCH",
            ), timeout=5)
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

        # Delete department B safely
        with urlopen(Request(
            f"{self.base}/api/departments/{self.dept_b_id}",
            headers={"Authorization": f"Bearer {self.admin_tok}"},
            method="DELETE",
        ), timeout=5) as resp:
            self.assertEqual(resp.status, 200)

        # 3. Delete user safely (cannot delete self, can delete emp_b, work tasks become needs_binding)
        store = self.httpd.store
        emp_b = store.get_user_by_token(self.emp_b_tok)
        admin_u = store.get_user_by_token(self.admin_tok)
        assert emp_b and admin_u
        tb, _ = store.create_task(admin_u, {"title": "Задача удаляемого", "date": "2027-01-15", "assignee_id": emp_b["id"]})

        with self.assertRaises(HTTPError) as ctx:
            urlopen(Request(
                f"{self.base}/api/users/{admin_u['id']}",
                headers={"Authorization": f"Bearer {self.admin_tok}"},
                method="DELETE",
            ), timeout=5)
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

        with urlopen(Request(
            f"{self.base}/api/users/{emp_b['id']}",
            headers={"Authorization": f"Bearer {self.admin_tok}"},
            method="DELETE",
        ), timeout=5) as resp:
            self.assertEqual(resp.status, 200)

        # 4. Admin can permanently delete active work task directly
        with urlopen(Request(
            f"{self.base}/api/tasks/{tb['id']}?permanent=true",
            headers={"Authorization": f"Bearer {self.admin_tok}"},
            method="DELETE",
        ), timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            del_res = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(del_res["status"], "deleted")

    def test_dept_head_reassign_and_cross_dept_block(self) -> None:
        # unit_head assigns task to head_a
        st, t = _api(self.base, "POST", "/api/tasks", self.unit_tok, {
            "title": "Поручение начальнику отдела А",
            "date": "2027-01-20",
            "assignee_id": self.head_a["id"],
        })
        self.assertEqual(st, 200)
        tid = t["id"]

        # head_a reassigns from self to subordinate emp_a -> 200
        st, upd = _api(self.base, "PATCH", f"/api/tasks/{tid}", self.head_a_tok, {
            "assignee_id": self.emp_a["id"],
        })
        self.assertEqual(st, 200, upd)
        self.assertEqual(upd["assignee_id"], self.emp_a["id"])
        st, emp_tasks = _api(self.base, "GET", "/api/tasks?only_mine=true", self.emp_a_tok)
        self.assertEqual(st, 200)
        self.assertTrue(any(x["id"] == tid for x in emp_tasks))

        # head_a CANNOT reassign outside own department -> 403
        st_bad, _ = _api(self.base, "PATCH", f"/api/tasks/{tid}", self.head_a_tok, {
            "assignee_id": self.emp_b["id"],
        })
        self.assertEqual(st_bad, 403)

    def test_shared_department_and_unit_tasks(self) -> None:
        # dept_head creates shared task for own department
        st, td = _api(self.base, "POST", "/api/tasks", self.head_a_tok, {
            "title": "Общая задача отдела А",
            "date": "2027-01-25",
            "shared_scope": "department",
        })
        self.assertEqual(st, 200, td)
        self.assertIsNone(td["assignee_id"])
        self.assertEqual(td["department_id"], self.dept_a_id)
        self.assertTrue(td["assignee"].startswith("Отдел:"))

        # emp_a sees it in only_mine=true, emp_b does NOT
        st, a_list = _api(self.base, "GET", "/api/tasks?only_mine=true", self.emp_a_tok)
        self.assertTrue(any(x["id"] == td["id"] for x in a_list))
        st, b_list = _api(self.base, "GET", "/api/tasks?only_mine=true", self.emp_b_tok)
        self.assertFalse(any(x["id"] == td["id"] for x in b_list))

        # dept_head CANNOT create unit-wide shared task -> 403
        st_forb, _ = _api(self.base, "POST", "/api/tasks", self.head_a_tok, {
            "title": "Запрещённая общая на всех",
            "shared_scope": "unit",
        })
        self.assertEqual(st_forb, 403)

        # unit_head creates unit-wide shared task -> visible to everyone
        st, tu = _api(self.base, "POST", "/api/tasks", self.unit_tok, {
            "title": "Общая задача всего подразделения",
            "date": "2027-01-28",
            "shared_scope": "unit",
        })
        self.assertEqual(st, 200, tu)
        self.assertIsNone(tu["department_id"])
        for tok in (self.head_a_tok, self.emp_a_tok, self.emp_b_tok):
            st, lst = _api(self.base, "GET", "/api/tasks?only_mine=true", tok)
            self.assertEqual(st, 200)
            self.assertTrue(any(x["id"] == tu["id"] for x in lst))

    def test_edit_user_login(self) -> None:
        # Change emp_a login ivanov -> ivanov_new
        st, upd = _api(self.base, "PATCH", f"/api/users/{self.emp_a['id']}", self.admin_tok, {
            "login": "ivanov_new",
        })
        self.assertEqual(st, 200, upd)
        self.assertEqual(upd["login"], "ivanov_new")

        st_old, _ = _api(self.base, "POST", "/api/login", body={"login": "ivanov", "password": "PassEmpA1!"})
        self.assertEqual(st_old, 401)
        st_new, _ = _api(self.base, "POST", "/api/login", body={"login": "ivanov_new", "password": "PassEmpA1!"})
        self.assertEqual(st_new, 200)

        # Duplicate login blocked
        st_dup, _ = _api(self.base, "PATCH", f"/api/users/{self.emp_a['id']}", self.admin_tok, {
            "login": "sidorov",
        })
        self.assertEqual(st_dup, 400)

    def test_readable_attachment_stored_filename(self) -> None:
        st, t = _api(self.base, "POST", "/api/tasks", self.admin_tok, {
            "title": "Проверка имени вложения",
            "assignee_id": self.emp_a["id"],
        })
        self.assertEqual(st, 200)
        tid = t["id"]
        req = Request(
            f"{self.base}/api/tasks/{tid}/attachments",
            data="Текст отчёта".encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.emp_a_tok}",
                "X-Filename": quote("Отчёт за декабрь.txt"),
                "Content-Type": "application/octet-stream",
            },
            method="POST",
        )
        with urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 201)
        files = os.listdir(self.httpd.store.uploads_dir)
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].startswith("Отчёт за декабрь_"), files[0])
        self.assertTrue(files[0].endswith(".txt"), files[0])

    def test_message_cooldown(self) -> None:
        st, t = _api(self.base, "POST", "/api/tasks", self.admin_tok, {
            "title": "Задача для проверки тайм-аута",
            "assignee_id": self.emp_a["id"],
        })
        self.assertEqual(st, 200)
        tid = t["id"]
        st1, _ = _api(self.base, "POST", f"/api/tasks/{tid}/questions", self.emp_a_tok, {"text": "Первое сообщение"})
        self.assertEqual(st1, 200)
        st2, d2 = _api(self.base, "POST", f"/api/tasks/{tid}/questions", self.emp_a_tok, {"text": "Спам подряд"})
        self.assertEqual(st2, 429, d2)
        # Another user is not blocked by emp_a's cooldown
        st3, _ = _api(self.base, "POST", f"/api/tasks/{tid}/questions", self.admin_tok, {"text": "Ответ руководителя"})
        self.assertEqual(st3, 200)

    def test_unread_messages_tracking_and_mark_read(self) -> None:
        st, t = _api(self.base, "POST", "/api/tasks", self.admin_tok, {
            "title": "Проверка непрочитанных сообщений",
            "assignee_id": self.emp_a["id"],
        })
        self.assertEqual(st, 200)
        tid = t["id"]

        # Admin sends a message -> admin sees 0 unread, emp_a sees 1 unread
        st, _ = _api(self.base, "POST", f"/api/tasks/{tid}/questions", self.admin_tok, {"text": "Уточните детали"})
        self.assertEqual(st, 200)
        _, adm_tasks = _api(self.base, "GET", "/api/tasks", self.admin_tok)
        _, emp_tasks = _api(self.base, "GET", "/api/tasks", self.emp_a_tok)
        self.assertEqual(next(x for x in adm_tasks if x["id"] == tid)["unread_count"], 0)
        self.assertEqual(next(x for x in emp_tasks if x["id"] == tid)["unread_count"], 1)

        # Outsider cannot mark foreign task read -> 403
        st_forb, _ = _api(self.base, "POST", f"/api/tasks/{tid}/read", self.emp_b_tok)
        self.assertEqual(st_forb, 403)

        # emp_a marks task read -> 0 unread
        st_r, rdata = _api(self.base, "POST", f"/api/tasks/{tid}/read", self.emp_a_tok)
        self.assertEqual(st_r, 200, rdata)
        self.assertTrue(rdata["ok"])
        _, emp_tasks2 = _api(self.base, "GET", "/api/tasks", self.emp_a_tok)
        self.assertEqual(next(x for x in emp_tasks2 if x["id"] == tid)["unread_count"], 0)

        # emp_a replies -> emp_a sees 0 unread, admin sees 1 unread
        st_rep, _ = _api(self.base, "POST", f"/api/tasks/{tid}/questions", self.emp_a_tok, {"text": "Детали направил"})
        self.assertEqual(st_rep, 200)
        _, adm_tasks2 = _api(self.base, "GET", "/api/tasks", self.admin_tok)
        _, emp_tasks3 = _api(self.base, "GET", "/api/tasks", self.emp_a_tok)
        self.assertEqual(next(x for x in emp_tasks3 if x["id"] == tid)["unread_count"], 0)
        self.assertEqual(next(x for x in adm_tasks2 if x["id"] == tid)["unread_count"], 1)


def _build_docx_bytes(header_text: str, sections: list) -> bytes:
    """Helper to build real OOXML .docx with optional header paragraph and multi-section tables.
    sections: list of (section_title_or_None, rows) where each row is (num, title, deadline, assignee, mark).
    """
    from xml.sax.saxutils import escape as xesc

    p_hdr = f"<w:p><w:r><w:t>{xesc(header_text)}</w:t></w:r></w:p>" if header_text else ""
    tr_list = [
        "<w:tr>"
        "<w:tc><w:p><w:r><w:t>№ п.п.</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>Мероприятия</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>Срок проведения</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>Ответственные за выполнение</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>Отметка об исполнении</w:t></w:r></w:p></w:tc>"
        "</w:tr>"
    ]
    for sec_title, rows in sections:
        if sec_title:
            tr_list.append(f"<w:tr><w:tc><w:p><w:r><w:t>{xesc(sec_title)}</w:t></w:r></w:p></w:tc></w:tr>")
        for num, title, deadline, assignee, mark in rows:
            tr_list.append(
                "<w:tr>"
                f"<w:tc><w:p><w:r><w:t>{xesc(str(num))}</w:t></w:r></w:p></w:tc>"
                f"<w:tc><w:p><w:r><w:t>{xesc(str(title))}</w:t></w:r></w:p></w:tc>"
                f"<w:tc><w:p><w:r><w:t>{xesc(str(deadline))}</w:t></w:r></w:p></w:tc>"
                f"<w:tc><w:p><w:r><w:t>{xesc(str(assignee))}</w:t></w:r></w:p></w:tc>"
                f"<w:tc><w:p><w:r><w:t>{xesc(str(mark))}</w:t></w:r></w:p></w:tc>"
                "</w:tr>"
            )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{p_hdr}<w:tbl>{''.join(tr_list)}</w:tbl></w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", xml.encode("utf-8"))
    return buf.getvalue()


class Release72SafetyAndPerformanceTest(unittest.TestCase):
    """Comprehensive Stage 1-7 tests for v7.2 data safety, Word parsing, plan replacement, backups, and SQLite 999+."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "test72.db")
        self.httpd, _gen, _mig = server.create_server(
            host="127.0.0.1",
            port=0,
            db_path=self.db_path,
            legacy_json_path=None,
            admin_password="AdminStrongPassword1!",
        )
        self.httpd.store.message_cooldown_sec = 0.0
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

        _, adm_auth = _api(self.base, "POST", "/api/login", body={"login": "admin", "password": "AdminStrongPassword1!"})
        self.admin_tok = adm_auth["token"]
        self.admin_user = adm_auth["user"]

        _, da = _api(self.base, "POST", "/api/departments", self.admin_tok, {"name": "Отдел А", "parent_id": 1})
        _, db = _api(self.base, "POST", "/api/departments", self.admin_tok, {"name": "Отдел Б", "parent_id": 1})
        self.dept_a_id = da["id"]
        self.dept_b_id = db["id"]

        def mk(login, fio, role, did):
            st, u = _api(self.base, "POST", "/api/users", self.admin_tok, {
                "login": login, "full_name": fio, "role": role, "department_id": did, "password": "Password1!"
            })
            self.assertEqual(st, 201)
            _, a = _api(self.base, "POST", "/api/login", body={"login": login, "password": "Password1!"})
            return u, a["token"]

        self.unit_u, self.unit_tok = mk("dir", "Директор И.И.", "unit_head", 1)
        self.head_a, self.head_a_tok = mk("ha", "Начальник А.А.", "dept_head", self.dept_a_id)
        self.head_b, self.head_b_tok = mk("hb", "Начальник Б.Б.", "dept_head", self.dept_b_id)
        self.emp_a, self.emp_a_tok = mk("iva", "Иванов С.И.", "employee", self.dept_a_id)
        self.emp_b, self.emp_b_tok = mk("sid", "Сидоров П.П.", "employee", self.dept_b_id)
        self.pet1, _ = mk("p1", "Петров А.А.", "employee", self.dept_a_id)
        self.pet2, _ = mk("p2", "Петров Б.Б.", "employee", self.dept_b_id)

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp.cleanup()

    def test_stage1_old_replace_blocked_via_http_and_direct_store(self) -> None:
        store = self.httpd.store
        # Populate control dataset: active, accepted, archived with message+file, personal, another dept
        t_act, _ = store.create_task(self.head_a, {"title": "Активное поручение А", "date": "2026-12-15", "assignee_id": self.emp_a["id"]})
        t_acc, _ = store.create_task(self.unit_u, {"title": "Принятое поручение", "date": "2026-12-16", "assignee_id": self.unit_u["id"]})
        store.update_task(self.unit_u, t_acc["id"], {}, action="submit")
        t_arc, _ = store.create_task(self.head_a, {"title": "Архивное с файлом", "date": "2026-12-17", "assignee_id": self.emp_a["id"]})
        store.add_question(self.emp_a, t_arc["id"], "Важная переписка до архивации")
        att = store.add_attachment(self.emp_a, t_arc["id"], "dok.txt", "Содержимое файла".encode("utf-8"))
        store.delete_task(self.head_a, t_arc["id"], permanent=False)
        t_pers, _ = store.create_task(self.emp_a, {"title": "Личная заметка", "date": "2026-12-18", "is_personal": True})

        def db_fingerprint():
            conn = sqlite3.connect(self.db_path)
            try:
                tasks_dump = conn.execute("SELECT id, title, date, done, accepted, archived FROM tasks ORDER BY id").fetchall()
                msgs_cnt = conn.execute("SELECT COUNT(*) FROM task_messages").fetchone()[0]
                hist_cnt = conn.execute("SELECT COUNT(*) FROM task_history").fetchone()[0]
                atts_dump = conn.execute("SELECT id, stored_name, sha256 FROM task_attachments ORDER BY id").fetchall()
                disk_files = sorted(os.listdir(store.uploads_dir))
                return tasks_dump, msgs_cnt, hist_cnt, atts_dump, disk_files
            finally:
                conn.close()

        import sqlite3
        before = db_fingerprint()
        docx = _make_sample_docx()

        # 1. HTTP POST /api/import-docx?replace=true from legacy 7.1.0 client -> HTTP 409, zero changes
        st_rep, body_rep = _api(self.base, "POST", "/api/import-docx?replace=true", self.unit_tok, raw_body=docx)
        self.assertEqual(st_rep, 409, body_rep)
        self.assertIn("detail", body_rep)
        self.assertEqual(db_fingerprint(), before)

        # 2. Direct SQLiteTaskStore.merge_imported(..., replace=True) -> ConflictError, zero changes
        parsed_items = server.parse_docx_tasks(docx)
        with self.assertRaises(storage.ConflictError):
            store.merge_imported(self.unit_u, parsed_items, replace=True)
        self.assertEqual(db_fingerprint(), before)

        # 3. Safe add mode (?replace=false) continues to work without touching existing tasks or attachments
        st_add, body_add = _api(self.base, "POST", "/api/import-docx?replace=false", self.unit_tok, raw_body=docx)
        self.assertEqual(st_add, 200, body_add)
        self.assertEqual(body_add["added"], 2)
        after = db_fingerprint()
        before_ids = {r[0] for r in before[0]}
        after_ids = {r[0] for r in after[0]}
        self.assertTrue(before_ids.issubset(after_ids))
        self.assertIn(t_pers["id"], after_ids)
        self.assertEqual(after[3], before[3])
        self.assertEqual(after[4], before[4])
        self.assertIsNotNone(att)

    def test_stage2_word_dates_statuses_refs_atomic_errors_and_dedup(self) -> None:
        # 1. Position-aware dates & calendar validation for December 2026 plan
        d1, w1 = server.parse_ru_dates_detailed("До 20.01.2027 (по состоянию на 1 января 2027)", 2026, 12, True)
        self.assertEqual(d1, ["2027-01-20"])
        self.assertEqual(w1, [])

        for bad_date in ("31.02.2026", "31 февраля", "31.02", ""):
            with self.assertRaises(ValueError, msg=f"Must reject {bad_date!r}"):
                server.parse_ru_dates_detailed(bad_date, 2026, 12, True)

        d_inf, w_inf = server.parse_ru_dates_detailed("До 10.01", 2026, 12, True)
        self.assertEqual(d_inf, ["2027-01-10"])
        self.assertTrue(any("2027" in w for w in w_inf), w_inf)

        d_fri, _ = server.parse_ru_dates_detailed("Еженедельно по пятницам", 2026, 12, True)
        self.assertEqual(d_fri, ["2026-12-04", "2026-12-11", "2026-12-18", "2026-12-25"])

        d_lwd, w_lwd = server.parse_ru_dates_detailed("Последний рабочий день", 2026, 12, True)
        self.assertEqual(d_lwd, ["2026-12-31"])
        self.assertTrue(any("праздник" in w for w in w_lwd), w_lwd)

        # 2. Whole-document atomic validation: valid row 1 + invalid last row '31 февраля' -> 400 and ZERO DB writes
        bad_docx = _build_docx_bytes(
            "ПЛАН работы на декабрь 2026 года",
            [(
                "Отдел А",
                [
                    (1, "Корректная первая строка", "До 20.01.2027 (по состоянию на 1 января 2027)", "Иванов С.И.", ""),
                    (2, "Ошибочная последняя строка", "31 февраля", "Иванов С.И.", ""),
                ],
            )],
        )
        st_bad, res_bad = _api(self.base, "POST", "/api/import-docx?replace=false", self.unit_tok, raw_body=bad_docx)
        self.assertEqual(st_bad, 400, res_bad)
        self.assertEqual(len(res_bad.get("errors", [])), 1)
        _, tasks_after_bad = _api(self.base, "GET", "/api/tasks", self.unit_tok)
        self.assertEqual(tasks_after_bad, [])

        # 3.Statuses ('Не исполнено', 'В процессе', 'Просрочено'), refs ('Акт №15', 'Дело №4-15, л. 23'),
        #   same title across two departments, and idempotent re-import
        good_docx = _build_docx_bytes(
            "ПЛАН работы на декабрь 2026 года",
            [
                (
                    "Отдел А",
                    [
                        (1, "Сверка журналов", "До 20.01.2027 (по состоянию на 1 января 2027)", "Иванов С.И.", "Не исполнено"),
                        (2, "Подготовка макета", "До 10.01", "Иванов С.И.", "В процессе"),
                        (3, "Проверка архива", "15.12.2026", "Иванов С.И.", "Просрочено"),
                        (4, "Оформление акта", "18.12.2026", "Иванов С.И.", "Акт №15"),
                        (5, "Подшивка материалов", "19.12.2026", "Петров", "Дело №4-15, л. 23"),
                        (6, "Типовой отчёт отдела", "25.12.2026", "Отдел", ""),
                    ],
                ),
                (
                    "Отдел Б",
                    [
                        (7, "Типовой отчёт отдела", "25.12.2026", "Отдел", "Выполнено"),
                    ],
                ),
            ],
        )
        st1, r1 = _api(self.base, "POST", "/api/import-docx?replace=false", self.unit_tok, raw_body=good_docx)
        self.assertEqual(st1, 200, r1)
        self.assertEqual(r1["added"], 7)
        self.assertEqual(r1["needs_binding"], 1)  # ambiguous 'Петров'
        self.assertTrue(len(r1["warnings"]) >= 3)  # 'До 10.01', 'Акт №15', 'Дело №4-15, л. 23'

        # Re-importing identical DOCX adds 0 duplicates
        st2, r2 = _api(self.base, "POST", "/api/import-docx?replace=false", self.unit_tok, raw_body=good_docx)
        self.assertEqual(st2, 200, r2)
        self.assertEqual(r2["added"], 0)
        self.assertEqual(r2["skipped_duplicates"], 7)

        _, all_t = _api(self.base, "GET", "/api/tasks", self.unit_tok)
        by_title_proj = {(t["project"], t["title"]): t for t in all_t}
        self.assertFalse(by_title_proj[("Отдел А", "Сверка журналов")]["done"])
        self.assertEqual(by_title_proj[("Отдел А", "Сверка журналов")]["date"], "2027-01-20")
        self.assertFalse(by_title_proj[("Отдел А", "Подготовка макета")]["done"])
        self.assertTrue(by_title_proj[("Отдел А", "Подготовка макета")]["in_progress"])
        self.assertEqual(by_title_proj[("Отдел А", "Подготовка макета")]["date"], "2027-01-10")
        self.assertFalse(by_title_proj[("Отдел А", "Проверка архива")]["done"])
        # 'Акт №15' and 'Дело №4-15, л. 23' saved as completion_ref WITHOUT auto-closing task!
        self.assertFalse(by_title_proj[("Отдел А", "Оформление акта")]["done"])
        self.assertEqual(by_title_proj[("Отдел А", "Оформление акта")]["completion_ref"], "Акт №15")
        self.assertFalse(by_title_proj[("Отдел А", "Подшивка материалов")]["done"])
        self.assertEqual(by_title_proj[("Отдел А", "Подшивка материалов")]["completion_ref"], "Дело №4-15, л. 23")
        # Both departments kept their 'Типовой отчёт отдела'; explicit 'Выполнено' sets done=True, accepted=False
        self.assertFalse(by_title_proj[("Отдел А", "Типовой отчёт отдела")]["done"])
        self.assertTrue(by_title_proj[("Отдел Б", "Типовой отчёт отдела")]["done"])
        self.assertFalse(by_title_proj[("Отдел Б", "Типовой отчёт отдела")]["accepted"])

        # Re-importing same task with conflicting completion_ref surfaces a conflict instead of silent overwrite
        conflict_docx = _build_docx_bytes(
            "ПЛАН работы на декабрь 2026 года",
            [("Отдел А", [(4, "Оформление акта", "18.12.2026", "Иванов С.И.", "Акт №999")])],
        )
        st3, r3 = _api(self.base, "POST", "/api/import-docx?replace=false", self.unit_tok, raw_body=conflict_docx)
        self.assertEqual(st3, 200, r3)
        self.assertEqual(r3["added"], 0)
        self.assertEqual(len(r3["conflicts"]), 1)

    def test_stage3_scoped_plan_replacement_rollback_concurrency_and_idempotency(self) -> None:
        store = self.httpd.store
        # Seed Plan A (Dept A, 2026-12) via initial preview + apply
        plan_a_v1 = _build_docx_bytes(
            "ПЛАН работы Отдела А на декабрь 2026 года",
            [(
                "Отдел А",
                [
                    (1, "Остаётся без изменений", "15.12.2026", "Иванов С.И.", ""),
                    (2, "Уйдёт в мягкий архив", "16.12.2026", "Иванов С.И.", ""),
                    (3, "Защищённое принятое поручение", "17.12.2026", "Иванов С.И.", ""),
                    (4, "Изменится срок", "18.12.2026", "Иванов С.И.", ""),
                ],
            )],
        )
        st_pv1, pv1 = _api(
            self.base,
            "POST",
            f"/api/import-docx/preview?plan_name={quote('План А')}&period=2026-12&department_id={self.dept_a_id}",
            self.head_a_tok,
            raw_body=plan_a_v1,
        )
        self.assertEqual(st_pv1, 200, pv1)
        st_ap1, ap1 = _api(
            self.base,
            "POST",
            "/api/import-docx/apply",
            self.head_a_tok,
            body={"op_id": pv1["op_id"], "file_sha256": pv1["file_sha256"]},
        )
        self.assertEqual(st_ap1, 200, ap1)
        self.assertEqual(ap1["added"], 4)

        # Seed Plan B (Dept B, 2026-12) with same title, plus personal task and unbound legacy task
        plan_b = _build_docx_bytes(
            "ПЛАН работы Отдела Б на декабрь 2026 года",
            [("Отдел Б", [(1, "Уйдёт в мягкий архив", "16.12.2026", "Сидоров П.П.", "")])],
        )
        _, pvb = _api(
            self.base,
            "POST",
            f"/api/import-docx/preview?plan_name={quote('План Б')}&period=2026-12&department_id={self.dept_b_id}",
            self.head_b_tok,
            raw_body=plan_b,
        )
        st_apb, apb = _api(
            self.base,
            "POST",
            "/api/import-docx/apply",
            self.head_b_tok,
            body={"op_id": pvb["op_id"], "file_sha256": pvb["file_sha256"]},
        )
        self.assertEqual(st_apb, 200)
        plan_b_tid = apb["added_ids"][0]

        t_pers, _ = store.create_task(self.emp_a, {"title": "Личная задача сотрудника", "date": "2026-12-20", "is_personal": True})
        t_unbound, _ = store.create_task(self.head_a, {"title": "Задача вне плана", "date": "2026-12-21", "assignee_id": self.emp_a["id"]})

        # Add file + message to 'Уйдёт в мягкий архив' in Plan A, and complete 'Защищённое принятое поручение'
        _, a_tasks = _api(self.base, "GET", "/api/tasks", self.head_a_tok)
        t_arch_cand = next(t for t in a_tasks if t["title"] == "Уйдёт в мягкий архив" and t["plan_id"] == ap1["plan_id"])
        t_prot = next(t for t in a_tasks if t["title"] == "Защищённое принятое поручение")
        t_upd = next(t for t in a_tasks if t["title"] == "Изменится срок")

        store.add_question(self.emp_a, t_arch_cand["id"], "Комментарий сохранится в архиве")
        att_arch = store.add_attachment(self.emp_a, t_arch_cand["id"], "otchet.txt", "Данные отчёта".encode("utf-8"))
        store.update_task(self.emp_a, t_prot["id"], {}, action="submit")  # in review -> protected!

        # Prepare Plan A v2: keeps #1, drops #2 (soft archive) & #3 (protected!), changes date on #4, adds #5
        plan_a_v2 = _build_docx_bytes(
            "ПЛАН работы Отдела А на декабрь 2026 года",
            [(
                "Отдел А",
                [
                    (1, "Остаётся без изменений", "15.12.2026", "Иванов С.И.", ""),
                    (4, "Изменится срок", "24.12.2026", "Иванов С.И.", ""),
                    (5, "Новое мероприятие декабря", "28.12.2026", "Иванов С.И.", ""),
                ],
            )],
        )

        # Preview v2
        st_pv2, pv2 = _api(
            self.base,
            "POST",
            f"/api/import-docx/preview?plan_name={quote('План А')}&period=2026-12&department_id={self.dept_a_id}",
            self.head_a_tok,
            raw_body=plan_a_v2,
        )
        self.assertEqual(st_pv2, 200, pv2)
        self.assertTrue(pv2["can_apply"])
        self.assertEqual(pv2["counts"]["to_add"], 1)
        self.assertEqual(pv2["counts"]["unchanged"], 1)
        self.assertEqual(pv2["counts"]["to_update"], 1)
        self.assertEqual(pv2["counts"]["to_archive"], 1)
        self.assertEqual(pv2["counts"]["protected"], 1)
        self.assertEqual(pv2["to_archive"][0]["id"], t_arch_cand["id"])

        # Stage 3.8 Test 1: Simulated mid-batch failure rolls back the ENTIRE transaction!
        before_ids = {t["id"]: (t["date"], t["archived"]) for t in store.list_tasks_for_user(self.admin_user, archived_mode="all")}
        with self.assertRaises(RuntimeError):
            store.apply_plan_replacement(self.head_a, pv2["op_id"], pv2["file_sha256"], _fail_mid_batch_for_test=True)
        after_fail_ids = {t["id"]: (t["date"], t["archived"]) for t in store.list_tasks_for_user(self.admin_user, archived_mode="all")}
        self.assertEqual(after_fail_ids, before_ids)

        # Stage 3.8 Test 2: Concurrent modification between preview and apply -> HTTP 409 Conflict!
        store.add_question(self.emp_a, t_upd["id"], "Сотрудник написал вопрос после предпросмотра")
        st_conf, body_conf = _api(
            self.base,
            "POST",
            "/api/import-docx/apply",
            self.head_a_tok,
            body={"op_id": pv2["op_id"], "file_sha256": pv2["file_sha256"]},
        )
        self.assertEqual(st_conf, 409, body_conf)

        # Fresh preview now sees t_upd has a message + changed deadline -> flags conflict & blocks apply!
        _, pv3_conflict = _api(
            self.base,
            "POST",
            f"/api/import-docx/preview?plan_name={quote('План А')}&period=2026-12&department_id={self.dept_a_id}",
            self.head_a_tok,
            raw_body=plan_a_v2,
        )
        self.assertFalse(pv3_conflict["can_apply"])
        self.assertEqual(pv3_conflict["counts"]["conflicts"], 1)

        # Keep t_upd deadline unchanged in v3 so there are 0 conflicts, then apply & test idempotent retry!
        plan_a_v3 = _build_docx_bytes(
            "ПЛАН работы Отдела А на декабрь 2026 года",
            [(
                "Отдел А",
                [
                    (1, "Остаётся без изменений", "15.12.2026", "Иванов С.И.", ""),
                    (4, "Изменится срок", "18.12.2026", "Иванов С.И.", ""),
                    (5, "Новое мероприятие декабря", "28.12.2026", "Иванов С.И.", ""),
                ],
            )],
        )
        _, pv4 = _api(
            self.base,
            "POST",
            f"/api/import-docx/preview?plan_name={quote('План А')}&period=2026-12&department_id={self.dept_a_id}",
            self.head_a_tok,
            raw_body=plan_a_v3,
        )
        self.assertTrue(pv4["can_apply"], pv4)
        st_ap4, res4 = _api(
            self.base,
            "POST",
            "/api/import-docx/apply",
            self.head_a_tok,
            body={"op_id": pv4["op_id"], "file_sha256": pv4["file_sha256"]},
        )
        self.assertEqual(st_ap4, 200, res4)
        self.assertEqual(res4["added"], 1)
        self.assertEqual(res4["archived"], 1)
        self.assertFalse(res4["idempotent_replay"])

        # Stage 3.8 Test 3: Idempotent retry after simulated network timeout returns previous result without duplicates!
        st_ap4_retry, res4_retry = _api(
            self.base,
            "POST",
            "/api/import-docx/apply",
            self.head_a_tok,
            body={"op_id": pv4["op_id"], "file_sha256": pv4["file_sha256"]},
        )
        self.assertEqual(st_ap4_retry, 200)
        self.assertTrue(res4_retry["idempotent_replay"])
        self.assertEqual(res4_retry["added_ids"], res4["added_ids"])

        # Verify Plan B, personal task, unbound task, and protected task are untouched,
        # and archived task restores cleanly with identical ID, message, history, and attachment SHA-256!
        _, b_tasks = _api(self.base, "GET", "/api/tasks", self.head_b_tok)
        self.assertTrue(any(t["id"] == plan_b_tid and not t["archived"] for t in b_tasks))
        _, emp_tasks = _api(self.base, "GET", "/api/tasks", self.emp_a_tok)
        self.assertTrue(any(t["id"] == t_pers["id"] for t in emp_tasks))
        self.assertTrue(any(t["id"] == t_unbound["id"] for t in emp_tasks))
        self.assertTrue(any(t["id"] == t_prot["id"] and t["review"] for t in emp_tasks))

        st_rest, restored = _api(self.base, "PATCH", f"/api/tasks/{t_arch_cand['id']}", self.head_a_tok, {"action": "restore"})
        self.assertEqual(st_rest, 200)
        self.assertEqual(restored["id"], t_arch_cand["id"])
        self.assertEqual(len(restored["questions"]), 1)
        _, raw_att = store.get_attachment_content(self.emp_a, att_arch["id"])
        import hashlib
        self.assertEqual(hashlib.sha256(raw_att).hexdigest(), att_arch["sha256"])

    def test_stage4_attachment_audit_and_backup_restore_proof(self) -> None:
        import hashlib
        import sqlite3

        store = self.httpd.store
        t1, _ = store.create_task(self.head_a, {"title": "Задача для резервной копии", "date": "2026-12-22", "assignee_id": self.emp_a["id"]})
        payload = "Документ для проверки целостности копии\n".encode("utf-8") * 50
        att = store.add_attachment(self.emp_a, t1["id"], "проверка.txt", payload)

        # Place an unreferenced file in server_uploads
        orphan_path = os.path.join(store.uploads_dir, "stray_unreferenced.txt")
        with open(orphan_path, "wb") as f:
            f.write(b"ORPHAN_CONTENT")

        st_aud, aud = _api(self.base, "GET", "/api/admin/attachments-audit", self.admin_tok)
        self.assertEqual(st_aud, 200, aud)
        self.assertTrue(aud["ok"])
        self.assertEqual(len(aud["registered_ok"]), 1)
        self.assertEqual(len(aud["orphan_on_disk"]), 1)

        # Temporarily move registered file away -> backup MUST refuse (HTTP 409) instead of producing incomplete ZIP!
        reg_sname = aud["registered_ok"][0]["stored_name"]
        reg_full = os.path.join(store.uploads_dir, reg_sname)
        moved_full = reg_full + ".moved_away"
        os.replace(reg_full, moved_full)
        st_broken_bkp, broken_body = _api(self.base, "GET", "/api/admin/backup", self.admin_tok)
        self.assertEqual(st_broken_bkp, 409, broken_body)
        os.replace(moved_full, reg_full)

        # Streaming backup download with exact Content-Length verification
        req = Request(self.base + "/api/admin/backup", headers={"Authorization": f"Bearer {self.admin_tok}"})
        with urlopen(req, timeout=15) as resp:
            self.assertEqual(resp.status, 200)
            cl = int(resp.headers.get("Content-Length"))
            zip_bytes = resp.read()
        self.assertEqual(len(zip_bytes), cl)

        # Stage 4.6: Extract into a clean directory, run PRAGMA integrity_check & foreign_key_check, verify files & boot server!
        with tempfile.TemporaryDirectory() as restore_dir:
            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
                self.assertIsNone(zf.testzip())
                zf.extractall(restore_dir)

            self.assertTrue(os.path.isfile(os.path.join(restore_dir, "unreferenced_uploads", "stray_unreferenced.txt")))
            restored_db = os.path.join(restore_dir, "server_tasks.db")
            rconn = sqlite3.connect(restored_db)
            try:
                ic = rconn.execute("PRAGMA integrity_check").fetchone()[0]
                fk = rconn.execute("PRAGMA foreign_key_check").fetchall()
                self.assertEqual(ic, "ok")
                self.assertEqual(fk, [])
            finally:
                rconn.close()

            restored_att_path = os.path.join(restore_dir, "server_uploads", reg_sname)
            with open(restored_att_path, "rb") as rf:
                self.assertEqual(hashlib.sha256(rf.read()).hexdigest(), att["sha256"])

            httpd2, _, _ = server.create_server(host="127.0.0.1", port=0, db_path=restored_db, legacy_json_path=None)
            t2 = threading.Thread(target=httpd2.serve_forever, daemon=True)
            t2.start()
            try:
                base2 = f"http://127.0.0.1:{httpd2.server_address[1]}"
                st_t, _ = _api(base2, "GET", "/api/tasks", self.emp_a_tok)
                self.assertEqual(st_t, 401)  # Restored backups must not revive old sessions.
                st_login, auth2 = _api(base2, "POST", "/api/login", body={"login": self.emp_a["login"], "password": "Password1!"})
                self.assertEqual(st_login, 200)
                restored_token = auth2["token"]
                st_t, tasks2 = _api(base2, "GET", "/api/tasks", restored_token)
                self.assertEqual(st_t, 200)
                self.assertTrue(any(x["id"] == t1["id"] for x in tasks2))
                with urlopen(Request(f"{base2}/api/attachments/{att['id']}", headers={"Authorization": f"Bearer {restored_token}"}), timeout=5) as r_dl:
                    self.assertEqual(r_dl.read(), payload)
            finally:
                httpd2.shutdown()
                httpd2.server_close()

    def test_stage5_baseline_equivalence_and_999_5000_boundary(self) -> None:
        import importlib.util
        import sqlite3

        store = self.httpd.store
        # Create rich mix of tasks across roles, visibility rules, co-assignees, shared, personal, archived, unread
        t_dir, _ = store.create_task(self.unit_u, {"title": "Прямая сверху", "date": "2026-12-10", "assignee_id": self.emp_a["id"]})
        t_co, _ = store.create_task(self.unit_u, {"title": "Совместная межотдельская", "date": "2026-12-10", "assignee_id": self.emp_b["id"], "coassignee_ids": [self.emp_a["id"]]})
        t_sh_d, _ = store.create_task(self.head_a, {"title": "Общая отдела А", "date": "2026-12-11", "shared_scope": "department"})
        t_sh_u, _ = store.create_task(self.unit_u, {"title": "Общая подразделения", "date": "2026-12-12", "shared_scope": "unit"})
        t_pa, _ = store.create_task(self.emp_a, {"title": "Личная А", "date": "2026-12-10", "is_personal": True})
        t_pb, _ = store.create_task(self.emp_b, {"title": "Личная Б", "date": "2026-12-10", "is_personal": True})
        t_unb, _ = store.create_task(self.unit_u, {"title": "Непривязанная", "date": "2026-12-13", "assignee": "Петров"})
        t_arc, _ = store.create_task(self.head_a, {"title": "Архивная А", "date": "2026-12-14", "assignee_id": self.emp_a["id"]})
        store.add_question(self.head_a, t_dir["id"], "Вопрос 1")
        store.add_question(self.emp_a, t_dir["id"], "Ответ 1")
        store.add_attachment(self.emp_a, t_co["id"], "f.txt", b"hello")
        store.delete_task(self.head_a, t_arc["id"], permanent=False)

        baseline_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "baseline", "storage.py")
        if os.path.isfile(baseline_path):
            spec = importlib.util.spec_from_file_location("baseline_storage_mod", baseline_path)
            base_mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(base_mod)
            base_store = base_mod.SQLiteTaskStore(self.db_path, message_cooldown_sec=0.0)

            for u in (self.admin_user, self.unit_u, self.head_a, self.head_b, self.emp_a, self.emp_b):
                for only_mine in (False, True):
                    for arc_mode in ("active", "only", "all"):
                        expected = base_store.list_tasks_for_user(u, only_mine=only_mine, archived_mode=arc_mode)
                        actual = store.list_tasks_for_user(u, only_mine=only_mine, archived_mode=arc_mode)
                        self.assertEqual(
                            actual,
                            expected,
                            f"Mismatch for role={u['role']} login={u['login']} only_mine={only_mine} arch={arc_mode}",
                        )

        # Verify composite index usage in EXPLAIN QUERY PLAN
        conn = sqlite3.connect(self.db_path)
        try:
            eqp_msg = " ".join(str(r) for r in conn.execute("EXPLAIN QUERY PLAN SELECT * FROM task_messages WHERE task_id = ? ORDER BY seq", (t_dir["id"],)).fetchall())
            eqp_hist = " ".join(str(r) for r in conn.execute("EXPLAIN QUERY PLAN SELECT * FROM task_history WHERE task_id = ? ORDER BY id", (t_dir["id"],)).fetchall())
            self.assertIn("ix_messages_task_seq", eqp_msg)
            self.assertIn("ix_history_task_id", eqp_hist)
        finally:
            conn.close()

        # Verify 998, 999, 1000, and 5000 visible tasks never crash with 'too many SQL variables' on SQLite 3.21+
        with tempfile.TemporaryDirectory() as big_tmp:
            big_db = os.path.join(big_tmp, "big5000.db")
            big_store = storage.SQLiteTaskStore(big_db, message_cooldown_sec=0.0)
            big_store.ensure_bootstrap("Pass123!")
            _, adm = big_store.authenticate("admin", "Pass123!")
            self.assertEqual(big_store.list_tasks_for_user(adm), [])  # 0 tasks

            bconn = sqlite3.connect(big_db)
            try:
                now = "2026-12-23 12:00:00"
                def insert_range(start_n, end_n):
                    rows = [
                        (f"t-{i:05d}", f"Task {i}", "2026-12-25", "", "Администратор", adm["id"], 1,
                         "Администратор", adm["id"], None, 0, 0, None, "", 0, "План работы", "Без тега", "#D8F3DC",
                         None, 1, 0, 0, 0, 0, 0, None, 0, "", "", "", None, "", "", None, now)
                        for i in range(start_n, end_n)
                    ]
                    bconn.executemany(
                        """INSERT INTO tasks (
                            id, title, date, deadline_raw, assignee, assignee_id, department_id,
                            created_by, created_by_id, owner_id, is_personal, direct_from_unit_head,
                            reviewer_id, review_stage, needs_binding, project, tag, color,
                            start_hour, duration, done, in_progress, review, returned, accepted,
                            accepted_by_id, archived, archived_at, requested_date, requested_date_reason,
                            requested_date_by_id, requested_date_by_name, completion_ref, plan_id, created_at
                        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        rows,
                    )
                    bconn.commit()

                for prev_n, target_n in ((0, 998), (998, 999), (999, 1000), (1000, 5000)):
                    insert_range(prev_n, target_n)
                    res_list = big_store.list_tasks_for_user(adm)
                    self.assertEqual(len(res_list), target_n)
            finally:
                bconn.close()

    def test_admin_metrics_and_task_pages(self):
        for token in (self.emp_a_tok, self.unit_tok):
            self.assertEqual(_api(self.base, "GET", "/api/admin/metrics", token)[0], 403)
        for query in ("limit=0", "limit=501", "limit=no", "limit=2&offset=-1", "offset=1"):
            self.assertEqual(_api(self.base, "GET", "/api/tasks?" + query, self.admin_tok)[0], 400)
        for n in range(3):
            code, _ = _api(self.base, "POST", "/api/tasks", self.admin_tok,
                           {"title": "Fixture %s" % n, "assignee_id": self.emp_a["id"]})
            self.assertEqual(code, 200)
        for token in (self.emp_a_tok, self.emp_b_tok, self.admin_tok):
            code, full = _api(self.base, "GET", "/api/tasks", token)
            self.assertEqual(code, 200)
            for i in range(len(full) + 1):
                code, page = _api(self.base, "GET", "/api/tasks?limit=1&offset=%s" % i, token)
                self.assertEqual(code, 200)
                self.assertEqual(page, full[i:i+1])
        code, stats = _api(self.base, "GET", "/api/admin/metrics", self.admin_tok)
        self.assertEqual(code, 200)
        self.assertGreater(stats["samples"], 0)
        self.assertGreater(stats["database"], 0)
        self.assertFalse(stats["tls"])
        self.assertTrue(stats["errors"])
        self.assertNotIn(self.admin_tok, json.dumps(stats))
        self.assertNotIn("Fixture", json.dumps(stats))

    def test_stage6_sse_coalescing_and_broken_subscriber_isolation(self) -> None:
        broker = self.httpd.broker
        # 1. Coalescing keeps every distinct event_info in order while merging redundant None syncs
        ev1 = {"kind": "task_assigned", "title": "T1"}
        ev2 = {"kind": "task_submitted", "title": "T2"}
        batch = [(None, None), (None, None), (ev1, None), (None, 5), (None, None), (ev2, None), (None, None)]
        coalesced = broker._coalesce_batch(batch)
        self.assertEqual(coalesced, [(ev1, None), (ev2, None), (None, None)])

        # 2. Broken subscriber queue must not prevent delivery to healthy subscribers A and B on reassignment
        class BrokenQueue:
            def put_nowait(self, _item):
                raise RuntimeError("Simulated broken client queue")

        sub_a, qa = broker.subscribe(self.emp_a, only_mine=True)
        sub_b, qb = broker.subscribe(self.emp_b, only_mine=True)
        with broker._lock:
            broker._subscribers["broken-sub"] = {
                "user_id": self.emp_a["id"],
                "full_name": "Broken",
                "only_mine": True,
                "queue": BrokenQueue(),
            }
        try:
            st, task = _api(self.base, "POST", "/api/tasks", self.unit_tok, {
                "title": "Передаваемое поручение",
                "date": "2026-12-26",
                "assignee_id": self.emp_a["id"],
            })
            self.assertEqual(st, 200)
            pa1 = qa.get(timeout=3)
            pb1 = qb.get(timeout=3)
            self.assertTrue(any(x["id"] == task["id"] for x in pa1["tasks"]))
            self.assertFalse(any(x["id"] == task["id"] for x in pb1["tasks"]))

            # Reassign from Employee A (Dept A) to Employee B (Dept B) -> disappears from A, appears for B!
            st_re, _ = _api(self.base, "PATCH", f"/api/tasks/{task['id']}", self.unit_tok, {
                "assignee_id": self.emp_b["id"],
            })
            self.assertEqual(st_re, 200)
            pa2 = qa.get(timeout=3)
            pb2 = qb.get(timeout=3)
            self.assertFalse(any(x["id"] == task["id"] for x in pa2["tasks"]))
            self.assertTrue(any(x["id"] == task["id"] for x in pb2["tasks"]))
        finally:
            broker.unsubscribe(sub_a)
            broker.unsubscribe(sub_b)
            broker.unsubscribe("broken-sub")


if __name__ == "__main__":
    unittest.main()
