"""Task view response cache safety: bounds, RBAC, transactional invalidation, upgrade."""
import json
import os
import sqlite3
from contextlib import closing
import tempfile
import unittest
from unittest.mock import patch

import storage


class TaskViewCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = os.path.join(self.tmp.name, 'fixture.db')
        self.store = storage.SQLiteTaskStore(self.db_path, message_cooldown_sec=0)
        self.store.ensure_bootstrap('Fixture123!')
        self.token, self.admin = self.store.authenticate('admin', 'Fixture123!')
        self.dept_a = self.store.create_department('Отдел А')['id']
        self.dept_b = self.store.create_department('Отдел Б')['id']
        self.a = self.store.create_user('alpha', 'Fixture123!', 'Альфа', 'employee', self.dept_a)
        self.b = self.store.create_user('beta', 'Fixture123!', 'Бета', 'employee', self.dept_b)
        self.task_a, _ = self.store.create_task(self.admin, {'title': 'Задача А', 'assignee_id': self.a['id']})
        self.task_b, _ = self.store.create_task(self.admin, {'title': 'Задача Б', 'assignee_id': self.b['id']})
        self.private_a, _ = self.store.create_task(self.a, {'title': 'Личное А', 'is_personal': True})
        self.private_b, _ = self.store.create_task(self.b, {'title': 'Личное Б', 'is_personal': True})

    def get(self, user, **kwargs):
        return self.store.list_tasks_json_for_user(user, **kwargs)

    def parsed(self, user, **kwargs):
        data = json.loads(self.get(user, **kwargs))
        # The cached API shape and ordinary list path must match exactly.
        self.assertEqual(data, self.store.list_tasks_for_user(user, **kwargs))
        return {t['id']: t for t in data}

    def test_isolation_filters_and_session_touch_does_not_invalidate(self):
        a_body = self.get(self.a)
        b_body = self.get(self.b)
        self.assertIs(a_body, self.get(self.a))
        self.assertIs(b_body, self.get(self.b))
        self.assertNotEqual(a_body, b_body)
        self.assertEqual(set(self.parsed(self.a)), {self.task_a['id'], self.private_a['id']})
        self.assertEqual(set(self.parsed(self.b)), {self.task_b['id'], self.private_b['id']})
        self.assertEqual(set(self.parsed(self.admin)), {self.task_a['id'], self.task_b['id']})
        self.store.get_user_by_token(self.token)
        self.assertIs(a_body, self.get(self.a))
        self.assertIsNot(self.get(self.a, only_mine=True), a_body)
        self.assertEqual(self.parsed(self.a, archived_mode='only'), {})
        self.store.delete_task(self.admin, self.task_a['id'])
        self.assertNotIn(self.task_a['id'], self.parsed(self.a))
        self.assertIn(self.task_a['id'], self.parsed(self.a, archived_mode='only'))
        self.assertIn(self.task_a['id'], self.parsed(self.a, archived_mode='all'))

    def test_read_receipt_only_expires_the_readers_view(self):
        tid = self.task_a['id']
        self.store.add_question(self.admin, tid, 'Метрика')
        before, other = self.get(self.a), self.get(self.b)
        self.store.mark_task_read(self.a, tid)
        after = self.get(self.a)
        self.assertIsNot(before, after)
        self.assertIs(other, self.get(self.b))
        self.store.mark_task_read(self.a, tid)
        self.assertIs(after, self.get(self.a))
        self.assertEqual(self.parsed(self.a)[tid]['unread_count'], 0)
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute("DELETE FROM task_message_reads WHERE user_id=?", (self.a['id'],))
        self.assertEqual(self.parsed(self.a)[tid]['unread_count'], 1)
        self.assertIs(other, self.get(self.b))

    def test_messages_reads_attachments_coassignees_and_user_name(self):
        task_id = self.task_a['id']
        self.store.add_question(self.admin, task_id, 'Сообщение')
        first = self.parsed(self.a)[task_id]
        self.assertEqual(first['unread_count'], 1)
        self.store.mark_task_read(self.a, task_id)
        self.assertEqual(self.parsed(self.a)[task_id]['unread_count'], 0)
        attachment = self.store.add_attachment(self.a, task_id, 'note.txt', b'fixture')
        self.assertEqual(self.parsed(self.a)[task_id]['attachments'][0]['id'], attachment['id'])
        self.store.delete_attachment(self.a, attachment['id'])
        self.assertEqual(self.parsed(self.a)[task_id]['attachments'], [])
        # Independent writer changes coassignee visibility and display name.
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute('INSERT INTO task_coassignees(task_id,user_id) VALUES (?,?)', (task_id,self.b['id']))
        self.assertIn(task_id, self.parsed(self.b))
        self.assertEqual(self.parsed(self.a)[task_id]['coassignees'], ['Бета'])
        self.store.update_user(self.b['id'], {'full_name':'Бета обновлена'})
        self.assertEqual(self.parsed(self.a)[task_id]['coassignees'], ['Бета обновлена'])
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute('DELETE FROM task_coassignees WHERE task_id=? AND user_id=?',(task_id,self.b['id']))
        self.assertNotIn(task_id, self.parsed(self.b))

    def test_external_transaction_rollback_and_commit(self):
        task_id = self.task_a['id']
        cached = self.get(self.a)
        db = sqlite3.connect(self.db_path)
        try:
            db.execute('UPDATE tasks SET title=? WHERE id=?',('Uncommitted',task_id))
            self.assertIs(cached, self.get(self.a))  # WAL reader sees only committed revision
            db.rollback()
            self.assertIs(cached, self.get(self.a))  # revision UPDATE rolled back too
            db.execute('UPDATE tasks SET title=? WHERE id=?',('Committed',task_id))
            db.commit()
            self.assertEqual(self.parsed(self.a)[task_id]['title'], 'Committed')
            self.assertIsNot(cached, self.get(self.a))
        finally:
            db.close()

    def test_role_department_change_and_deactivation_reject_stale_actor(self):
        old = self.a
        self.store.update_user(old['id'], {'role':'dept_head'})
        head = self.store.get_user(old['id'])
        self.get(head)
        with self.assertRaises(PermissionError):
            self.get(old)  # previous role can't reuse old body
        self.store.update_user(head['id'], {'department_id':self.dept_b})
        moved = self.store.get_user(head['id'])
        with self.assertRaises(PermissionError):
            self.get(head)
        self.assertIn(self.task_b['id'], self.parsed(moved))
        self.store.update_user(moved['id'], {'role':'employee'})
        demoted = self.store.get_user(moved['id'])
        with self.assertRaises(PermissionError):
            self.get(moved)
        self.assertNotIn(self.task_b['id'], self.parsed(demoted))
        self.store.update_user(demoted['id'], {'is_active':False})
        with self.assertRaises(PermissionError):
            self.get(demoted)

    def test_migration_creates_triggers_for_existing_database(self):
        # Simulate previous release's schema by dropping only this new revision mechanism.
        with closing(sqlite3.connect(self.db_path)) as db, db:
            names = db.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'task_view_revision_%'").fetchall()
            self.assertEqual(len(names),21)
            for (name,) in names:
                db.execute('DROP TRIGGER "' + name + '"')
            db.execute("DELETE FROM meta WHERE key='task_view_revision'")
        self.store = storage.SQLiteTaskStore(self.db_path)
        self.get(self.a)
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute('UPDATE tasks SET title=? WHERE id=?',('After upgrade',self.task_a['id']))
        self.assertEqual(self.parsed(self.a)[self.task_a['id']]['title'], 'After upgrade')

    def test_cache_entry_and_byte_bounds_and_oversize_bypass(self):
        with patch.object(storage, 'TASK_JSON_CACHE_MAX_ENTRIES', 2):
            a_body = self.get(self.a)
            self.get(self.b)
            self.get(self.admin)
            self.assertEqual(len(self.store._task_json_cache), 2)
            self.assertIsNot(a_body, self.get(self.a))
        # Trigger invalidation, then make the cache smaller than one view.
        self.store.add_question(self.a, self.task_a['id'], 'Новое сообщение')
        with patch.object(storage, 'TASK_JSON_CACHE_MAX_BYTES', 10):
            body = self.get(self.a)
            self.assertGreater(len(body), 10)
            self.assertIsNot(body, self.get(self.a))
            self.assertEqual(self.store._task_json_cache_bytes, 0)
            self.assertEqual(len(self.store._task_json_cache), 0)
        # A cap sufficient for only one entry must evict the previous user's body.
        max_size = max(len(self.get(self.a)), len(self.get(self.b)))
        self.store.add_question(self.admin,self.task_b['id'],'x')
        with patch.object(storage, 'TASK_JSON_CACHE_MAX_BYTES', max_size + 512):
            self.get(self.a)
            self.get(self.b)
            self.assertLessEqual(self.store._task_json_cache_bytes, max_size + 512)
            self.assertEqual(self.store._task_json_cache_bytes, sum(map(len,self.store._task_json_cache.values())))


if __name__ == '__main__':
    unittest.main()
