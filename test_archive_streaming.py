"""Task archives: preserve a consistent snapshot without holding the store lock during compression."""
import os
import tempfile
import threading
import unittest
import zipfile
from unittest.mock import patch

from storage import SQLiteTaskStore


class TaskArchiveStreamingTest(unittest.TestCase):
    def test_compression_does_not_block_deletion_and_snapshot_stays_consistent(self):
        with tempfile.TemporaryDirectory() as td:
            store = SQLiteTaskStore(os.path.join(td, 'test.db'))
            store.ensure_bootstrap('Fixture123!')
            _, admin = store.authenticate('admin', 'Fixture123!')
            task, _ = store.create_task(admin, {'title': 'Archive fixture', 'is_personal': True})
            data = b'fixture contents'
            attachment = store.add_attachment(admin, task['id'], 'fixture.txt', data)
            result = []
            worker = None
            original_write = zipfile.ZipFile.write

            def write_with_concurrent_delete(zf, *args, **kwargs):
                nonlocal worker
                worker = threading.Thread(target=lambda: result.append(store.delete_attachment(admin, attachment['id'])))
                worker.start()
                worker.join(timeout=3)
                self.assertFalse(worker.is_alive(), 'archive compression holds the store lock')
                return original_write(zf, *args, **kwargs)

            try:
                with patch.object(zipfile.ZipFile, 'write', write_with_concurrent_delete):
                    name, arc_path, size = store.build_task_archive_file(admin, task['id'])
                try:
                    self.assertEqual(name, 'Archive fixture.zip')
                    self.assertEqual(size, os.path.getsize(arc_path))
                    self.assertEqual(result, [task['id']])
                    with zipfile.ZipFile(arc_path) as zf:
                        self.assertEqual(zf.read('файлы/fixture.txt'), data)
                        self.assertIn('fixture.txt', zf.read('описание_задачи.txt').decode('utf-8'))
                finally:
                    os.remove(arc_path)
            finally:
                if worker:
                    worker.join(timeout=5)

    def test_missing_attachment_fails_instead_of_silently_omitting_file(self):
        with tempfile.TemporaryDirectory() as td:
            store = SQLiteTaskStore(os.path.join(td, 'test.db'))
            store.ensure_bootstrap('Fixture123!')
            _, admin = store.authenticate('admin', 'Fixture123!')
            task, _ = store.create_task(admin, {'title': 'Archive fixture', 'is_personal': True})
            attachment = store.add_attachment(admin, task['id'], 'fixture.txt', b'fixture')
            _, path, _ = store.get_attachment_file_info(admin, attachment['id'])
            os.remove(path)
            with self.assertRaises(FileNotFoundError):
                store.build_task_archive_file(admin, task['id'])


if __name__ == '__main__':
    unittest.main()
