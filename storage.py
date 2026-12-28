"""SQLite storage, authentication, RBAC, and two-stage workflow for TaskWidget Offline.

100% Python standard library (sqlite3, hashlib, hmac, secrets) for offline Windows LAN builds.
"""
from __future__ import annotations

import calendar
import csv
import datetime
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
import zipfile
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as xml_escape

import update_security

ROLES = ("employee", "dept_head", "unit_head", "admin")
MANAGER_ROLES = ("dept_head", "unit_head", "admin")
PBKDF2_ITERATIONS = 200_000
MAX_ATTACHMENT_BYTES = 50 * 1024 * 1024  # 50 MiB
MAX_ATTACHMENTS_PER_TASK = 5
MESSAGE_COOLDOWN_SEC = 3.0
HYDRATE_BATCH_SIZE = 450
TASK_JSON_CACHE_MAX_BYTES = 16 * 1024 * 1024
TASK_JSON_CACHE_MAX_ENTRIES = 32
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 1024
SESSION_IDLE_SECONDS = 30 * 60
SESSION_MAX_SECONDS = 12 * 60 * 60
REMEMBER_IDLE_SECONDS = 7 * 24 * 60 * 60
REMEMBER_MAX_SECONDS = 30 * 24 * 60 * 60


class RateLimitError(ValueError):
    """Raised when a user sends discussion messages too frequently."""


class ConflictError(ValueError):
    """Raised when concurrent state changes or blocked operations prevent an action (HTTP 409)."""

ALLOWED_ATTACHMENT_EXTS: Dict[str, Tuple[str, Tuple[bytes, ...]]] = {
    # Word
    ".doc": ("application/msword", (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",)),
    ".docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", (b"PK\x03\x04", b"PK\x05\x06")),
    # Excel
    ".xls": ("application/vnd.ms-excel", (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",)),
    ".xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", (b"PK\x03\x04", b"PK\x05\x06")),
    # PDF
    ".pdf": ("application/pdf", (b"%PDF-",)),
    # Images
    ".png": ("image/png", (b"\x89PNG\r\n\x1a\n",)),
    ".jpg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".jpeg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".webp": ("image/webp", (b"RIFF",)),
    ".bmp": ("image/bmp", (b"BM",)),
    # Text
    ".txt": ("text/plain; charset=utf-8", ()),
    ".csv": ("text/csv; charset=utf-8", ()),
    ".md": ("text/markdown; charset=utf-8", ()),
    ".rtf": ("application/rtf", (b"{\\rtf",)),
    # Archives
    ".zip": ("application/zip", (b"PK\x03\x04", b"PK\x05\x06")),
    ".7z": ("application/x-7z-compressed", (b"7z\xbc\xaf\x27\x1c",)),
    ".rar": ("application/vnd.rar", (b"Rar!\x1a\x07",)),
}
EXECUTABLE_SIGNATURES = (b"MZ", b"\x7fELF", b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xca\xfe\xba\xbe")


def sanitize_filename(name: str) -> str:
    """Clean a client filename, blocking traversal and invalid filesystem chars while keeping Cyrillic."""
    base = os.path.basename(str(name or "").replace("\\", "/")).strip()
    base = re.sub(r'[\x00-\x1f<>:"/\\|?*]+', "_", base).strip(". ")
    return base[:180]


def validate_attachment(filename: str, payload: bytes) -> Tuple[str, str, str]:
    """Validate extension, size (<=50 MiB), and magic bytes. Returns (safe_name, ext, mime_type)."""
    raw_name = str(filename or "").strip()
    if not raw_name or "/" in raw_name or "\\" in raw_name or ".." in raw_name:
        raise ValueError("Недопустимое имя файла")
    safe_name = sanitize_filename(raw_name)
    if not safe_name:
        raise ValueError("Пустое имя файла")
    _, ext = os.path.splitext(safe_name)
    ext = ext.lower()
    if ext not in ALLOWED_ATTACHMENT_EXTS:
        raise ValueError(f"Тип файла '{ext or 'без расширения'}' не разрешён")
    if len(payload) == 0:
        raise ValueError("Файл пустой")
    if len(payload) > MAX_ATTACHMENT_BYTES:
        raise ValueError("Размер файла превышает 50 МБ")

    mime_type, signatures = ALLOWED_ATTACHMENT_EXTS[ext]
    if signatures:
        if not any(payload.startswith(sig) for sig in signatures):
            raise ValueError("Содержимое файла не соответствует расширению")
        if ext == ".webp" and payload[8:12] != b"WEBP":
            raise ValueError("Некорректный файл WEBP")
    else:
        # Text formats (.txt, .csv, .md): block NUL bytes and binary executables
        if b"\x00" in payload[:8192] or any(payload.startswith(sig) for sig in EXECUTABLE_SIGNATURES):
            raise ValueError("Текстовый файл содержит недопустимые бинарные данные")
    return safe_name, ext, mime_type


def normalize_text(text: str) -> str:
    cleaned = str(text or "").lower().replace("ё", "е")
    cleaned = re.sub(r"[^a-zа-я0-9]+", " ", cleaned)
    return " ".join(cleaned.split())


def check_new_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Пароль должен содержать не менее {MIN_PASSWORD_LENGTH} символов")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValueError(f"Пароль должен содержать не более {MAX_PASSWORD_LENGTH} символов")


def hash_password(password: str, salt: Optional[str] = None) -> str:
    if not password:
        raise ValueError("Пароль не может быть пустым")
    salt_hex = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt_hex),
        PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt_hex}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, iters_s, salt_hex, expected_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            int(iters_s),
        )
        return hmac.compare_digest(dk.hex(), expected_hex)
    except (ValueError, TypeError):
        return False


def _manual_task_date(value: Any) -> str:
    """Normalize a manually entered task deadline; import/migration has its own parser."""
    try:
        return datetime.date.fromisoformat(str(value).strip()).isoformat()
    except ValueError as exc:
        raise ValueError("Укажите корректный срок в формате ГГГГ-ММ-ДД") from exc


def _now_iso() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _now_display() -> str:
    return datetime.datetime.now().strftime("%d.%m.%Y %H:%M")


class SQLiteTaskStore:
    """Thread-safe SQLite store with RBAC, personal tasks, 2-stage workflow, and JSON migration."""

    def __init__(
        self,
        db_path: str,
        legacy_json_path: Optional[str] = None,
        uploads_dir: Optional[str] = None,
        message_cooldown_sec: float = MESSAGE_COOLDOWN_SEC,
    ):
        self.db_path = db_path
        self.legacy_json_path = legacy_json_path
        self.uploads_dir = uploads_dir or os.path.join(os.path.dirname(os.path.abspath(db_path)), "server_uploads")
        self.updates_dir = os.path.join(os.path.dirname(os.path.abspath(db_path)), "client_updates")
        self.message_cooldown_sec = float(message_cooldown_sec)
        self._last_msg_ts: Dict[Tuple[int, str], float] = {}
        os.makedirs(self.uploads_dir, exist_ok=True)
        os.makedirs(self.updates_dir, exist_ok=True)
        self._lock = threading.RLock()
        self._task_json_cache = OrderedDict()  # key: user identity + permissions + filters
        self._task_json_cache_revision = None
        self._shared_tasks: Dict[str, Dict[str, Any]] = {}  # hydrated tasks of one data revision, for all users
        self._shared_tasks_revision = None
        self._cache_hits = self._cache_misses = 0
        # Bound concurrent encodes and avoid duplicate work for the same account.
        self._encoders = [threading.Lock() for _ in range(2)]
        self._task_json_cache_bytes = 0
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA temp_store = MEMORY")
        conn.execute("PRAGMA busy_timeout = 10000")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS departments (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT NOT NULL UNIQUE,
                        parent_id INTEGER REFERENCES departments(id) ON DELETE SET NULL,
                        created_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS users (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        login TEXT NOT NULL UNIQUE,
                        login_norm TEXT NOT NULL UNIQUE,
                        full_name TEXT NOT NULL,
                        full_name_norm TEXT NOT NULL,
                        password_hash TEXT NOT NULL,
                        role TEXT NOT NULL CHECK (role IN ('employee', 'dept_head', 'unit_head', 'admin')),
                        department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL,
                        is_active INTEGER NOT NULL DEFAULT 1,
                        created_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS sessions (
                        token TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        remember INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL,
                        last_seen_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS tasks (
                        id TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        date TEXT NOT NULL,
                        deadline_raw TEXT NOT NULL DEFAULT '',
                        assignee TEXT NOT NULL DEFAULT '',
                        assignee_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                        department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL,
                        created_by TEXT NOT NULL DEFAULT '',
                        created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                        owner_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                        is_personal INTEGER NOT NULL DEFAULT 0,
                        direct_from_unit_head INTEGER NOT NULL DEFAULT 0,
                        reviewer_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                        review_stage TEXT NOT NULL DEFAULT '',
                        needs_binding INTEGER NOT NULL DEFAULT 0,
                        project TEXT NOT NULL DEFAULT 'План работы',
                        tag TEXT NOT NULL DEFAULT 'Без тега',
                        color TEXT NOT NULL DEFAULT '#D8F3DC',
                        start_hour INTEGER,
                        duration INTEGER NOT NULL DEFAULT 1,
                        done INTEGER NOT NULL DEFAULT 0,
                        in_progress INTEGER NOT NULL DEFAULT 0,
                        review INTEGER NOT NULL DEFAULT 0,
                        returned INTEGER NOT NULL DEFAULT 0,
                        accepted INTEGER NOT NULL DEFAULT 0,
                        accepted_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                        archived INTEGER NOT NULL DEFAULT 0,
                        archived_at TEXT NOT NULL DEFAULT '',
                        requested_date TEXT NOT NULL DEFAULT '',
                        requested_date_reason TEXT NOT NULL DEFAULT '',
                        requested_date_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                        requested_date_by_name TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS ix_tasks_assignee ON tasks(assignee_id);
                    CREATE INDEX IF NOT EXISTS ix_tasks_dept ON tasks(department_id);
                    CREATE INDEX IF NOT EXISTS ix_tasks_owner ON tasks(owner_id, is_personal);

                    CREATE TABLE IF NOT EXISTS task_messages (
                        seq INTEGER PRIMARY KEY AUTOINCREMENT,
                        id TEXT NOT NULL UNIQUE,
                        task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                        author TEXT NOT NULL,
                        author_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                        is_admin INTEGER NOT NULL DEFAULT 0,
                        text TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS task_history (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                        actor_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                        actor_name TEXT NOT NULL,
                        action TEXT NOT NULL,
                        from_state TEXT NOT NULL DEFAULT '',
                        to_state TEXT NOT NULL DEFAULT '',
                        note TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS task_attachments (
                        id TEXT PRIMARY KEY,
                        task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                        original_name TEXT NOT NULL,
                        stored_name TEXT NOT NULL UNIQUE,
                        mime_type TEXT NOT NULL,
                        size_bytes INTEGER NOT NULL,
                        sha256 TEXT NOT NULL,
                        uploaded_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                        uploaded_by_name TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS ix_attachments_task ON task_attachments(task_id);

                    CREATE TABLE IF NOT EXISTS task_coassignees (
                        task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        PRIMARY KEY (task_id, user_id)
                    );

                    CREATE INDEX IF NOT EXISTS ix_coassignees_user ON task_coassignees(user_id);

                    CREATE TABLE IF NOT EXISTS task_message_reads (
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                        last_read_seq INTEGER NOT NULL DEFAULT 0,
                        PRIMARY KEY (user_id, task_id)
                    );

                    CREATE TABLE IF NOT EXISTS plans (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT NOT NULL,
                        period TEXT NOT NULL,
                        department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL,
                        created_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS ix_plans_lookup ON plans(period, name);

                    CREATE TABLE IF NOT EXISTS plan_import_ops (
                        op_id TEXT PRIMARY KEY,
                        plan_id INTEGER REFERENCES plans(id) ON DELETE SET NULL,
                        actor_id INTEGER,
                        file_sha256 TEXT NOT NULL,
                        snapshot_hash TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'preview',
                        preview_json TEXT NOT NULL DEFAULT '{}',
                        result_json TEXT NOT NULL DEFAULT '{}',
                        created_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS meta (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    );
                    """
                )
                # Idempotent schema upgrade for existing SQLite databases
                cols = {r["name"] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()}
                if "archived" not in cols:
                    conn.execute("ALTER TABLE tasks ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")
                if "archived_at" not in cols:
                    conn.execute("ALTER TABLE tasks ADD COLUMN archived_at TEXT NOT NULL DEFAULT ''")
                if "requested_date" not in cols:
                    conn.execute("ALTER TABLE tasks ADD COLUMN requested_date TEXT NOT NULL DEFAULT ''")
                if "requested_date_reason" not in cols:
                    conn.execute("ALTER TABLE tasks ADD COLUMN requested_date_reason TEXT NOT NULL DEFAULT ''")
                if "requested_date_by_id" not in cols:
                    conn.execute("ALTER TABLE tasks ADD COLUMN requested_date_by_id INTEGER")
                if "requested_date_by_name" not in cols:
                    conn.execute("ALTER TABLE tasks ADD COLUMN requested_date_by_name TEXT NOT NULL DEFAULT ''")
                if "completion_ref" not in cols:
                    conn.execute("ALTER TABLE tasks ADD COLUMN completion_ref TEXT NOT NULL DEFAULT ''")
                if "plan_id" not in cols:
                    conn.execute("ALTER TABLE tasks ADD COLUMN plan_id INTEGER REFERENCES plans(id) ON DELETE SET NULL")

                # One-time migration: old bearer tokens were kept in plaintext.
                if not conn.execute("SELECT 1 FROM meta WHERE key = 'hashed_sessions_v1'").fetchone():
                    conn.execute("DELETE FROM sessions")
                    conn.execute("INSERT INTO meta(key, value) VALUES ('hashed_sessions_v1', '1')")
                conn.execute("CREATE INDEX IF NOT EXISTS ix_sessions_user ON sessions(user_id)")

                # Stage 5 verified composite indexes
                conn.execute("CREATE INDEX IF NOT EXISTS ix_messages_task_seq ON task_messages(task_id, seq)")
                conn.execute("CREATE INDEX IF NOT EXISTS ix_history_task_id ON task_history(task_id, id)")
                conn.execute("CREATE INDEX IF NOT EXISTS ix_tasks_arch_pers_date ON tasks(archived, is_personal, date)")
                conn.execute("CREATE INDEX IF NOT EXISTS ix_tasks_plan ON tasks(plan_id)")
                # Revision is changed in the SAME SQLite transaction as every task-view dependency.
                # Sessions are intentionally absent: touching a session does not alter a task view.
                # The triggers also cover direct SQL writes, imports, and foreign-key cascades.
                conn.execute("INSERT OR IGNORE INTO meta(key,value) VALUES ('task_view_revision','0')")
                # Read receipts change unread_count only for their owner. Replace
                # 7.3's global triggers in the same schema-upgrade transaction.
                for action, refs in (("INSERT", ["NEW"]), ("DELETE", ["OLD"]), ("UPDATE", ["OLD", "NEW"])):
                    name = "task_view_revision_task_message_reads_" + action.lower()
                    conn.execute(f"DROP TRIGGER IF EXISTS {name}")
                    statements = ""
                    for ref in refs:
                        key = f"'read_revision:' || {ref}.user_id"
                        statements += f"""
                            INSERT OR IGNORE INTO meta(key,value) VALUES ({key},'0');
                            UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = {key};
                        """
                    guard = ("WHEN OLD.user_id != NEW.user_id OR OLD.task_id != NEW.task_id "
                             "OR OLD.last_read_seq != NEW.last_read_seq") if action == "UPDATE" else ""
                    conn.execute(f"""CREATE TRIGGER {name} AFTER {action} ON task_message_reads
                                     {guard} BEGIN {statements} END""")
                for table in ("tasks", "task_messages", "task_attachments",
                              "task_coassignees", "users", "departments"):
                    for action in ("INSERT", "UPDATE", "DELETE"):
                        conn.execute(f"""CREATE TRIGGER IF NOT EXISTS task_view_revision_{table}_{action.lower()}
                            AFTER {action} ON {table} BEGIN
                              UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'task_view_revision';
                            END""")
                conn.commit()
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # Bootstrap & Legacy JSON Migration
    # ------------------------------------------------------------------
    def ensure_bootstrap(self, admin_password: Optional[str] = None) -> Optional[str]:
        """Create default unit/department and admin account if users table is empty.

        Returns generated plaintext password ONLY when a new admin was created without
        an explicit password, so the caller can display/save it once.
        """
        with self._lock:
            conn = self._connect()
            try:
                count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                if count > 0:
                    return None
                now = _now_iso()
                cur = conn.execute(
                    "INSERT INTO departments(name, parent_id, created_at) VALUES (?, NULL, ?)",
                    ("Подразделение", now),
                )
                unit_id = cur.lastrowid
                conn.execute(
                    "INSERT INTO departments(name, parent_id, created_at) VALUES (?, ?, ?)",
                    ("Основной отдел", unit_id, now),
                )
                generated = None
                pwd = admin_password
                if not pwd:
                    generated = secrets.token_urlsafe(10)
                    pwd = generated
                check_new_password(pwd)
                conn.execute(
                    """INSERT INTO users
                       (login, login_norm, full_name, full_name_norm, password_hash, role, department_id, is_active, created_at)
                       VALUES (?, ?, ?, ?, ?, 'admin', ?, 1, ?)""",
                    ("admin", "admin", "Администратор", normalize_text("Администратор"), hash_password(pwd), unit_id, now),
                )
                conn.commit()
                return generated
            finally:
                conn.close()

    def migrate_legacy_json(self, json_path: Optional[str] = None) -> Dict[str, int]:
        """One-time safe import from legacy server_tasks.json without modifying the source file."""
        path = json_path or self.legacy_json_path
        if not path or not os.path.exists(path):
            return {"migrated": 0, "bound": 0, "needs_binding": 0}
        with self._lock:
            conn = self._connect()
            try:
                already = conn.execute("SELECT value FROM meta WHERE key = 'legacy_json_migrated'").fetchone()
                if already:
                    return {"migrated": 0, "bound": 0, "needs_binding": 0}
                with open(path, "r", encoding="utf-8") as f:
                    legacy_tasks = json.load(f)
                if not isinstance(legacy_tasks, list):
                    return {"migrated": 0, "bound": 0, "needs_binding": 0}

                migrated = 0
                bound = 0
                unbound = 0
                for item in legacy_tasks:
                    if not isinstance(item, dict) or not item.get("title"):
                        continue
                    tid = str(item.get("id") or uuid.uuid4())
                    if conn.execute("SELECT 1 FROM tasks WHERE id = ?", (tid,)).fetchone():
                        continue
                    assignee_txt = str(item.get("assignee") or "").strip()
                    matched_user, ambiguous = self._match_user_by_text(conn, assignee_txt)
                    assignee_id = matched_user["id"] if matched_user else None
                    dept_id = matched_user["department_id"] if matched_user else None
                    needs_binding = 1 if (assignee_txt and (ambiguous or matched_user is None)) else 0
                    if matched_user:
                        bound += 1
                    elif needs_binding:
                        unbound += 1

                    done = 1 if item.get("done") else 0
                    review = 1 if (item.get("review") and not done) else 0
                    review_stage = "dept_head" if review else ""
                    conn.execute(
                        """INSERT INTO tasks
                           (id, title, date, deadline_raw, assignee, assignee_id, department_id,
                            created_by, created_by_id, owner_id, is_personal, direct_from_unit_head,
                            reviewer_id, review_stage, needs_binding, project, tag, color,
                            start_hour, duration, done, in_progress, review, returned, accepted, created_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, 0, 0, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            tid,
                            str(item.get("title", "")).strip(),
                            str(item.get("date") or datetime.date.today().isoformat()),
                            str(item.get("deadline_raw") or ""),
                            assignee_txt,
                            assignee_id,
                            dept_id,
                            str(item.get("created_by") or "legacy_json"),
                            review_stage,
                            needs_binding,
                            str(item.get("project") or "План работы"),
                            str(item.get("tag") or "Без тега"),
                            str(item.get("color") or "#D8F3DC"),
                            item.get("start_hour"),
                            int(item.get("duration") or 1),
                            done,
                            1 if (item.get("in_progress") and not done and not review) else 0,
                            review,
                            1 if (item.get("returned") and not done and not review) else 0,
                            1 if item.get("accepted") else 0,
                            _now_iso(),
                        ),
                    )
                    for q in item.get("questions") or []:
                        if not isinstance(q, dict) or not q.get("text"):
                            continue
                        conn.execute(
                            """INSERT OR IGNORE INTO task_messages
                               (id, task_id, author, author_id, is_admin, text, created_at)
                               VALUES (?, ?, ?, NULL, ?, ?, ?)""",
                            (
                                str(q.get("id") or uuid.uuid4()),
                                tid,
                                str(q.get("author") or "Пользователь"),
                                1 if q.get("is_admin") else 0,
                                str(q.get("text")),
                                str(q.get("created_at") or _now_display()),
                            ),
                        )
                    conn.execute(
                        """INSERT INTO task_history(task_id, actor_id, actor_name, action, from_state, to_state, note, created_at)
                           VALUES (?, NULL, 'Миграция', 'migrated', '', ?, ?, ?)""",
                        (
                            tid,
                            "done" if done else ("review" if review else "open"),
                            "Требует привязки ФИО" if needs_binding else "Перенесено из server_tasks.json",
                            _now_iso(),
                        ),
                    )
                    migrated += 1

                conn.execute(
                    "INSERT OR REPLACE INTO meta(key, value) VALUES ('legacy_json_migrated', ?)",
                    (_now_iso(),),
                )
                conn.commit()
                return {"migrated": migrated, "bound": bound, "needs_binding": unbound}
            finally:
                conn.close()

    def _match_user_by_text(
        self,
        conn: sqlite3.Connection,
        text: str,
        users_cache: Optional[List[Dict[str, Any]]] = None,
    ) -> Tuple[Optional[Dict[str, Any]], bool]:
        """Match legacy text (login or FIO) against active users.

        Returns (user_dict_or_None, is_ambiguous). Ambiguous surnames return (None, True).
        """
        norm = normalize_text(text)
        if not norm or norm in ("все", "все сотрудники", "общая", "отдел", "всему подразделению", "всем"):
            return None, False
        rows = users_cache if users_cache is not None else [
            dict(r) for r in conn.execute("SELECT * FROM users WHERE is_active = 1").fetchall()
        ]

        # 1. Exact login or exact full name match
        exact = [u for u in rows if u["login_norm"] == norm or u["full_name_norm"] == norm]
        if len(exact) == 1:
            return exact[0], False
        if len(exact) > 1:
            return None, True

        # 2. Token match (e.g. 'Иванов И.И.' vs 'Иванов Иван Иванович' or 'Иванов')
        tokens = norm.split()
        candidates = []
        for u in rows:
            u_tokens = u["full_name_norm"].split()
            if not u_tokens:
                continue
            if tokens[0] == u_tokens[0]:
                if len(tokens) == 1:
                    candidates.append(u)
                else:
                    # Check initials / remaining tokens prefix match
                    ok = True
                    for idx, tok in enumerate(tokens[1:], start=1):
                        if idx < len(u_tokens) and u_tokens[idx].startswith(tok):
                            continue
                        ok = False
                        break
                    if ok:
                        candidates.append(u)
        if len(candidates) == 1:
            return candidates[0], False
        if len(candidates) > 1:
            return None, True
        return None, False

    # ------------------------------------------------------------------
    # Departments & Users
    # ------------------------------------------------------------------
    def list_departments(self) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT id, name, parent_id, created_at FROM departments ORDER BY id").fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    @staticmethod
    def _existing_department_id(conn: sqlite3.Connection, raw: Any, message: str = "Отдел не найден") -> Optional[int]:
        """Normalize a department id from a request; an unknown one is an error, not a duplicate-name failure."""
        if raw in (None, "", 0, "0"):
            return None
        try:
            dept_id = int(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(message) from exc
        if not conn.execute("SELECT 1 FROM departments WHERE id = ?", (dept_id,)).fetchone():
            raise ValueError(message)
        return dept_id

    def create_department(self, name: str, parent_id: Optional[int] = None) -> Dict[str, Any]:
        clean = name.strip()
        if not clean:
            raise ValueError("Название подразделения не может быть пустым")
        with self._lock:
            conn = self._connect()
            try:
                parent_id = self._existing_department_id(conn, parent_id, "Вышестоящее подразделение не найдено")
                cur = conn.execute(
                    "INSERT INTO departments(name, parent_id, created_at) VALUES (?, ?, ?)",
                    (clean, parent_id, _now_iso()),
                )
                conn.commit()
                row = conn.execute("SELECT id, name, parent_id, created_at FROM departments WHERE id = ?", (cur.lastrowid,)).fetchone()
                return dict(row)
            except sqlite3.IntegrityError as exc:
                raise ValueError("Подразделение с таким названием уже существует") from exc
            finally:
                conn.close()

    def update_department(self, dept_id: int, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Rename a department and/or reparent it to another unit/department (cycle-safe)."""
        with self._lock:
            conn = self._connect()
            try:
                cur_row = conn.execute("SELECT id, name, parent_id, created_at FROM departments WHERE id = ?", (dept_id,)).fetchone()
                if not cur_row:
                    return None
                new_name = cur_row["name"]
                new_parent = cur_row["parent_id"]
                if "name" in updates and updates["name"] is not None:
                    clean = str(updates["name"]).strip()
                    if not clean:
                        raise ValueError("Название подразделения не может быть пустым")
                    new_name = clean
                if "parent_id" in updates:
                    raw_pid = updates["parent_id"]
                    if raw_pid in (None, "", 0, "0"):
                        new_parent = None
                    else:
                        pid = int(raw_pid)
                        if pid == dept_id:
                            raise ValueError("Нельзя подчинить подразделение самому себе")
                        p_exists = conn.execute("SELECT id, parent_id FROM departments WHERE id = ?", (pid,)).fetchone()
                        if not p_exists:
                            raise ValueError("Вышестоящее подразделение не найдено")
                        # Cycle check: walk ancestors of pid
                        anc = p_exists["parent_id"]
                        seen = {pid}
                        while anc is not None:
                            if anc == dept_id:
                                raise ValueError("Обнаружена циклическая подчинённость подразделений")
                            if anc in seen:
                                break
                            seen.add(anc)
                            r_anc = conn.execute("SELECT parent_id FROM departments WHERE id = ?", (anc,)).fetchone()
                            anc = r_anc["parent_id"] if r_anc else None
                        new_parent = pid
                try:
                    conn.execute(
                        "UPDATE departments SET name = ?, parent_id = ? WHERE id = ?",
                        (new_name, new_parent, dept_id),
                    )
                    conn.commit()
                except sqlite3.IntegrityError as exc:
                    raise ValueError("Подразделение с таким названием уже существует") from exc
                row = conn.execute("SELECT id, name, parent_id, created_at FROM departments WHERE id = ?", (dept_id,)).fetchone()
                return dict(row) if row else None
            finally:
                conn.close()

    def delete_department(self, dept_id: int) -> bool:
        """Delete department safely: reparent children, detach users & tasks (no data loss)."""
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT id, parent_id FROM departments WHERE id = ?", (dept_id,)).fetchone()
                if not row:
                    return False
                old_parent = row["parent_id"]
                conn.execute("UPDATE departments SET parent_id = ? WHERE parent_id = ?", (old_parent, dept_id))
                conn.execute("UPDATE users SET department_id = NULL WHERE department_id = ?", (dept_id,))
                # A department-wide task must not become visible to everybody once its department is gone:
                # hand it back to the managers for a new assignment.
                conn.execute(
                    """UPDATE tasks SET department_id = NULL,
                           needs_binding = CASE WHEN is_personal = 0 AND assignee_id IS NULL THEN 1 ELSE needs_binding END
                       WHERE department_id = ?""",
                    (dept_id,),
                )
                conn.execute("DELETE FROM departments WHERE id = ?", (dept_id,))
                conn.commit()
                return True
            finally:
                conn.close()

    def delete_user(self, actor: Dict[str, Any], user_id: int) -> bool:
        """Delete user safely: block self-delete & last active admin, unbind work tasks."""
        if actor["id"] == user_id:
            raise ValueError("Нельзя удалить собственную учётную запись")
        with self._lock:
            conn = self._connect()
            try:
                target = conn.execute("SELECT id, role, is_active FROM users WHERE id = ?", (user_id,)).fetchone()
                if not target:
                    return False
                self._check_user_management(actor, target["role"])
                if target["role"] == "admin" and target["is_active"]:
                    other_admins = conn.execute(
                        "SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1 AND id != ?",
                        (user_id,),
                    ).fetchone()[0]
                    if other_admins < 1:
                        raise ValueError("Нельзя удалить единственного активного администратора")
                conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
                conn.execute("DELETE FROM task_coassignees WHERE user_id = ?", (user_id,))
                # Delete user's private personal tasks and their uploaded files
                pers_rows = conn.execute(
                    "SELECT id FROM tasks WHERE is_personal = 1 AND owner_id = ?", (user_id,)
                ).fetchall()
                stored_files: List[str] = []
                for pr in pers_rows:
                    for a in conn.execute("SELECT stored_name FROM task_attachments WHERE task_id = ?", (pr["id"],)).fetchall():
                        stored_files.append(a["stored_name"])
                    conn.execute("DELETE FROM tasks WHERE id = ?", (pr["id"],))
                # Unbind work tasks assigned to deleted user so manager can reassign
                conn.execute(
                    "UPDATE tasks SET assignee_id = NULL, needs_binding = 1 WHERE is_personal = 0 AND assignee_id = ?",
                    (user_id,),
                )
                conn.execute("UPDATE tasks SET created_by_id = NULL WHERE created_by_id = ?", (user_id,))
                conn.execute("UPDATE tasks SET reviewer_id = NULL WHERE reviewer_id = ?", (user_id,))
                conn.execute("UPDATE tasks SET accepted_by_id = NULL WHERE accepted_by_id = ?", (user_id,))
                conn.execute("UPDATE tasks SET requested_date_by_id = NULL WHERE requested_date_by_id = ?", (user_id,))
                conn.execute("UPDATE task_messages SET author_id = NULL WHERE author_id = ?", (user_id,))
                conn.execute("UPDATE task_history SET actor_id = NULL WHERE actor_id = ?", (user_id,))
                conn.execute("UPDATE task_attachments SET uploaded_by_id = NULL WHERE uploaded_by_id = ?", (user_id,))
                conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
                conn.commit()
                for fname in stored_files:
                    self._remove_upload_file(fname)
                return True
            finally:
                conn.close()

    def _public_user(self, row: sqlite3.Row | Dict[str, Any]) -> Dict[str, Any]:
        d = dict(row)
        return {
            "id": d["id"],
            "login": d["login"],
            "full_name": d["full_name"],
            "role": d["role"],
            "department_id": d["department_id"],
            "department_name": d.get("department_name") or "",
            "is_active": bool(d["is_active"]),
            "is_admin": d["role"] in MANAGER_ROLES,
        }

    def create_user(
        self,
        login: str,
        password: str,
        full_name: str,
        role: str = "employee",
        department_id: Optional[int] = None,
        actor: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if actor is not None:
            self._check_user_management(actor, role)
        clean_login = login.strip()
        clean_name = full_name.strip() or clean_login
        if not clean_login:
            raise ValueError("Логин не может быть пустым")
        if role not in ROLES:
            raise ValueError(f"Недопустимая роль: {role}")
        check_new_password(password)
        pwd_hash = hash_password(password)
        with self._lock:
            conn = self._connect()
            try:
                department_id = self._existing_department_id(conn, department_id)
                cur = conn.execute(
                    """INSERT INTO users
                       (login, login_norm, full_name, full_name_norm, password_hash, role, department_id, is_active, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)""",
                    (
                        clean_login,
                        normalize_text(clean_login),
                        clean_name,
                        normalize_text(clean_name),
                        pwd_hash,
                        role,
                        department_id,
                        _now_iso(),
                    ),
                )
                conn.commit()
                return self.get_user(cur.lastrowid)  # type: ignore[return-value]
            except sqlite3.IntegrityError as exc:
                raise ValueError("Пользователь с таким логином уже существует") from exc
            finally:
                conn.close()

    @staticmethod
    def _check_user_management(actor: Dict[str, Any], target_role: str) -> None:
        if actor["role"] == "admin":
            return
        if actor["role"] != "unit_head" or target_role not in ("employee", "dept_head"):
            raise PermissionError("Недостаточно прав для управления этой учётной записью")

    def update_user(self, user_id: int, updates: Dict[str, Any],
                    actor: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                existing = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
                if not existing:
                    return None
                if actor is not None:
                    self._check_user_management(actor, existing["role"])
                    self._check_user_management(actor, updates.get("role", existing["role"]))
                if existing["role"] == "admin" and existing["is_active"] and (
                    updates.get("role", "admin") != "admin" or not updates.get("is_active", True)
                ):
                    others = conn.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND is_active=1 AND id != ?", (user_id,)).fetchone()[0]
                    if not others:
                        raise ValueError("Нельзя отключить или понизить единственного активного администратора")
                fields: List[str] = []
                params: List[Any] = []
                if "login" in updates and updates["login"] is not None:
                    new_login = str(updates["login"]).strip()
                    new_norm = normalize_text(new_login)
                    if not new_norm:
                        raise ValueError("Логин не может быть пустым")
                    dup = conn.execute(
                        "SELECT id FROM users WHERE login_norm = ? AND id != ?",
                        (new_norm, user_id),
                    ).fetchone()
                    if dup:
                        raise ValueError("Пользователь с таким логином уже существует")
                    fields.extend(["login = ?", "login_norm = ?"])
                    params.extend([new_login, new_norm])
                if "full_name" in updates and str(updates["full_name"]).strip():
                    fn = str(updates["full_name"]).strip()
                    fields.extend(["full_name = ?", "full_name_norm = ?"])
                    params.extend([fn, normalize_text(fn)])
                if "role" in updates:
                    if updates["role"] not in ROLES:
                        raise ValueError("Недопустимая роль")
                    fields.append("role = ?")
                    params.append(updates["role"])
                if "department_id" in updates:
                    fields.append("department_id = ?")
                    params.append(self._existing_department_id(conn, updates["department_id"]))
                if "is_active" in updates:
                    fields.append("is_active = ?")
                    params.append(1 if updates["is_active"] else 0)
                if updates.get("password"):
                    check_new_password(str(updates["password"]))
                    fields.append("password_hash = ?")
                    params.append(hash_password(str(updates["password"])))
                if fields:
                    params.append(user_id)
                    try:
                        conn.execute(f"UPDATE users SET {', '.join(fields)} WHERE id = ?", params)
                    except sqlite3.IntegrityError as exc:
                        raise ValueError("Пользователь с таким логином уже существует") from exc
                    if any(key in updates for key in ("password", "login", "role", "department_id", "is_active")):
                        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
                    conn.commit()
                return self.get_user(user_id)
            finally:
                conn.close()

    def _get_user_locked(self, conn: sqlite3.Connection, user_id: int) -> Optional[Dict[str, Any]]:
        row = conn.execute(
            """SELECT u.*, COALESCE(d.name, '') AS department_name
               FROM users u LEFT JOIN departments d ON d.id = u.department_id
               WHERE u.id = ?""",
            (user_id,),
        ).fetchone()
        return self._public_user(row) if row else None

    def get_user(self, user_id: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                return self._get_user_locked(conn, user_id)
            finally:
                conn.close()

    def list_users(self, requester: Dict[str, Any]) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                if requester["role"] in ("unit_head", "admin"):
                    rows = conn.execute(
                        """SELECT u.*, COALESCE(d.name, '') AS department_name
                           FROM users u LEFT JOIN departments d ON d.id = u.department_id
                           ORDER BY u.id"""
                    ).fetchall()
                elif requester["role"] == "dept_head":
                    rows = conn.execute(
                        """SELECT u.*, COALESCE(d.name, '') AS department_name
                           FROM users u LEFT JOIN departments d ON d.id = u.department_id
                           WHERE u.is_active = 1 AND (u.department_id = ? OR u.role IN ('unit_head', 'admin'))
                           ORDER BY u.id""",
                        (requester["department_id"],),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """SELECT u.*, COALESCE(d.name, '') AS department_name
                           FROM users u LEFT JOIN departments d ON d.id = u.department_id
                           WHERE u.is_active = 1 AND (u.id = ? OR u.department_id = ?)
                           ORDER BY u.id""",
                        (requester["id"], requester["department_id"]),
                    ).fetchall()
                return [self._public_user(r) for r in rows]
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # Authentication & Sessions
    # ------------------------------------------------------------------
    @staticmethod
    def _session_hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def authenticate(self, login: str, password: str, remember: bool = False) -> Optional[Tuple[str, Dict[str, Any]]]:
        norm = normalize_text(login)
        if not norm or not password or len(login) > 256 or len(password) > MAX_PASSWORD_LENGTH:
            return None
        # Do not keep the database lock during the expensive password check.
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT id, password_hash FROM users WHERE login_norm = ? AND is_active = 1", (norm,)).fetchone()
            finally:
                conn.close()
        if not row or not verify_password(password, row["password_hash"]):
            return None
        with self._lock:
            conn = self._connect()
            try:
                current = conn.execute("""SELECT u.*, COALESCE(d.name, '') AS department_name
                    FROM users u LEFT JOIN departments d ON d.id = u.department_id
                    WHERE u.id = ? AND u.login_norm = ? AND u.is_active = 1 AND u.password_hash = ?""",
                    (row["id"], norm, row["password_hash"])).fetchone()
                if not current:
                    return None
                token = secrets.token_urlsafe(32)
                now = _now_iso()
                # Prune long-expired sessions; detailed expiry is checked on use.
                cutoff = (datetime.datetime.now() - datetime.timedelta(seconds=REMEMBER_MAX_SECONDS)).strftime("%Y-%m-%d %H:%M:%S")
                conn.execute("DELETE FROM sessions WHERE created_at < ?", (cutoff,))
                conn.execute("INSERT INTO sessions(token, user_id, remember, created_at, last_seen_at) VALUES (?, ?, ?, ?, ?)",
                    (self._session_hash(token), row["id"], int(remember), now, now))
                conn.commit()
                return token, self._public_user(current)
            finally:
                conn.close()

    def get_user_by_token(self, token: str, touch: bool = True) -> Optional[Dict[str, Any]]:
        if not token or len(token) > 128:
            return None
        digest = self._session_hash(token)
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("""SELECT u.*, COALESCE(d.name, '') AS department_name,
                    s.created_at AS session_created, s.last_seen_at AS session_seen, s.remember AS session_remember
                    FROM sessions s JOIN users u ON u.id = s.user_id
                    LEFT JOIN departments d ON u.department_id = d.id
                    WHERE s.token = ? AND u.is_active = 1""", (digest,)).fetchone()
                if not row:
                    return None
                now = datetime.datetime.now()
                idle = REMEMBER_IDLE_SECONDS if row["session_remember"] else SESSION_IDLE_SECONDS
                maximum = REMEMBER_MAX_SECONDS if row["session_remember"] else SESSION_MAX_SECONDS
                try:
                    expires = ((now - datetime.datetime.strptime(row["session_created"], "%Y-%m-%d %H:%M:%S")).total_seconds() >= maximum or
                               (now - datetime.datetime.strptime(row["session_seen"], "%Y-%m-%d %H:%M:%S")).total_seconds() >= idle)
                except (ValueError, TypeError):
                    expires = True
                if expires:
                    conn.execute("DELETE FROM sessions WHERE token = ?", (digest,))
                    conn.commit()
                    return None
                if touch:
                    conn.execute("UPDATE sessions SET last_seen_at = ? WHERE token = ?", (_now_iso(), digest))
                    conn.commit()
                return self._public_user(row)
            finally:
                conn.close()

    def change_own_password(self, user_id: int, old_password: str, new_password: str, token: str) -> bool:
        """Change the user's own password; every other session of the user ends. False: wrong current password."""
        check_new_password(new_password)
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT password_hash FROM users WHERE id = ? AND is_active = 1", (user_id,)).fetchone()
            finally:
                conn.close()
        # As in authenticate(): no database lock during the expensive password checks.
        if not row or len(old_password) > MAX_PASSWORD_LENGTH or not verify_password(old_password, row["password_hash"]):
            return False
        if old_password == new_password:
            raise ValueError("Новый пароль совпадает с текущим")
        new_hash = hash_password(new_password)
        with self._lock:
            conn = self._connect()
            try:
                changed = conn.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ? AND is_active = 1 AND password_hash = ?",
                    (new_hash, user_id, row["password_hash"]),
                ).rowcount
                if changed:
                    conn.execute("DELETE FROM sessions WHERE user_id = ? AND token != ?", (user_id, self._session_hash(token)))
                conn.commit()
                return bool(changed)
            finally:
                conn.close()

    def logout(self, token: str) -> None:
        if not token or len(token) > 128:
            return
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM sessions WHERE token = ?", (self._session_hash(token),))
                conn.commit()
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # Visibility & Permissions
    # ------------------------------------------------------------------
    def _is_shared_assignee_text(self, raw_assignee: str) -> bool:
        raw = str(raw_assignee or "").strip().lower().replace("ё", "е")
        norm = normalize_text(raw)
        return (
            norm in ("все", "все сотрудники", "общая", "отдел", "всему подразделению", "всем")
            or norm.startswith("отдел ")
            or norm.startswith("подразделение ")
            or norm.startswith("все сотрудники")
            or raw.startswith("отдел:")
            or raw.startswith("подразделение:")
            or raw.startswith("все (")
            or raw.startswith("всем (")
        )

    def _is_shared_task(self, task: Dict[str, Any]) -> bool:
        if task["is_personal"] or task["assignee_id"] is not None or task["needs_binding"]:
            return False
        return self._is_shared_assignee_text(str(task.get("assignee") or ""))

    def _resolve_shared_target(
        self,
        conn: sqlite3.Connection,
        user: Dict[str, Any],
        shared_scope: str,
        raw_dept_id: Any,
        fallback_assignee: str = "",
    ) -> Tuple[str, Optional[int]]:
        if user["role"] == "employee":
            raise PermissionError("Ставить общие задачи может только руководитель или администратор")
        scope = shared_scope.strip().lower()
        if scope == "unit":
            if user["role"] not in ("unit_head", "admin"):
                raise PermissionError("Общую задачу на всё подразделение может поставить руководитель подразделения или администратор")
            label = fallback_assignee.strip() or "Все сотрудники (подразделение)"
            return label, None
        if scope == "department":
            if user["role"] == "dept_head":
                if raw_dept_id not in (None, "") and int(raw_dept_id) != user["department_id"]:
                    raise PermissionError("Начальник отдела может ставить общие задачи только своему отделу")
                dept_id = user["department_id"]
            else:
                if raw_dept_id in (None, ""):
                    raise ValueError("Укажите отдел для общей задачи")
                dept_id = int(raw_dept_id)
            if dept_id is None:
                raise ValueError("У пользователя не указан отдел")
            dept_row = conn.execute("SELECT id, name FROM departments WHERE id = ?", (dept_id,)).fetchone()
            if not dept_row:
                raise ValueError("Отдел не найден")
            return f"Отдел: {dept_row['name']}", int(dept_row["id"])
        raise ValueError("Недопустимый тип общей задачи")

    def _can_view(self, user: Dict[str, Any], task: Dict[str, Any]) -> bool:
        if task["is_personal"]:
            return task["owner_id"] == user["id"]
        role = user["role"]
        if role in ("unit_head", "admin"):
            return True
        if role == "dept_head":
            if task["department_id"] is not None and task["department_id"] == user["department_id"]:
                return True
            if task["assignee_id"] == user["id"] or task["created_by_id"] == user["id"]:
                return True
            if user["id"] in task.get("coassignee_ids", ()):
                return True
            if self._is_shared_task(task) and task["department_id"] is None:
                return True
            return False
        # employee
        if (
            task["assignee_id"] == user["id"]
            or (task["created_by_id"] == user["id"] and task["assignee_id"] in (None, user["id"]))
            or user["id"] in task.get("coassignee_ids", ())
        ):
            return True
        if self._is_shared_task(task):
            if task["department_id"] is None or task["department_id"] == user["department_id"]:
                return True
        return False

    def _can_edit_or_delete(self, user: Dict[str, Any], task: Dict[str, Any]) -> bool:
        if task["is_personal"]:
            return task["owner_id"] == user["id"]
        role = user["role"]
        if role in ("unit_head", "admin"):
            return True
        if role == "dept_head":
            if task["direct_from_unit_head"]:
                return False
            return (
                task["department_id"] == user["department_id"]
                or task["created_by_id"] == user["id"]
                or task["assignee_id"] == user["id"]
            )
        # employee can edit/delete only tasks they created themselves (never manager-assigned)
        return task["created_by_id"] == user["id"] and task["assignee_id"] in (None, user["id"])

    def _has_unit_head(self, conn: sqlite3.Connection) -> bool:
        row = conn.execute("SELECT 1 FROM users WHERE role = 'unit_head' AND is_active = 1 LIMIT 1").fetchone()
        return row is not None

    def _dept_head_ids(self, conn: sqlite3.Connection, department_id: Optional[int]) -> List[int]:
        if department_id is None:
            return []
        rows = conn.execute(
            "SELECT id FROM users WHERE role = 'dept_head' AND department_id = ? AND is_active = 1",
            (department_id,),
        ).fetchall()
        return [int(r["id"]) for r in rows]

    def _unit_head_ids(self, conn: sqlite3.Connection) -> List[int]:
        rows = conn.execute("SELECT id FROM users WHERE role = 'unit_head' AND is_active = 1").fetchall()
        return [int(r["id"]) for r in rows]

    def _active_user_ids(self, conn: sqlite3.Connection, department_id: Optional[int] = None) -> List[int]:
        if department_id is not None:
            rows = conn.execute(
                "SELECT id FROM users WHERE department_id = ? AND is_active = 1",
                (department_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT id FROM users WHERE is_active = 1").fetchall()
        return [int(r["id"]) for r in rows]

    def _task_executor_ids(self, task: Dict[str, Any]) -> List[int]:
        ids: List[int] = []
        if task.get("assignee_id") is not None:
            ids.append(int(task["assignee_id"]))
        for cid in task.get("coassignee_ids") or ():
            cid_i = int(cid)
            if cid_i not in ids:
                ids.append(cid_i)
        return ids

    def _build_notify(
        self,
        kind: str,
        task: Dict[str, Any],
        actor: Dict[str, Any],
        target_ids: List[Optional[int]],
        **extra: Any,
    ) -> Optional[Dict[str, Any]]:
        if task.get("is_personal"):
            return None
        actor_id = actor.get("id")
        seen: List[int] = []
        for uid in target_ids:
            if uid is None:
                continue
            uid_i = int(uid)
            if uid_i == actor_id or uid_i in seen:
                continue
            seen.append(uid_i)
        if not seen:
            return None
        ev: Dict[str, Any] = {
            "kind": kind,
            "task_id": task["id"],
            "title": task["title"],
            "author": actor["full_name"],
            "notify_user_ids": seen,
        }
        ev.update(extra)
        return ev

    def get_task_notification_targets(self, actor: Dict[str, Any], task_id: str) -> List[int]:
        """Return user IDs who should be notified about a new message on task_id (excluding actor)."""
        with self._lock:
            conn = self._connect()
            try:
                task = self._get_task_locked(conn, task_id)
                if task is None or task["is_personal"]:
                    return []
                raw: List[Optional[int]] = list(self._task_executor_ids(task))
                if task.get("created_by_id"):
                    raw.append(task["created_by_id"])
                if task.get("reviewer_id"):
                    raw.append(task["reviewer_id"])
                if task.get("direct_from_unit_head") or task.get("review_stage") == "dept_head":
                    raw.extend(self._dept_head_ids(conn, task.get("department_id")))
                if task.get("review_stage") == "unit_head":
                    raw.extend(self._unit_head_ids(conn))
                if self._is_shared_task(task):
                    raw.extend(self._active_user_ids(conn, task.get("department_id")))
                ev = self._build_notify("question_added", task, actor, raw)
                return ev["notify_user_ids"] if ev else []
            finally:
                conn.close()

    def _hydrate_tasks(
        self,
        conn: sqlite3.Connection,
        rows: List[sqlite3.Row],
        for_user_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        if not rows:
            return []
        all_ids = [r["id"] for r in rows]
        by_task: Dict[str, List[Dict[str, Any]]] = {}
        msg_meta_by_task: Dict[str, List[Tuple[int, Optional[int]]]] = {}
        reads_by_task: Dict[str, int] = {}
        att_by_task: Dict[str, List[Dict[str, Any]]] = {}
        co_ids_by_task: Dict[str, List[int]] = {}
        co_names_by_task: Dict[str, List[str]] = {}

        # Stage 5.3: chunk IN (...) queries well below SQLite 3.21's 999-parameter limit
        uid_int = int(for_user_id) if for_user_id is not None else None
        for start in range(0, len(all_ids), HYDRATE_BATCH_SIZE):
            chunk = all_ids[start : start + HYDRATE_BATCH_SIZE]
            placeholders = ",".join("?" for _ in chunk)

            msg_rows = conn.execute(
                f"""SELECT seq, id, task_id, author, author_id, is_admin, text, created_at
                    FROM task_messages WHERE task_id IN ({placeholders}) ORDER BY seq ASC""",
                chunk,
            ).fetchall()
            for m in msg_rows:
                msg_meta_by_task.setdefault(m["task_id"], []).append((int(m["seq"]), m["author_id"]))
                by_task.setdefault(m["task_id"], []).append(
                    {
                        "id": m["id"],
                        "author": m["author"],
                        "author_id": m["author_id"],
                        "is_admin": bool(m["is_admin"]),
                        "text": m["text"],
                        "created_at": m["created_at"],
                    }
                )

            if uid_int is not None:
                read_rows = conn.execute(
                    f"""SELECT task_id, last_read_seq FROM task_message_reads
                        WHERE user_id = ? AND task_id IN ({placeholders})""",
                    [uid_int] + chunk,
                ).fetchall()
                for rr in read_rows:
                    reads_by_task[rr["task_id"]] = int(rr["last_read_seq"])

            att_rows = conn.execute(
                f"""SELECT id, task_id, original_name, mime_type, size_bytes, uploaded_by_id, uploaded_by_name, created_at
                    FROM task_attachments WHERE task_id IN ({placeholders}) ORDER BY created_at ASC""",
                chunk,
            ).fetchall()
            for a in att_rows:
                att_by_task.setdefault(a["task_id"], []).append(dict(a))

            co_rows = conn.execute(
                f"""SELECT c.task_id, u.id AS user_id, u.full_name
                    FROM task_coassignees c
                    JOIN users u ON u.id = c.user_id
                    WHERE c.task_id IN ({placeholders})
                    ORDER BY u.id ASC""",
                chunk,
            ).fetchall()
            for c in co_rows:
                co_ids_by_task.setdefault(c["task_id"], []).append(int(c["user_id"]))
                co_names_by_task.setdefault(c["task_id"], []).append(str(c["full_name"]))

        result: List[Dict[str, Any]] = []
        # sqlite3.Row name access scans column names; zip once with the column schema.
        # Wide task rows benefit particularly (linear rather than repeated lookups).
        column_names = rows[0].keys()
        for r in rows:
            d = dict(zip(column_names, r))
            d["is_personal"] = bool(d["is_personal"])
            d["direct_from_unit_head"] = bool(d["direct_from_unit_head"])
            d["needs_binding"] = bool(d["needs_binding"])
            d["done"] = bool(d["done"])
            d["in_progress"] = bool(d["in_progress"])
            d["review"] = bool(d["review"])
            d["returned"] = bool(d["returned"])
            d["accepted"] = bool(d["accepted"])
            d["archived"] = bool(d.get("archived", 0))
            d["archived_at"] = str(d.get("archived_at") or "")
            d["requested_date"] = str(d.get("requested_date") or "")
            d["requested_date_reason"] = str(d.get("requested_date_reason") or "")
            d["requested_date_by_name"] = str(d.get("requested_date_by_name") or "")
            d["completion_ref"] = str(d.get("completion_ref") or "")
            d["questions"] = by_task.get(d["id"], [])
            if uid_int is not None:
                last_read = reads_by_task.get(d["id"], 0)
                d["unread_count"] = sum(
                    1 for m_seq, m_aid in msg_meta_by_task.get(d["id"], ())
                    if m_seq > last_read and m_aid != uid_int
                )
            else:
                d["unread_count"] = 0
            d["attachments"] = att_by_task.get(d["id"], [])
            d["coassignee_ids"] = co_ids_by_task.get(d["id"], [])
            d["coassignees"] = co_names_by_task.get(d["id"], [])
            result.append(d)
        return result

    def _shared_task_copies(self, conn: sqlite3.Connection, where_sql: str, params: List[Any],
                            uid: int) -> List[Dict[str, Any]]:
        """Tasks selected for one user; all but unread_count comes from the store shared between users.

        Call with self._lock held. The copies are shallow: nested lists (questions, attachments,
        coassignees) are shared, so treat them as read-only.
        """
        if not conn.in_transaction:
            conn.execute("BEGIN")  # The revision and the rows must come from one snapshot.
        row = conn.execute("SELECT value FROM meta WHERE key = 'task_view_revision'").fetchone()
        revision = row[0] if row else None
        if revision is None or revision != self._shared_tasks_revision:
            self._shared_tasks = {}
            self._shared_tasks_revision = revision
        shared = self._shared_tasks
        ids = [r[0] for r in conn.execute("SELECT id FROM tasks" + where_sql, params)]
        missing = [tid for tid in ids if tid not in shared]
        for start in range(0, len(missing), HYDRATE_BATCH_SIZE):
            chunk = missing[start : start + HYDRATE_BATCH_SIZE]
            rows = conn.execute(f"SELECT * FROM tasks WHERE id IN ({','.join('?' * len(chunk))})", chunk).fetchall()
            for task in self._hydrate_tasks(conn, rows):
                shared[task["id"]] = task
        unread = dict(conn.execute(
            """SELECT m.task_id, COUNT(*) FROM task_messages m
               LEFT JOIN task_message_reads r ON r.task_id = m.task_id AND r.user_id = ?
               WHERE m.seq > COALESCE(r.last_read_seq, 0) AND m.author_id IS NOT ?
               GROUP BY m.task_id""",
            (uid, uid),
        ).fetchall())
        return [dict(shared[tid], unread_count=unread.get(tid, 0)) for tid in ids]

    def _get_task_locked(self, conn: sqlite3.Connection, task_id: str) -> Optional[Dict[str, Any]]:
        row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if not row:
            return None
        return self._hydrate_tasks(conn, [row])[0]

    def _record_history(
        self,
        conn: sqlite3.Connection,
        task_id: str,
        actor: Dict[str, Any],
        action: str,
        from_state: str,
        to_state: str,
        note: str = "",
    ) -> None:
        conn.execute(
            """INSERT INTO task_history(task_id, actor_id, actor_name, action, from_state, to_state, note, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (task_id, actor["id"], actor["full_name"], action, from_state, to_state, note, _now_iso()),
        )

    @staticmethod
    def _state_label(task: Dict[str, Any]) -> str:
        if task["done"]:
            return "accepted" if task["accepted"] else "done"
        if task["review"]:
            return f"review:{task['review_stage'] or 'dept_head'}"
        if task["returned"]:
            return "returned"
        if task["in_progress"]:
            return "in_progress"
        return "new"

    # ------------------------------------------------------------------
    # Tasks CRUD & Two-Stage Workflow
    # ------------------------------------------------------------------
    def list_tasks_for_user(
        self,
        user: Dict[str, Any],
        only_mine: bool = False,
        archived_mode: str = "active",
    ) -> List[Dict[str, Any]]:
        """archived_mode: 'active' (default), 'only' (archived only), 'all'."""
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN")  # consistent snapshot for rows, messages, reads and attachments
                return self._list_tasks_for_user(conn, user, only_mine, archived_mode)
            finally:
                conn.close()

    def cache_metrics(self) -> Dict[str, int]:
        with self._lock:
            return dict(entries=len(self._task_json_cache), bytes=self._task_json_cache_bytes,
                        hits=self._cache_hits, misses=self._cache_misses)

    def list_tasks_json_for_user(self, user: Dict[str, Any], only_mine: bool = False,
                                 archived_mode: str = "active", *, limit: Optional[int] = None,
                                 offset: int = 0) -> bytes:
        """Authorize and hydrate in one snapshot, encode outside the store lock."""
        uid = int(user["id"])
        with self._encoders[uid % len(self._encoders)]:
            with self._lock:
                conn = self._connect()
                try:
                    conn.execute("BEGIN")
                    current = self._get_user_locked(conn, uid)
                    if (not current or not current["is_active"] or current["role"] != user["role"]
                            or current["department_id"] != user["department_id"]):
                        raise PermissionError("Права пользователя изменились, повторите вход")
                    versions = dict(conn.execute("SELECT key,value FROM meta WHERE key IN (?,?)",
                                                 ("task_view_revision", f"read_revision:{uid}")))
                    revision = versions.get("task_view_revision")
                    if revision is None or revision != self._task_json_cache_revision:
                        self._task_json_cache.clear()
                        self._task_json_cache_bytes = 0
                        self._task_json_cache_revision = revision
                    key = (uid, current["role"], current["department_id"], bool(only_mine), archived_mode,
                           versions.get(f"read_revision:{uid}"), limit, offset)
                    cached = self._task_json_cache.get(key)
                    if cached is not None:
                        self._cache_hits += 1
                        self._task_json_cache.move_to_end(key)
                        return cached
                    self._cache_misses += 1
                    data = self._list_tasks_for_user(conn, current, only_mine, archived_mode,
                                                     limit=limit, offset=offset)
                finally:
                    conn.close()
            body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            with self._lock:
                if (revision is not None and revision == self._task_json_cache_revision
                        and len(body) <= TASK_JSON_CACHE_MAX_BYTES):
                    while self._task_json_cache and (
                            self._task_json_cache_bytes + len(body) > TASK_JSON_CACHE_MAX_BYTES
                            or len(self._task_json_cache) >= TASK_JSON_CACHE_MAX_ENTRIES):
                        _, evicted = self._task_json_cache.popitem(last=False)
                        self._task_json_cache_bytes -= len(evicted)
                    self._task_json_cache[key] = body
                    self._task_json_cache_bytes += len(body)
            return body

    def _list_tasks_for_user(self, conn: sqlite3.Connection, user: Dict[str, Any],
                             only_mine: bool, archived_mode: str, *, limit: Optional[int] = None,
                             offset: int = 0) -> List[Dict[str, Any]]:
        uid = int(user["id"])
        role = user["role"]
        dept_id = user.get("department_id")

        where_parts: List[str] = []
        params: List[Any] = []

        if archived_mode == "only":
            where_parts.append("archived = 1")
            order_sql = "ORDER BY archived_at DESC, date ASC, created_at ASC, rowid ASC"
        elif archived_mode == "all":
            order_sql = "ORDER BY date ASC, created_at ASC, rowid ASC"
        else:
            where_parts.append("archived = 0")
            order_sql = "ORDER BY date ASC, created_at ASC, rowid ASC"

        # Stage 5.2: SQL candidate pre-filtering (never leaks other users' personal tasks)
        if role in ("unit_head", "admin"):
            where_parts.append("(is_personal = 0 OR owner_id = ?)")
            params.append(uid)
        elif role == "dept_head":
            if dept_id is not None:
                where_parts.append(
                    """((is_personal = 1 AND owner_id = ?)
                        OR (is_personal = 0 AND (
                            department_id = ?
                            OR assignee_id = ?
                            OR created_by_id = ?
                            OR id IN (SELECT task_id FROM task_coassignees WHERE user_id = ?)
                            OR (department_id IS NULL AND assignee_id IS NULL AND needs_binding = 0)
                        )))"""
                )
                params.extend([uid, dept_id, uid, uid, uid])
            else:
                where_parts.append(
                    """((is_personal = 1 AND owner_id = ?)
                        OR (is_personal = 0 AND (
                            assignee_id = ?
                            OR created_by_id = ?
                            OR id IN (SELECT task_id FROM task_coassignees WHERE user_id = ?)
                            OR (department_id IS NULL AND assignee_id IS NULL AND needs_binding = 0)
                        )))"""
                )
                params.extend([uid, uid, uid, uid])
        else:
            # employee
            if dept_id is not None:
                where_parts.append(
                    """((is_personal = 1 AND owner_id = ?)
                        OR (is_personal = 0 AND (
                            assignee_id = ?
                            OR (created_by_id = ? AND (assignee_id IS NULL OR assignee_id = ?))
                            OR id IN (SELECT task_id FROM task_coassignees WHERE user_id = ?)
                            OR (assignee_id IS NULL AND needs_binding = 0 AND (department_id IS NULL OR department_id = ?))
                        )))"""
                )
                params.extend([uid, uid, uid, uid, uid, dept_id])
            else:
                where_parts.append(
                    """((is_personal = 1 AND owner_id = ?)
                        OR (is_personal = 0 AND (
                            assignee_id = ?
                            OR (created_by_id = ? AND (assignee_id IS NULL OR assignee_id = ?))
                            OR id IN (SELECT task_id FROM task_coassignees WHERE user_id = ?)
                            OR (assignee_id IS NULL AND needs_binding = 0 AND department_id IS NULL)
                        )))"""
                )
                params.extend([uid, uid, uid, uid, uid])

        where_sql = (" WHERE " + " AND ".join(where_parts) if where_parts else "") + " " + order_sql
        # A full active list goes to every connected user after each change: build each task once.
        share = limit is None and archived_mode == "active"
        cursor = None if share else conn.execute("SELECT * FROM tasks" + where_sql, params)

        def candidates():
            if share:
                yield from self._shared_task_copies(conn, where_sql, params, uid)
                return
            # Never apply offset or limit before the final role and scope checks.
            while True:
                rows = cursor.fetchmany(min(limit, HYDRATE_BATCH_SIZE)) if limit else cursor.fetchall()
                if not rows:
                    return
                yield from self._hydrate_tasks(conn, rows, for_user_id=uid)
                if limit is None:
                    return

        visible: List[Dict[str, Any]] = []
        for t in candidates():
            if not self._can_view(user, t):
                continue
            is_mine = (
                t["assignee_id"] == uid
                or uid in t.get("coassignee_ids", ())
                or (t["is_personal"] and t["owner_id"] == uid)
                or (t["created_by_id"] == uid and t["assignee_id"] in (None, uid))
                or self._is_shared_task(t)
            )
            if only_mine and role == "employee" and not is_mine:
                continue
            if offset:
                offset -= 1
                continue
            t["is_mine"] = is_mine
            visible.append(t)
            if limit is not None and len(visible) >= limit:
                break
        return visible

    def create_task(self, user: Dict[str, Any], body: Dict[str, Any]) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
        """Create a work or personal task. Returns (task, optional_event_info)."""
        title = str(body.get("title") or "").strip()
        if not title:
            raise ValueError("Название задачи пустое")

        is_personal = bool(body.get("is_personal", False))
        date_str = _manual_task_date(body.get("date") or datetime.date.today().isoformat())
        assignee_id_raw = body.get("assignee_id")
        assignee_txt = str(body.get("assignee") or "").strip()

        with self._lock:
            conn = self._connect()
            try:
                assignee_id: Optional[int] = None
                dept_id: Optional[int] = user["department_id"]
                direct_from_unit_head = 0
                reviewer_id: Optional[int] = None
                needs_binding = 0
                notify_event: Optional[Dict[str, Any]] = None

                if is_personal:
                    assignee_id = user["id"]
                    assignee_txt = user["full_name"]
                    dept_id = user["department_id"]
                elif str(body.get("shared_scope") or "").strip():
                    assignee_txt, dept_id = self._resolve_shared_target(
                        conn,
                        user,
                        str(body.get("shared_scope") or ""),
                        body.get("department_id"),
                        assignee_txt,
                    )
                    assignee_id = None
                    needs_binding = 0
                else:
                    target_user: Optional[Dict[str, Any]] = None
                    if assignee_id_raw is not None and str(assignee_id_raw).strip() != "":
                        target_user = self._get_user_locked(conn, int(assignee_id_raw))
                        if not target_user or not target_user["is_active"]:
                            raise ValueError("Указанный исполнитель не найден")
                    elif assignee_txt:
                        matched, ambiguous = self._match_user_by_text(conn, assignee_txt)
                        if matched:
                            target_user = matched
                        elif ambiguous or not self._is_shared_assignee_text(assignee_txt):
                            needs_binding = 1
                    elif user["role"] == "employee":
                        target_user = user

                    if user["role"] == "employee" and target_user is None:
                        raise PermissionError("Сотрудник может создавать задачи только для себя")
                    if target_user is not None:
                        # Enforce department scope for non-top roles
                        if user["role"] == "employee" and target_user["id"] != user["id"]:
                            raise PermissionError("Сотрудник может создавать задачи только для себя")
                        if user["role"] == "dept_head" and target_user["department_id"] != user["department_id"]:
                            raise PermissionError("Начальник отдела может назначать задачи только в своём отделе")
                        assignee_id = target_user["id"]
                        assignee_txt = target_user["full_name"]
                        dept_id = target_user["department_id"]

                        # Direct assignment from unit_head to an employee (bypassing dept_head)
                        if user["role"] == "unit_head" and target_user["role"] == "employee":
                            direct_from_unit_head = 1
                            reviewer_id = user["id"]
                            dept_heads = self._dept_head_ids(conn, dept_id)
                            if dept_heads:
                                notify_event = {
                                    "kind": "direct_assigned",
                                    "title": title,
                                    "author": user["full_name"],
                                    "assignee": assignee_txt,
                                    "notify_user_ids": dept_heads + [assignee_id],
                                }

                tid = str(uuid.uuid4())
                now = _now_iso()
                conn.execute(
                    """INSERT INTO tasks
                       (id, title, date, deadline_raw, assignee, assignee_id, department_id,
                        created_by, created_by_id, owner_id, is_personal, direct_from_unit_head,
                        reviewer_id, review_stage, needs_binding, project, tag, color,
                        start_hour, duration, done, in_progress, review, returned, accepted, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, 0, 0, 0, 0, 0, ?)""",
                    (
                        tid,
                        title,
                        date_str,
                        str(body.get("deadline_raw") or ""),
                        assignee_txt,
                        assignee_id,
                        dept_id,
                        user["full_name"],
                        user["id"],
                        user["id"] if is_personal else None,
                        1 if is_personal else 0,
                        direct_from_unit_head,
                        reviewer_id,
                        needs_binding,
                        str(body.get("project") or ("Личные" if is_personal else "План работы")),
                        str(body.get("tag") or "Без тега"),
                        str(body.get("color") or "#D8F3DC"),
                        body.get("start_hour"),
                        int(body.get("duration") or 1),
                        now,
                    ),
                )
                self._record_history(
                    conn,
                    tid,
                    user,
                    "created",
                    "",
                    "new",
                    "Прямое поручение сверху" if direct_from_unit_head else ("Личная задача" if is_personal else ""),
                )
                raw_co = body.get("coassignee_ids")
                if raw_co and not is_personal:
                    self._set_coassignees_locked(conn, user, tid, raw_co, assignee_id, dept_id)
                conn.commit()
                task = self._get_task_locked(conn, tid)
                assert task is not None
                if not is_personal:
                    exec_ids = self._task_executor_ids(task)
                    if direct_from_unit_head:
                        dept_heads = self._dept_head_ids(conn, dept_id)
                        notify_event = self._build_notify(
                            "direct_assigned",
                            task,
                            user,
                            dept_heads + exec_ids,
                            assignee=assignee_txt,
                            date=date_str,
                        )
                    else:
                        targets: List[Optional[int]] = list(exec_ids)
                        if self._is_shared_task(task):
                            targets.extend(self._active_user_ids(conn, dept_id))
                        notify_event = self._build_notify(
                            "task_assigned",
                            task,
                            user,
                            targets,
                            assignee=assignee_txt,
                            date=date_str,
                        )
                return task, notify_event
            finally:
                conn.close()

    def _set_coassignees_locked(
        self,
        conn: sqlite3.Connection,
        actor: Dict[str, Any],
        task_id: str,
        raw_ids: Any,
        lead_id: Optional[int],
        dept_id: Optional[int],
    ) -> None:
        if not isinstance(raw_ids, list):
            raise ValueError("coassignee_ids должен быть списком ID пользователей")
        clean_ids: List[int] = []
        for item in raw_ids:
            uid = int(item)
            if uid == lead_id or uid in clean_ids:
                continue
            target = self._get_user_locked(conn, uid)
            if not target or not target["is_active"]:
                raise ValueError(f"Соисполнитель id={uid} не найден")
            if actor["role"] == "employee":
                raise PermissionError("Сотрудник не может назначать соисполнителей")
            if actor["role"] == "dept_head" and target["department_id"] != actor["department_id"]:
                raise PermissionError("Начальник отдела может добавлять соисполнителей только из своего отдела")
            clean_ids.append(uid)
        conn.execute("DELETE FROM task_coassignees WHERE task_id = ?", (task_id,))
        for uid in clean_ids:
            conn.execute("INSERT OR IGNORE INTO task_coassignees(task_id, user_id) VALUES (?, ?)", (task_id, uid))

    def _is_executor(self, user: Dict[str, Any], task: Dict[str, Any]) -> bool:
        if task["is_personal"]:
            return task["owner_id"] == user["id"]
        if task["assignee_id"] is None:
            return True
        return user["id"] == task["assignee_id"] or user["id"] in task.get("coassignee_ids", ())

    def _can_approve_reschedule(self, user: Dict[str, Any], task: Dict[str, Any]) -> bool:
        if task["is_personal"]:
            return task["owner_id"] == user["id"]
        if task["direct_from_unit_head"]:
            if task["reviewer_id"] is not None:
                return user["id"] == task["reviewer_id"] or user["role"] == "admin"
            return user["role"] in ("unit_head", "admin")
        if task["assignee_id"] == user["id"] and user["role"] == "dept_head":
            return False
        if user["role"] == "dept_head":
            return task["department_id"] == user["department_id"]
        return user["role"] in ("unit_head", "admin")

    def _can_review_current_stage(self, user: Dict[str, Any], task: Dict[str, Any]) -> bool:
        stage = task["review_stage"] or "dept_head"
        if task["direct_from_unit_head"]:
            # Direct assignment from above: only the top assigner (or unit_head/admin) accepts/returns
            if task["reviewer_id"] is not None:
                return user["id"] == task["reviewer_id"] or user["role"] == "admin"
            return user["role"] in ("unit_head", "admin")
        if stage == "unit_head":
            return user["role"] in ("unit_head", "admin")
        # stage == 'dept_head'
        if user["role"] == "dept_head":
            # A dept_head cannot self-approve their own assigned task
            if task["assignee_id"] == user["id"]:
                return False
            return task["department_id"] == user["department_id"]
        return user["role"] in ("unit_head", "admin")

    def _handle_reschedule_locked(
        self,
        conn: sqlite3.Connection,
        user: Dict[str, Any],
        task: Dict[str, Any],
        action: str,
        reason: str,
        new_date: str,
    ) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
        task_id = task["id"]
        if task["done"]:
            raise ValueError("Нельзя перенести срок завершённой задачи")
        if action == "request_reschedule":
            if not self._is_executor(user, task) and user["role"] == "employee":
                raise PermissionError("Запросить перенос срока может только исполнитель или соисполнитель")
            clean_date = str(new_date or "").strip()
            try:
                dt = datetime.date.fromisoformat(clean_date)
            except ValueError as exc:
                raise ValueError("Укажите корректную новую дату в формате ГГГГ-ММ-ДД") from exc
            clean_reason = str(reason or "").strip()
            if not clean_reason:
                raise ValueError("Укажите причину переноса срока")

            if task["is_personal"] or (user["role"] == "unit_head" and task["assignee_id"] == user["id"]):
                conn.execute(
                    "UPDATE tasks SET date = ?, requested_date = '', requested_date_reason = '', requested_date_by_id = NULL, requested_date_by_name = '' WHERE id = ?",
                    (dt.isoformat(), task_id),
                )
                self._record_history(conn, task_id, user, "reschedule_approved", task["date"], dt.isoformat(), clean_reason)
                updated = self._get_task_locked(conn, task_id)
                assert updated is not None
                return updated, None

            conn.execute(
                """UPDATE tasks
                   SET requested_date = ?, requested_date_reason = ?,
                       requested_date_by_id = ?, requested_date_by_name = ?
                   WHERE id = ?""",
                (dt.isoformat(), clean_reason, user["id"], user["full_name"], task_id),
            )
            conn.execute(
                """INSERT INTO task_messages(id, task_id, author, author_id, is_admin, text, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    str(uuid.uuid4()),
                    task_id,
                    user["full_name"],
                    user["id"],
                    1 if user["role"] in MANAGER_ROLES else 0,
                    f"Запрос переноса срока на {dt.strftime('%d.%m.%Y')}: {clean_reason}",
                    _now_display(),
                ),
            )
            self._record_history(conn, task_id, user, "reschedule_requested", task["date"], dt.isoformat(), clean_reason)
            updated = self._get_task_locked(conn, task_id)
            assert updated is not None
            resched_targets: List[Optional[int]] = []
            if updated["direct_from_unit_head"]:
                if updated.get("reviewer_id"):
                    resched_targets.append(updated["reviewer_id"])
                resched_targets.extend(self._unit_head_ids(conn))
                resched_targets.extend(self._dept_head_ids(conn, updated.get("department_id")))
            else:
                assignee_u = self._get_user_locked(conn, int(updated["assignee_id"])) if updated.get("assignee_id") else None
                if assignee_u and assignee_u["role"] == "dept_head":
                    resched_targets.extend(self._unit_head_ids(conn))
                else:
                    dhs = self._dept_head_ids(conn, updated.get("department_id"))
                    resched_targets.extend(dhs if dhs else self._unit_head_ids(conn))
            ev = self._build_notify(
                "reschedule_requested",
                updated,
                user,
                resched_targets,
                new_date=dt.strftime("%d.%m.%Y"),
                reason=clean_reason,
            )
            return updated, ev

        if action == "approve_reschedule":
            if not task["requested_date"]:
                raise ValueError("Нет активного запроса на перенос срока")
            if not self._can_approve_reschedule(user, task):
                raise PermissionError("Согласовать перенос срока может только уполномоченный руководитель")
            approved_dt = datetime.date.fromisoformat(task["requested_date"])
            old_date = task["date"]
            req_by_id = task.get("requested_date_by_id")
            conn.execute(
                """UPDATE tasks
                   SET date = ?, requested_date = '', requested_date_reason = '',
                       requested_date_by_id = NULL, requested_date_by_name = ''
                   WHERE id = ?""",
                (approved_dt.isoformat(), task_id),
            )
            conn.execute(
                """INSERT INTO task_messages(id, task_id, author, author_id, is_admin, text, created_at)
                   VALUES (?, ?, ?, ?, 1, ?, ?)""",
                (
                    str(uuid.uuid4()),
                    task_id,
                    user["full_name"],
                    user["id"],
                    f"Перенос срока согласован: новая дата {approved_dt.strftime('%d.%m.%Y')}",
                    _now_display(),
                ),
            )
            self._record_history(conn, task_id, user, "reschedule_approved", old_date, approved_dt.isoformat(), "")
            updated = self._get_task_locked(conn, task_id)
            assert updated is not None
            ev = self._build_notify(
                "reschedule_approved",
                updated,
                user,
                self._task_executor_ids(updated) + ([req_by_id] if req_by_id else []),
                new_date=approved_dt.strftime("%d.%m.%Y"),
            )
            return updated, ev

        # reject_reschedule
        if not task["requested_date"]:
            raise ValueError("Нет активного запроса на перенос срока")
        if not self._can_approve_reschedule(user, task):
            raise PermissionError("Отклонить перенос срока может только уполномоченный руководитель")
        rej_reason = str(reason or "").strip()
        req_by_id = task.get("requested_date_by_id")
        msg_txt = "Перенос срока отклонён" + (f": {rej_reason}" if rej_reason else "")
        conn.execute(
            """UPDATE tasks
               SET requested_date = '', requested_date_reason = '',
                   requested_date_by_id = NULL, requested_date_by_name = ''
               WHERE id = ?""",
            (task_id,),
        )
        conn.execute(
            """INSERT INTO task_messages(id, task_id, author, author_id, is_admin, text, created_at)
               VALUES (?, ?, ?, ?, 1, ?, ?)""",
            (
                str(uuid.uuid4()),
                task_id,
                user["full_name"],
                user["id"],
                msg_txt,
                _now_display(),
            ),
        )
        self._record_history(conn, task_id, user, "reschedule_rejected", task["date"], task["date"], rej_reason)
        updated = self._get_task_locked(conn, task_id)
        assert updated is not None
        ev = self._build_notify(
            "reschedule_rejected",
            updated,
            user,
            self._task_executor_ids(updated) + ([req_by_id] if req_by_id else []),
            reason=rej_reason,
        )
        return updated, ev

    def _handle_workflow_locked(
        self,
        conn: sqlite3.Connection,
        user: Dict[str, Any],
        task: Dict[str, Any],
        from_state: str,
        action: str,
        patch: Dict[str, Any],
        reason: str,
    ) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
        task_id = task["id"]
        done = task["done"]
        review = task["review"]
        if done:
            allowed = ("reopen",)
        elif review:
            allowed = ("accept", "return")
        else:
            allowed = ("start", "submit")
        if action not in allowed:
            raise ValueError("Состояние задачи изменилось. Обновите список.")

        new_done = 0
        new_accepted = 0
        new_review = 0
        new_returned = 0
        new_in_progress = 0
        new_stage = ""
        accepted_by_id = None
        note = ""
        notify_event: Optional[Dict[str, Any]] = None

        if action == "start":
            if not self._is_executor(user, task) and user["role"] == "employee":
                raise PermissionError("Взять в работу может только исполнитель или соисполнитель")
            new_in_progress = 1

        elif action == "submit":
            if not self._is_executor(user, task) and user["role"] == "employee":
                raise PermissionError("Сдать задачу может только исполнитель или соисполнитель")
            if task["is_personal"] or (user["role"] == "unit_head" and task["assignee_id"] == user["id"]):
                new_done = 1
                new_accepted = 1
                accepted_by_id = user["id"]
                note = "Завершено самостоятельно"
            elif task["direct_from_unit_head"]:
                new_review = 1
                new_stage = "unit_head"
                note = "Сдано постановщику сверху"
            elif user["role"] == "dept_head" and task["assignee_id"] == user["id"]:
                if self._has_unit_head(conn):
                    new_review = 1
                    new_stage = "unit_head"
                    note = "Сдано руководителю подразделения"
                else:
                    new_done = 1
                    new_accepted = 1
                    accepted_by_id = user["id"]
            else:
                new_review = 1
                new_stage = "dept_head"
                note = "Сдано начальнику отдела"

        elif action == "accept":
            if not self._can_review_current_stage(user, task):
                raise PermissionError("Принять задачу на этом этапе может только уполномоченный руководитель")
            stage = task["review_stage"] or "dept_head"
            if stage == "dept_head" and user["role"] == "dept_head" and self._has_unit_head(conn):
                new_review = 1
                new_stage = "unit_head"
                note = "Принято начальником отдела, передано руководителю подразделения"
            else:
                new_done = 1
                new_accepted = 1
                accepted_by_id = user["id"]
                note = "Принято окончательно"

        elif action == "return":
            if not self._can_review_current_stage(user, task):
                raise PermissionError("Вернуть задачу на этом этапе может только уполномоченный руководитель")
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError("Укажите причину возврата")
            new_returned = 1
            note = reason.strip()
            conn.execute(
                """INSERT INTO task_messages(id, task_id, author, author_id, is_admin, text, created_at)
                   VALUES (?, ?, ?, ?, 1, ?, ?)""",
                (
                    str(uuid.uuid4()),
                    task_id,
                    user["full_name"],
                    user["id"],
                    "На доработку: " + note,
                    _now_display(),
                ),
            )

        elif action == "reopen":
            if not self._can_edit_or_delete(user, task):
                raise PermissionError("Открыть задачу заново может только руководитель или владелец личной задачи")
            note = "Открыто заново"

        conn.execute(
            """UPDATE tasks
               SET done=?, accepted=?, accepted_by_id=?, review=?, review_stage=?, returned=?, in_progress=?
               WHERE id=?""",
            (new_done, new_accepted, accepted_by_id, new_review, new_stage, new_returned, new_in_progress, task_id),
        )
        if (new_done or action == "reopen") and task["requested_date"]:
            # Completion makes an outstanding (not yet approved) postponement moot;
            # reopening legacy completed tasks also discards their stale requests.
            conn.execute("UPDATE tasks SET requested_date = '', requested_date_reason = '', requested_date_by_id = NULL, requested_date_by_name = '' WHERE id = ?", (task_id,))
            note = (note + "; " if note else "") + "Неутверждённый перенос срока закрыт"
        if action == "submit" and isinstance(patch, dict) and patch.get("completion_ref") is not None:
            cref = str(patch["completion_ref"]).strip()[:300]
            conn.execute("UPDATE tasks SET completion_ref = ? WHERE id = ?", (cref, task_id))
        updated = self._get_task_locked(conn, task_id)
        assert updated is not None
        self._record_history(conn, task_id, user, action, from_state, self._state_label(updated), note)
        if not updated["is_personal"]:
            exec_ids = self._task_executor_ids(updated)
            if action == "submit":
                if updated["direct_from_unit_head"]:
                    dept_heads = self._dept_head_ids(conn, updated.get("department_id"))
                    notify_event = self._build_notify(
                        "direct_submitted",
                        updated,
                        user,
                        dept_heads + ([updated["reviewer_id"]] if updated.get("reviewer_id") else []) + self._unit_head_ids(conn),
                    )
                elif new_stage == "unit_head":
                    notify_event = self._build_notify(
                        "task_submitted",
                        updated,
                        user,
                        self._unit_head_ids(conn),
                        stage="unit_head",
                    )
                elif new_stage == "dept_head":
                    dhs = self._dept_head_ids(conn, updated.get("department_id"))
                    notify_event = self._build_notify(
                        "task_submitted",
                        updated,
                        user,
                        dhs if dhs else self._unit_head_ids(conn),
                        stage="dept_head",
                    )
            elif action == "accept":
                if new_stage == "unit_head":
                    notify_event = self._build_notify(
                        "task_stage1_approved",
                        updated,
                        user,
                        self._unit_head_ids(conn) + exec_ids,
                        stage="unit_head",
                    )
                elif new_done:
                    notify_event = self._build_notify(
                        "task_approved",
                        updated,
                        user,
                        exec_ids + ([updated["created_by_id"]] if updated.get("created_by_id") else []),
                    )
            elif action == "return":
                notify_event = self._build_notify("task_returned", updated, user, exec_ids, reason=note)
            elif action == "reopen":
                notify_event = self._build_notify("task_reopened", updated, user, exec_ids)
        return updated, notify_event

    def _handle_patch_locked(
        self,
        conn: sqlite3.Connection,
        user: Dict[str, Any],
        task: Dict[str, Any],
        from_state: str,
        patch: Dict[str, Any],
    ) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], bool]:
        task_id = task["id"]
        if "done" in patch or "in_progress" in patch:
            raise ValueError("Для изменения статуса используйте клиент 6.4+")
        only_completion_ref = set(patch.keys()) == {"completion_ref"}
        if only_completion_ref:
            if not (self._can_edit_or_delete(user, task) or self._is_executor(user, task)):
                raise PermissionError("Вносить реквизит выполнения может только исполнитель, соисполнитель или руководитель")
        elif not self._can_edit_or_delete(user, task):
            raise PermissionError("Нет прав на изменение этой задачи")

        fields: List[str] = []
        params: List[Any] = []
        for col in ("title", "date", "tag", "color", "project"):
            if col in patch and patch[col] is not None:
                value = str(patch[col]).strip()
                if col == "title" and not value:
                    raise ValueError("Название задачи пустое")
                if col == "date":
                    value = _manual_task_date(value)
                fields.append(f"{col} = ?")
                params.append(value)
        if "completion_ref" in patch and patch["completion_ref"] is not None:
            fields.append("completion_ref = ?")
            params.append(str(patch["completion_ref"]).strip()[:300])
        new_assignee_id = task["assignee_id"]
        new_shared_dept_id = task["department_id"]
        assigned_role = ""
        shared_scope_raw = str(patch.get("shared_scope") or "").strip().lower()
        if shared_scope_raw and not task["is_personal"]:
            shared_label, shared_dept_id = self._resolve_shared_target(
                conn,
                user,
                shared_scope_raw,
                patch.get("department_id"),
                str(patch.get("assignee") or ""),
            )
            fields.extend(["assignee_id = NULL", "assignee = ?", "department_id = ?", "needs_binding = 0"])
            params.extend([shared_label, shared_dept_id])
            new_assignee_id, new_shared_dept_id = None, shared_dept_id
        elif "assignee_id" in patch and not task["is_personal"]:
            aid = patch["assignee_id"]
            if user["role"] == "employee":
                if aid not in (None, "") and int(aid) != user["id"]:
                    raise PermissionError("Сотрудник может назначать задачи только себе")
                aid = user["id"]  # UI's default assignee means self for employees.
            if aid is None:
                # The old name stays as text, so the task needs a new executor. A task without an
                # executor keeps its "needs binding" mark: the edit form always sent null for it.
                if task["assignee_id"] is not None:
                    fields.extend(["assignee_id = NULL", "needs_binding = 1"])
                    new_assignee_id = None
            else:
                target = self._get_user_locked(conn, int(aid))
                if not target or not target["is_active"]:
                    raise ValueError("Исполнитель не найден")
                if user["role"] == "dept_head" and target["department_id"] != user["department_id"]:
                    raise PermissionError("Начальник отдела может переназначать задачи только сотрудникам своего отдела")
                fields.extend(["assignee_id = ?", "assignee = ?", "department_id = ?", "needs_binding = 0"])
                params.extend([target["id"], target["full_name"], target["department_id"]])
                new_assignee_id, assigned_role = target["id"], target["role"]
        elif "assignee" in patch and patch["assignee"] is not None and not task["is_personal"]:
            label = str(patch["assignee"]).strip()
            if user["role"] == "employee":
                if label and normalize_text(label) != normalize_text(user["full_name"]):
                    raise PermissionError("Сотрудник может назначать задачи только себе")
                fields.extend(["assignee_id = ?", "assignee = ?", "department_id = ?", "needs_binding = 0"])
                params.extend([user["id"], user["full_name"], user["department_id"]])
            else:
                fields.append("assignee = ?")
                params.append(label)

        # Binding an unrecognized name to a user is not a hand-over: imported progress stays.
        unbound = task["needs_binding"] and task["assignee_id"] is None
        handed_over = new_assignee_id != task["assignee_id"] or new_shared_dept_id != task["department_id"]
        if handed_over and not unbound:
            if task["done"]:
                raise ValueError("Задача уже выполнена. Чтобы сменить исполнителя, сначала верните её в работу.")
            # The new executor starts afresh, under the same review rules as a new task (see create_task).
            direct = user["role"] == "unit_head" and assigned_role == "employee"
            fields.extend([
                "in_progress = 0", "review = 0", "review_stage = ''", "returned = 0", "accepted = 0", "accepted_by_id = NULL",
                "requested_date = ''", "requested_date_reason = ''", "requested_date_by_id = NULL", "requested_date_by_name = ''",
                "direct_from_unit_head = ?", "reviewer_id = ?",
            ])
            params.extend([int(direct), user["id"] if direct else None])

        old_assignee_id = task.get("assignee_id")
        old_co_ids = set(task.get("coassignee_ids") or ())
        if fields:
            params.append(task_id)
            conn.execute(f"UPDATE tasks SET {', '.join(fields)} WHERE id = ?", params)
        if shared_scope_raw and not task["is_personal"] and "coassignee_ids" not in patch:
            conn.execute("DELETE FROM task_coassignees WHERE task_id = ?", (task_id,))
        elif "assignee_id" in patch and not task["is_personal"] and "coassignee_ids" not in patch:
            new_aid = int(patch["assignee_id"]) if patch["assignee_id"] is not None else None
            for rm_uid in (new_aid, old_assignee_id):
                if rm_uid is not None:
                    conn.execute(
                        "DELETE FROM task_coassignees WHERE task_id = ? AND user_id = ?",
                        (task_id, rm_uid),
                    )
        if "coassignee_ids" in patch and not task["is_personal"]:
            lead_id = int(patch["assignee_id"]) if patch.get("assignee_id") is not None else task["assignee_id"]
            self._set_coassignees_locked(conn, user, task_id, patch["coassignee_ids"], lead_id, task["department_id"])
        mutated = bool(fields or "coassignee_ids" in patch)
        if mutated:
            to_state = self._state_label(self._get_task_locked(conn, task_id) or task)
            self._record_history(conn, task_id, user, "edited", from_state, to_state, ", ".join(patch.keys()))
        updated = self._get_task_locked(conn, task_id)
        assert updated is not None
        edit_notify: Optional[Dict[str, Any]] = None
        if not updated["is_personal"]:
            new_targets: List[Optional[int]] = []
            if updated.get("assignee_id") is not None and updated.get("assignee_id") != old_assignee_id:
                new_targets.append(updated["assignee_id"])
            for cid in updated.get("coassignee_ids") or ():
                if cid not in old_co_ids:
                    new_targets.append(cid)
            if new_targets:
                edit_notify = self._build_notify(
                    "task_assigned",
                    updated,
                    user,
                    new_targets,
                    assignee=updated["assignee"],
                    date=updated["date"],
                )
        return updated, edit_notify, mutated

    @staticmethod
    def _check_expected(task: Dict[str, Any], expected: Dict[str, Any]) -> None:
        labels = {
            "title": "название", "date": "срок", "project": "проект", "tag": "тег",
            "assignee_id": "исполнитель", "department_id": "отдел", "coassignee_ids": "соисполнители",
        }
        changed = []
        for key, label in labels.items():
            if key not in expected:
                continue
            seen, current = expected[key], task[key]
            if key == "coassignee_ids":
                same = isinstance(seen, list) and set(seen) == set(current)
            else:
                same = (seen if seen is not None else "") == (current if current is not None else "")
            if not same:
                changed.append(label)
        if changed:
            raise ConflictError(
                "Поручение уже изменил другой пользователь (%s). Закройте форму, откройте поручение снова и повторите правку."
                % ", ".join(changed)
            )

    def update_task(
        self,
        user: Dict[str, Any],
        task_id: str,
        patch: Dict[str, Any],
        action: Optional[str] = None,
        reason: str = "",
        new_date: str = "",
        expected: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        """expected: values the client saw when it opened the form; a mismatch means somebody saved first."""
        with self._lock:
            conn = self._connect()
            try:
                task = self._get_task_locked(conn, task_id)
                if task is None:
                    return None, None
                if not self._can_view(user, task):
                    raise PermissionError("Поручение недоступно")

                from_state = self._state_label(task)
                if task["archived"] and action != "restore":
                    raise ValueError("Задача находится в архиве. Сначала восстановите её.")

                if action is not None:
                    if action == "restore":
                        if not task["archived"]:
                            raise ValueError("Задача не находится в архиве")
                        if not self._can_edit_or_delete(user, task):
                            raise PermissionError("Восстановить задачу из архива может только руководитель или администратор")
                        conn.execute("UPDATE tasks SET archived = 0, archived_at = '' WHERE id = ?", (task_id,))
                        updated = self._get_task_locked(conn, task_id)
                        assert updated is not None
                        self._record_history(conn, task_id, user, "restored", "archived", self._state_label(updated), "Восстановлено из архива")
                        conn.commit()
                        return updated, None

                    if action in ("request_reschedule", "approve_reschedule", "reject_reschedule"):
                        updated, notify_ev = self._handle_reschedule_locked(conn, user, task, action, reason, new_date)
                    else:
                        updated, notify_ev = self._handle_workflow_locked(conn, user, task, from_state, action, patch, reason)
                    conn.commit()
                    return updated, notify_ev

                if expected:
                    self._check_expected(task, expected)
                updated, edit_notify, mutated = self._handle_patch_locked(conn, user, task, from_state, patch)
                if mutated:
                    conn.commit()
                return updated, edit_notify
            finally:
                conn.close()

    def add_question(self, user: Dict[str, Any], task_id: str, text: str) -> Optional[Dict[str, Any]]:
        clean = text.strip()
        if not clean:
            raise ValueError("Текст вопроса пустой")
        with self._lock:
            conn = self._connect()
            try:
                task = self._get_task_locked(conn, task_id)
                if task is None:
                    return None
                if not self._can_view(user, task):
                    raise PermissionError("Поручение недоступно")
                if task["archived"]:
                    raise PermissionError("Задача находится в архиве. Сначала восстановите её.")
                if self.message_cooldown_sec > 0:
                    key = (int(user["id"]), task_id)
                    now_mono = time.monotonic()
                    if len(self._last_msg_ts) > 2000:
                        self._last_msg_ts = {
                            k: v for k, v in self._last_msg_ts.items() if (now_mono - v) < 60.0
                        }
                    last_ts = self._last_msg_ts.get(key)
                    if last_ts is not None and (now_mono - last_ts) < self.message_cooldown_sec:
                        wait_s = max(1, int(self.message_cooldown_sec - (now_mono - last_ts) + 0.999))
                        raise RateLimitError(f"Слишком частая отправка сообщений. Подождите {wait_s} сек.")
                    self._last_msg_ts[key] = now_mono
                mid = str(uuid.uuid4())
                now_disp = _now_display()
                is_adm = 1 if user["role"] in MANAGER_ROLES else 0
                cur = conn.execute(
                    """INSERT INTO task_messages(id, task_id, author, author_id, is_admin, text, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (mid, task_id, user["full_name"], user["id"], is_adm, clean, now_disp),
                )
                new_seq = int(cur.lastrowid or 0)
                conn.execute(
                    "INSERT OR IGNORE INTO task_message_reads(user_id, task_id, last_read_seq) VALUES (?, ?, ?)",
                    (user["id"], task_id, new_seq),
                )
                conn.execute(
                    "UPDATE task_message_reads SET last_read_seq = MAX(last_read_seq, ?) WHERE user_id = ? AND task_id = ?",
                    (new_seq, user["id"], task_id),
                )
                conn.commit()
                return {
                    "id": mid,
                    "author": user["full_name"],
                    "author_id": user["id"],
                    "text": clean,
                    "created_at": now_disp,
                    "is_admin": bool(is_adm),
                }
            finally:
                conn.close()

    def mark_task_read(self, user: Dict[str, Any], task_id: str) -> Optional[int]:
        """Mark all current messages in task_id as read for user. Returns last_read_seq or None if missing."""
        with self._lock:
            conn = self._connect()
            try:
                task = self._get_task_locked(conn, task_id)
                if task is None:
                    return None
                if not self._can_view(user, task):
                    raise PermissionError("Поручение недоступно")
                max_seq = int(
                    conn.execute(
                        "SELECT COALESCE(MAX(seq), 0) FROM task_messages WHERE task_id = ?",
                        (task_id,),
                    ).fetchone()[0]
                )
                conn.execute(
                    "INSERT OR IGNORE INTO task_message_reads(user_id, task_id, last_read_seq) VALUES (?, ?, ?)",
                    (user["id"], task_id, max_seq),
                )
                conn.execute(
                    "UPDATE task_message_reads SET last_read_seq = MAX(last_read_seq, ?) WHERE user_id = ? AND task_id = ?",
                    (max_seq, user["id"], task_id),
                )
                conn.commit()
                return max_seq
            finally:
                conn.close()

    def get_history(self, user: Dict[str, Any], task_id: str) -> Optional[List[Dict[str, Any]]]:
        with self._lock:
            conn = self._connect()
            try:
                task = self._get_task_locked(conn, task_id)
                if task is None:
                    return None
                if not self._can_view(user, task):
                    raise PermissionError("Поручение недоступно")
                rows = conn.execute(
                    """SELECT id, actor_id, actor_name, action, from_state, to_state, note, created_at
                       FROM task_history WHERE task_id = ? ORDER BY id ASC""",
                    (task_id,),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def _archive_task_locked(
        self,
        conn: sqlite3.Connection,
        actor: Dict[str, Any],
        task: Dict[str, Any],
        now_iso: str,
        note: str = "Перемещено в архив",
    ) -> None:
        """Soft-archive a single task inside an open transaction without committing or touching attachments."""
        conn.execute("UPDATE tasks SET archived = 1, archived_at = ? WHERE id = ?", (now_iso, task["id"]))
        self._record_history(conn, task["id"], actor, "archived", self._state_label(task), "archived", note)

    def delete_task(self, user: Dict[str, Any], task_id: str, permanent: bool = False) -> Optional[str]:
        """Archive work tasks by default; permanently delete personal tasks or archived tasks (admin/unit_head).

        Returns 'archived', 'deleted', or None if not found.
        """
        stored_files: List[str] = []
        with self._lock:
            conn = self._connect()
            try:
                task = self._get_task_locked(conn, task_id)
                if task is None:
                    return None
                if not self._can_view(user, task) or not self._can_edit_or_delete(user, task):
                    raise PermissionError("Нет прав на удаление или архивирование этой задачи")

                # Personal tasks or explicit permanent delete by admin/unit_head remove files & DB row
                if task["is_personal"] or permanent:
                    if not task["is_personal"] and user["role"] not in ("admin", "unit_head"):
                        raise PermissionError("Окончательное удаление задачи доступно только администратору или руководителю подразделения")
                    stored_files = [
                        r["stored_name"]
                        for r in conn.execute("SELECT stored_name FROM task_attachments WHERE task_id = ?", (task_id,)).fetchall()
                    ]
                    conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
                    conn.commit()
                else:
                    if task["archived"]:
                        return "archived"
                    self._archive_task_locked(conn, user, task, _now_iso(), "Перемещено в архив")
                    conn.commit()
                    return "archived"
            finally:
                conn.close()
        if stored_files:
            self._cleanup_unreferenced_uploads_after_commit(stored_files)
        return "deleted"

    @staticmethod
    def _file_sha256_and_size(path: str) -> Tuple[str, int]:
        h = hashlib.sha256()
        total = 0
        with open(path, "rb") as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                h.update(chunk)
                total += len(chunk)
        return h.hexdigest(), total

    def _audit_attachments_locked(self, conn: sqlite3.Connection) -> Dict[str, Any]:
        rows = conn.execute(
            """SELECT id, task_id, original_name, stored_name, size_bytes, sha256, created_at
               FROM task_attachments ORDER BY created_at ASC, id ASC"""
        ).fetchall()
        registered_names: set = set()
        registered_ok: List[Dict[str, Any]] = []
        missing_on_disk: List[Dict[str, Any]] = []
        hash_mismatch: List[Dict[str, Any]] = []

        for r in rows:
            sname = os.path.basename(str(r["stored_name"] or ""))
            registered_names.add(sname)
            full_path = os.path.join(self.uploads_dir, sname)
            if not sname or not os.path.isfile(full_path):
                missing_on_disk.append(
                    {
                        "id": r["id"],
                        "task_id": r["task_id"],
                        "original_name": r["original_name"],
                        "stored_name": r["stored_name"],
                        "expected_size": int(r["size_bytes"]),
                        "expected_sha256": r["sha256"],
                    }
                )
                continue
            actual_sha, actual_size = self._file_sha256_and_size(full_path)
            if actual_size != int(r["size_bytes"]) or actual_sha.lower() != str(r["sha256"]).lower():
                hash_mismatch.append(
                    {
                        "id": r["id"],
                        "task_id": r["task_id"],
                        "original_name": r["original_name"],
                        "stored_name": r["stored_name"],
                        "expected_size": int(r["size_bytes"]),
                        "actual_size": actual_size,
                        "expected_sha256": r["sha256"],
                        "actual_sha256": actual_sha,
                    }
                )
            else:
                registered_ok.append(
                    {
                        "id": r["id"],
                        "task_id": r["task_id"],
                        "original_name": r["original_name"],
                        "stored_name": sname,
                        "size_bytes": actual_size,
                        "sha256": actual_sha,
                    }
                )

        orphan_on_disk: List[Dict[str, Any]] = []
        if os.path.isdir(self.uploads_dir):
            for entry in sorted(os.listdir(self.uploads_dir)):
                full_path = os.path.join(self.uploads_dir, entry)
                if os.path.isfile(full_path) and entry not in registered_names:
                    sha, sz = self._file_sha256_and_size(full_path)
                    orphan_on_disk.append({"stored_name": entry, "size_bytes": sz, "sha256": sha})

        pending_row = conn.execute("SELECT value FROM meta WHERE key = 'pending_upload_cleanup'").fetchone()
        pending_cleanup: List[str] = []
        if pending_row:
            try:
                parsed = json.loads(pending_row["value"])
                if isinstance(parsed, list):
                    pending_cleanup = [str(x) for x in parsed if x]
            except json.JSONDecodeError:
                pass

        return {
            "ok": not missing_on_disk and not hash_mismatch,
            "registered_ok": registered_ok,
            "missing_on_disk": missing_on_disk,
            "hash_mismatch": hash_mismatch,
            "orphan_on_disk": orphan_on_disk,
            "pending_cleanup": pending_cleanup,
        }

    def audit_attachments(self, user: Dict[str, Any]) -> Dict[str, Any]:
        """Stage 4.1: Compare task_attachments against server_uploads without deleting any files."""
        if user["role"] not in ("admin", "unit_head"):
            raise PermissionError("Сверка вложений доступна только администратору или руководителю подразделения")
        with self._lock:
            conn = self._connect()
            try:
                return self._audit_attachments_locked(conn)
            finally:
                conn.close()

    def create_backup_zip_file(self, user: Dict[str, Any]) -> Tuple[str, str, int]:
        """Stage 4.3-4.4: Create a verified consistent backup ZIP on disk, compressing outside self._lock.

        Returns (download_filename, temp_zip_path, size_bytes). Caller is responsible for deleting temp_zip_path.
        """
        if user["role"] not in ("admin", "unit_head"):
            raise PermissionError("Резервное копирование доступно только администратору или руководителю подразделения")

        stage_dir = tempfile.mkdtemp(prefix="tw_bkp_stage_")
        try:
            stage_db = os.path.join(stage_dir, "server_tasks.db")
            stage_uploads = os.path.join(stage_dir, "server_uploads")
            stage_orphans = os.path.join(stage_dir, "unreferenced_uploads")
            os.makedirs(stage_uploads, exist_ok=True)

            with self._lock:
                src_conn = self._connect()
                try:
                    dst_conn = sqlite3.connect(stage_db)
                    try:
                        src_conn.backup(dst_conn)
                        dst_conn.execute("DELETE FROM sessions")
                        dst_conn.commit()
                        dst_conn.row_factory = sqlite3.Row
                        att_rows = dst_conn.execute(
                            """SELECT id, task_id, original_name, stored_name, size_bytes, sha256
                               FROM task_attachments ORDER BY created_at ASC, id ASC"""
                        ).fetchall()
                        counts = {
                            "users": dst_conn.execute("SELECT COUNT(*) FROM users").fetchone()[0],
                            "departments": dst_conn.execute("SELECT COUNT(*) FROM departments").fetchone()[0],
                            "tasks_active": dst_conn.execute("SELECT COUNT(*) FROM tasks WHERE archived = 0").fetchone()[0],
                            "tasks_archived": dst_conn.execute("SELECT COUNT(*) FROM tasks WHERE archived = 1").fetchone()[0],
                            "attachments": len(att_rows),
                        }
                    finally:
                        dst_conn.close()
                finally:
                    src_conn.close()

                referenced_names: set = set()
                manifest_attachments: List[Dict[str, Any]] = []
                for r in att_rows:
                    sname = os.path.basename(str(r["stored_name"] or ""))
                    referenced_names.add(sname)
                    src_file = os.path.join(self.uploads_dir, sname)
                    if not sname or not os.path.isfile(src_file):
                        raise FileNotFoundError(
                            f"Резервное копирование остановлено: отсутствует файл вложения '{r['original_name']}' ({sname})"
                        )
                    dst_file = os.path.join(stage_uploads, sname)
                    shutil.copy2(src_file, dst_file)
                    actual_sha, actual_size = self._file_sha256_and_size(dst_file)
                    if actual_size != int(r["size_bytes"]) or actual_sha.lower() != str(r["sha256"]).lower():
                        raise ValueError(
                            f"Резервное копирование остановлено: повреждён файл вложения '{r['original_name']}' ({sname})"
                        )
                    manifest_attachments.append(
                        {
                            "id": r["id"],
                            "task_id": r["task_id"],
                            "original_name": r["original_name"],
                            "stored_name": sname,
                            "size_bytes": actual_size,
                            "sha256": actual_sha,
                        }
                    )

                unreferenced_list: List[Dict[str, Any]] = []
                if os.path.isdir(self.uploads_dir):
                    for entry in sorted(os.listdir(self.uploads_dir)):
                        src_extra = os.path.join(self.uploads_dir, entry)
                        if os.path.isfile(src_extra) and entry not in referenced_names:
                            os.makedirs(stage_orphans, exist_ok=True)
                            dst_extra = os.path.join(stage_orphans, entry)
                            shutil.copy2(src_extra, dst_extra)
                            sha_e, sz_e = self._file_sha256_and_size(dst_extra)
                            unreferenced_list.append({"stored_name": entry, "size_bytes": sz_e, "sha256": sha_e})

                manifest = {
                    "version": "7.2.0",
                    "created_at": _now_iso(),
                    "created_by": user["full_name"],
                    "counts": counts,
                    "attachments": manifest_attachments,
                    "unreferenced_uploads": unreferenced_list,
                }
                with open(os.path.join(stage_dir, "backup_manifest.json"), "w", encoding="utf-8") as mf:
                    json.dump(manifest, mf, ensure_ascii=False, indent=2)

            # Compress outside self._lock so live client traffic is never blocked by DEFLATE
            fd, tmp_zip = tempfile.mkstemp(prefix="tw_backup_", suffix=".zip")
            os.close(fd)
            try:
                with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                    zf.write(os.path.join(stage_dir, "backup_manifest.json"), arcname="backup_manifest.json")
                    zf.write(stage_db, arcname="server_tasks.db")
                    for entry in sorted(os.listdir(stage_uploads)):
                        zf.write(os.path.join(stage_uploads, entry), arcname=f"server_uploads/{entry}")
                    if os.path.isdir(stage_orphans):
                        for entry in sorted(os.listdir(stage_orphans)):
                            zf.write(os.path.join(stage_orphans, entry), arcname=f"unreferenced_uploads/{entry}")
                ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                return f"taskwidget_backup_{ts}.zip", tmp_zip, os.path.getsize(tmp_zip)
            except Exception:
                if os.path.exists(tmp_zip):
                    try:
                        os.remove(tmp_zip)
                    except OSError:
                        pass
                raise
        finally:
            shutil.rmtree(stage_dir, ignore_errors=True)

    def create_backup_zip(self, user: Dict[str, Any]) -> Tuple[str, bytes]:
        """Compatibility wrapper returning (filename, zip_bytes) using verified create_backup_zip_file."""
        fname, tmp_zip, _sz = self.create_backup_zip_file(user)
        try:
            with open(tmp_zip, "rb") as f:
                return fname, f.read()
        finally:
            if os.path.exists(tmp_zip):
                try:
                    os.remove(tmp_zip)
                except OSError:
                    pass

    # ------------------------------------------------------------------
    # Reports & Export (CSV for Excel + Word .docx, pure stdlib)
    # ------------------------------------------------------------------
    @staticmethod
    def _human_state(task: Dict[str, Any]) -> str:
        if task.get("done"):
            return "Принято" if task.get("accepted") else "Выполнено"
        if task.get("review"):
            return "На проверке (рук.)" if task.get("review_stage") == "unit_head" else "На проверке"
        if task.get("returned"):
            return "На доработке"
        if task.get("in_progress"):
            return "В работе"
        return "Новое"

    @staticmethod
    def _csv_safe(val: Any) -> str:
        s = str(val if val is not None else "")
        if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
            return "'" + s
        return s

    @staticmethod
    def _month_label(ym: str) -> str:
        months = (
            "", "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
            "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
        )
        parts = ym.split("-")
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            m = int(parts[1])
            if 1 <= m <= 12:
                return f"{months[m]} {parts[0]}"
        return ym or "Без даты"

    @staticmethod
    def _fmt_ru_date(iso: str) -> str:
        s = str(iso or "")[:10]
        parts = s.split("-")
        if len(parts) == 3 and all(p.isdigit() for p in parts):
            return f"{parts[2]}.{parts[1]}.{parts[0]}"
        return s

    def export_report(
        self,
        user: Dict[str, Any],
        fmt: str = "docx",
        date_from: str = "",
        date_to: str = "",
        include_archived: bool = False,
        month: str = "",
    ) -> Tuple[str, str, bytes]:
        """Export department/unit work tasks summary grouped by month as .docx or Excel-friendly .csv.

        Personal tasks are strictly excluded from organizational reports.
        """
        if user["role"] not in MANAGER_ROLES:
            raise PermissionError("Формирование отчётов доступно только руководителю или администратору")
        fmt_clean = fmt.strip().lower()
        if fmt_clean not in ("docx", "csv"):
            raise ValueError("Поддерживаются только форматы 'docx' и 'csv'")

        month_clean = str(month or "").strip()
        if month_clean:
            m_match = re.fullmatch(r"(\d{4})-(\d{2})", month_clean)
            if not m_match:
                raise ValueError("Месяц должен быть в формате ГГГГ-ММ (например 2026-12)")
            yy, mm = int(m_match.group(1)), int(m_match.group(2))
            if not (1 <= mm <= 12):
                raise ValueError("Некорректный номер месяца")
            last_day = calendar.monthrange(yy, mm)[1]
            date_from = f"{yy:04d}-{mm:02d}-01"
            date_to = f"{yy:04d}-{mm:02d}-{last_day:02d}"

        if date_from:
            datetime.date.fromisoformat(date_from)
        if date_to:
            datetime.date.fromisoformat(date_to)

        mode = "all" if include_archived else "active"
        tasks = [t for t in self.list_tasks_for_user(user, only_mine=False, archived_mode=mode) if not t["is_personal"]]
        if date_from:
            tasks = [t for t in tasks if t["date"] >= date_from]
        if date_to:
            tasks = [t for t in tasks if t["date"] <= date_to]
        tasks.sort(key=lambda t: (t.get("date") or "", t.get("created_at") or ""))

        today_iso = datetime.date.today().isoformat()
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M")
        file_tag = month_clean if month_clean else ts
        scope_name = user.get("department_name") or "Подразделение"
        if user["role"] in ("unit_head", "admin"):
            scope_name = "Подразделение"

        def format_executors(t: Dict[str, Any]) -> str:
            co = t.get("coassignees") or []
            base = t["assignee"] or "Не назначен"
            return f"{base}, {', '.join(co)}" if co else base

        if fmt_clean == "csv":
            sio = io.StringIO()
            writer = csv.writer(sio, delimiter=";", lineterminator="\r\n")
            writer.writerow([
                "Месяц", "Дата", "Поручение", "Исполнитель", "Реквизит выполнения", "Состояние", "Группа",
            ])
            for t in tasks:
                ym = str(t.get("date") or "")[:7]
                writer.writerow([
                    self._month_label(ym),
                    self._fmt_ru_date(t["date"]),
                    self._csv_safe(t["title"]),
                    self._csv_safe(format_executors(t)),
                    self._csv_safe(t.get("completion_ref") or ""),
                    self._human_state(t),
                    self._csv_safe(t["project"]),
                ])
            csv_bytes = ("\ufeff" + sio.getvalue()).encode("utf-8")
            return f"otchet_poryadok_{file_tag}.csv", "text/csv; charset=utf-8", csv_bytes

        # Build valid OOXML Word .docx using stdlib zipfile + XML (grouped by month)
        total = len(tasks)
        done_cnt = sum(1 for t in tasks if t["done"])
        review_cnt = sum(1 for t in tasks if not t["done"] and t["review"])
        prog_cnt = sum(1 for t in tasks if not t["done"] and not t["review"] and t["in_progress"])
        over_cnt = sum(1 for t in tasks if not t["done"] and bool(t["date"]) and t["date"] < today_iso)
        if month_clean:
            period = f"Месяц: {self._month_label(month_clean)}"
        elif date_from or date_to:
            period = f"Период: {self._fmt_ru_date(date_from) or '...'} — {self._fmt_ru_date(date_to) or '...'}"
        else:
            period = "Период: все месяцы"

        def p_xml(text: str, bold: bool = False, size: int = 22) -> str:
            rpr = f"<w:rPr><w:sz w:val=\"{size}\"/>" + ("<w:b/>" if bold else "") + "</w:rPr>"
            return f"<w:p><w:r>{rpr}<w:t xml:space=\"preserve\">{xml_escape(text)}</w:t></w:r></w:p>"

        def cell_xml(text: str, bold: bool = False, shading: str = "") -> str:
            tcpr = f"<w:tcPr><w:shd w:val=\"clear\" w:color=\"auto\" w:fill=\"{shading}\"/></w:tcPr>" if shading else ""
            return f"<w:tc>{tcpr}{p_xml(text, bold=bold, size=20)}</w:tc>"

        tbl_borders = (
            "<w:tblPr><w:tblW w:w=\"5000\" w:type=\"pct\"/><w:tblBorders>"
            "<w:top w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"CBD5E1\"/>"
            "<w:left w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"CBD5E1\"/>"
            "<w:bottom w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"CBD5E1\"/>"
            "<w:right w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"CBD5E1\"/>"
            "<w:insideH w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"CBD5E1\"/>"
            "<w:insideV w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"CBD5E1\"/>"
            "</w:tblBorders></w:tblPr>"
        )

        # Group tasks by YYYY-MM preserving chronological order
        by_month: List[Tuple[str, List[Dict[str, Any]]]] = []
        month_idx: Dict[str, int] = {}
        for t in tasks:
            ym = str(t.get("date") or "")[:7]
            if ym not in month_idx:
                month_idx[ym] = len(by_month)
                by_month.append((ym, []))
            by_month[month_idx[ym]][1].append(t)

        body_parts: List[str] = [
            p_xml(f"Отчёт по поручениям — {scope_name}", bold=True, size=30),
            p_xml(f"Сформирован: {_now_display()} • Автор: {user['full_name']} • {period}", size=20),
            p_xml(
                f"Сводка: Всего {total} | В работе {prog_cnt} | На проверке {review_cnt} | "
                f"Просрочено {over_cnt} | Выполнено {done_cnt}",
                bold=True,
                size=22,
            ),
        ]

        if not by_month:
            body_parts.append(p_xml("За выбранный период поручений нет.", size=22))
        else:
            for ym, m_tasks in by_month:
                body_parts.append(p_xml(f"{self._month_label(ym)} ({len(m_tasks)})", bold=True, size=24))
                rows_xml = [
                    "<w:tr>"
                    + cell_xml("Дата", True, "E7EFF9")
                    + cell_xml("Поручение", True, "E7EFF9")
                    + cell_xml("Исполнитель", True, "E7EFF9")
                    + cell_xml("Реквизит выполнения", True, "E7EFF9")
                    + "</w:tr>"
                ]
                for t in m_tasks:
                    cref = str(t.get("completion_ref") or "").strip()
                    rows_xml.append(
                        "<w:tr>"
                        + cell_xml(self._fmt_ru_date(t["date"]))
                        + cell_xml(t["title"])
                        + cell_xml(format_executors(t))
                        + cell_xml(cref if cref else "—")
                        + "</w:tr>"
                    )
                body_parts.append(f"<w:tbl>{tbl_borders}{''.join(rows_xml)}</w:tbl>")

        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
            + "".join(body_parts)
            + "<w:sectPr/></w:body></w:document>"
        )
        content_types = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>"
        )
        rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            "</Relationships>"
        )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types.encode("utf-8"))
            zf.writestr("_rels/.rels", rels_xml.encode("utf-8"))
            zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
        return (
            f"otchet_poryadok_{file_tag}.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            buf.getvalue(),
        )

    # ------------------------------------------------------------------
    # Attachments & Task ZIP Archive
    # ------------------------------------------------------------------
    def _remove_upload_file(self, stored_name: str) -> bool:
        safe = os.path.basename(stored_name)
        if not safe:
            return True
        full_path = os.path.join(self.uploads_dir, safe)
        try:
            if os.path.exists(full_path):
                os.remove(full_path)
            return True
        except OSError:
            return not os.path.exists(full_path)

    def _cleanup_unreferenced_uploads_after_commit(self, stored_names: List[str]) -> None:
        """Stage 4.2: Remove physical files ONLY after DB commit and ONLY if zero task_attachments reference them."""
        candidates = [os.path.basename(s) for s in stored_names if s and os.path.basename(s)]
        with self._lock:
            conn = self._connect()
            try:
                pending_row = conn.execute("SELECT value FROM meta WHERE key = 'pending_upload_cleanup'").fetchone()
                pending: List[str] = []
                if pending_row:
                    try:
                        parsed = json.loads(pending_row["value"])
                        if isinstance(parsed, list):
                            pending = [os.path.basename(str(x)) for x in parsed if x]
                    except json.JSONDecodeError:
                        pass
                for c in candidates:
                    if c not in pending:
                        pending.append(c)

                still_pending: List[str] = []
                for sname in pending:
                    ref_cnt = conn.execute(
                        "SELECT COUNT(*) FROM task_attachments WHERE stored_name = ?",
                        (sname,),
                    ).fetchone()[0]
                    if ref_cnt > 0:
                        continue
                    if not self._remove_upload_file(sname):
                        still_pending.append(sname)

                if still_pending:
                    val = json.dumps(still_pending, ensure_ascii=False)
                    conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('pending_upload_cleanup', ?)", (val,))
                    conn.execute("UPDATE meta SET value = ? WHERE key = 'pending_upload_cleanup'", (val,))
                elif pending_row:
                    conn.execute("DELETE FROM meta WHERE key = 'pending_upload_cleanup'")
                conn.commit()
            finally:
                conn.close()

    def _get_visible_attachment_locked(
        self,
        conn: sqlite3.Connection,
        user: Dict[str, Any],
        att_id: str,
    ) -> Optional[Tuple[sqlite3.Row, Dict[str, Any]]]:
        """Stage 7.3: Shared attachment metadata lookup + task visibility check."""
        row = conn.execute("SELECT * FROM task_attachments WHERE id = ?", (att_id,)).fetchone()
        if not row:
            return None
        task = self._get_task_locked(conn, row["task_id"])
        if task is None:
            return None
        if not self._can_view(user, task):
            raise PermissionError("Нет доступа к этому вложению")
        return row, task

    def list_attachments(self, user: Dict[str, Any], task_id: str) -> Optional[List[Dict[str, Any]]]:
        with self._lock:
            conn = self._connect()
            try:
                task = self._get_task_locked(conn, task_id)
                if task is None:
                    return None
                if not self._can_view(user, task):
                    raise PermissionError("Поручение недоступно")
                return list(task["attachments"])
            finally:
                conn.close()

    def add_attachment(self, user: Dict[str, Any], task_id: str, filename: str, payload: bytes) -> Optional[Dict[str, Any]]:
        safe_name, ext, mime_type = validate_attachment(filename, payload)
        with self._lock:
            conn = self._connect()
            try:
                task = self._get_task_locked(conn, task_id)
                if task is None:
                    return None
                if not self._can_view(user, task):
                    raise PermissionError("Поручение недоступно")
                if task["archived"]:
                    raise PermissionError("Задача находится в архиве. Сначала восстановите её.")
                current_cnt = conn.execute(
                    "SELECT COUNT(*) FROM task_attachments WHERE task_id = ?", (task_id,)
                ).fetchone()[0]
                if current_cnt >= MAX_ATTACHMENTS_PER_TASK:
                    raise ValueError(f"Максимум {MAX_ATTACHMENTS_PER_TASK} файлов на одну задачу")

                att_id = str(uuid.uuid4())
                stem = os.path.splitext(safe_name)[0]
                clean_stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", stem).strip(" ._")
                clean_stem = re.sub(r"\s+", " ", clean_stem)[:70].strip(" ._") or "file"
                stored_name = f"{clean_stem}_{att_id}{ext}"
                full_path = os.path.join(self.uploads_dir, stored_name)
                os.makedirs(self.uploads_dir, exist_ok=True)
                with open(full_path, "wb") as f:
                    f.write(payload)

                digest = hashlib.sha256(payload).hexdigest()
                now = _now_display()
                try:
                    conn.execute(
                        """INSERT INTO task_attachments
                           (id, task_id, original_name, stored_name, mime_type, size_bytes, sha256,
                            uploaded_by_id, uploaded_by_name, created_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            att_id,
                            task_id,
                            safe_name,
                            stored_name,
                            mime_type,
                            len(payload),
                            digest,
                            user["id"],
                            user["full_name"],
                            now,
                        ),
                    )
                    self._record_history(conn, task_id, user, "attachment_added", "", "", safe_name)
                    conn.commit()
                except Exception:
                    self._remove_upload_file(stored_name)
                    raise
                return {
                    "id": att_id,
                    "task_id": task_id,
                    "original_name": safe_name,
                    "mime_type": mime_type,
                    "size_bytes": len(payload),
                    "sha256": digest,
                    "uploaded_by_id": user["id"],
                    "uploaded_by_name": user["full_name"],
                    "created_at": now,
                }
            finally:
                conn.close()

    def get_attachment_content(self, user: Dict[str, Any], att_id: str) -> Optional[Tuple[Dict[str, Any], bytes]]:
        with self._lock:
            conn = self._connect()
            try:
                found = self._get_visible_attachment_locked(conn, user, att_id)
                if found is None:
                    return None
                row, _task = found
                full_path = os.path.join(self.uploads_dir, os.path.basename(row["stored_name"]))
                if not os.path.exists(full_path):
                    raise FileNotFoundError("Файл вложения отсутствует на сервере")
                with open(full_path, "rb") as f:
                    data = f.read()
                return dict(row), data
            finally:
                conn.close()

    def get_attachment_file_info(self, user: Dict[str, Any], att_id: str) -> Optional[Tuple[Dict[str, Any], str, int]]:
        """Return (attachment_meta, full_path, size_bytes) for streaming downloads without loading whole file into RAM."""
        with self._lock:
            conn = self._connect()
            try:
                found = self._get_visible_attachment_locked(conn, user, att_id)
                if found is None:
                    return None
                row, _task = found
                full_path = os.path.join(self.uploads_dir, os.path.basename(row["stored_name"]))
                if not os.path.isfile(full_path):
                    raise FileNotFoundError("Файл вложения отсутствует на сервере")
                return dict(row), full_path, os.path.getsize(full_path)
            finally:
                conn.close()

    def delete_attachment(self, user: Dict[str, Any], att_id: str) -> Optional[str]:
        """Delete attachment if uploader or authorized manager. Returns task_id or None."""
        stored_name = ""
        task_id = ""
        with self._lock:
            conn = self._connect()
            try:
                found = self._get_visible_attachment_locked(conn, user, att_id)
                if found is None:
                    return None
                row, task = found
                if task["archived"]:
                    raise PermissionError("Задача находится в архиве. Сначала восстановите её.")
                if row["uploaded_by_id"] != user["id"] and not self._can_edit_or_delete(user, task):
                    raise PermissionError("Удалить вложение может только его автор или руководитель")
                stored_name = str(row["stored_name"])
                task_id = str(task["id"])
                conn.execute("DELETE FROM task_attachments WHERE id = ?", (att_id,))
                self._record_history(conn, task_id, user, "attachment_deleted", "", "", row["original_name"])
                conn.commit()
            finally:
                conn.close()
        if stored_name:
            self._cleanup_unreferenced_uploads_after_commit([stored_name])
        return task_id

    def build_task_archive_file(self, user: Dict[str, Any], task_id: str) -> Optional[Tuple[str, str, int]]:
        """Create a consistent task snapshot, compress to disk outside the store lock.

        Return (filename, temp_zip_path, size_bytes); the caller removes temp_zip_path.
        """
        with tempfile.TemporaryDirectory(prefix="tw_task_stage_") as stage:
            with self._lock:
                conn = self._connect()
                try:
                    task = self._get_task_locked(conn, task_id)
                    if task is None:
                        return None
                    if not self._can_view(user, task):
                        raise PermissionError("Поручение недоступно")
                    att_rows = conn.execute(
                        "SELECT * FROM task_attachments WHERE task_id = ? ORDER BY created_at ASC", (task_id,),
                    ).fetchall()

                    archive_base = sanitize_filename(task["title"]) or f"task_{task_id[:8]}"
                    archive_name = f"{archive_base[:80]}.zip"

                    info_lines = [
                        f"Задача: {task['title']}",
                        f"ID: {task['id']}",
                        f"Срок: {task['date']}",
                        f"Исполнитель: {task['assignee'] or 'не указан'}",
                        f"Реквизит выполнения: {task.get('completion_ref') or 'не указан'}",
                        f"Группа: {task['project']}",
                        f"Состояние: {self._state_label(task)}",
                        f"Личная: {'да' if task['is_personal'] else 'нет'}",
                        "",
                        "=== Вложения ===",
                    ]
                    if att_rows:
                        for a in att_rows:
                            info_lines.append(f"- {a['original_name']} ({a['size_bytes']} байт, {a['uploaded_by_name']}, {a['created_at']})")
                    else:
                        info_lines.append("(вложений нет)")

                    info_lines.extend(["", "=== Обсуждение ==="])
                    if task["questions"]:
                        for q in task["questions"]:
                            info_lines.append(f"[{q['created_at']}] {q['author']}: {q['text']}")
                    else:
                        info_lines.append("(сообщений нет)")

                    staged = []
                    used_names = set()
                    for i, a in enumerate(att_rows):
                        full_path = os.path.join(self.uploads_dir, os.path.basename(a["stored_name"]))
                        if not os.path.isfile(full_path):
                            raise FileNotFoundError(f"Файл вложения отсутствует: {a['original_name']}")
                        orig = sanitize_filename(a["original_name"]) or a["stored_name"]
                        arc_name = orig
                        idx = 2
                        while arc_name.lower() in used_names:
                            stem, ext = os.path.splitext(orig)
                            arc_name = f"{stem}_{idx}{ext}"
                            idx += 1
                        used_names.add(arc_name.lower())
                        snapshot = os.path.join(stage, str(i))
                        # Copy in bounded chunks (shutil) under the lock, so concurrent deletion
                        # or replacement cannot change the compressed snapshot.
                        shutil.copy2(full_path, snapshot)
                        staged.append((snapshot, arc_name))
                finally:
                    conn.close()

            fd, tmp_zip = tempfile.mkstemp(prefix="tw_task_", suffix=".zip")
            os.close(fd)
            try:
                with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr("описание_задачи.txt", ("\n".join(info_lines) + "\n").encode("utf-8"))
                    for snapshot, arc_name in staged:
                        zf.write(snapshot, arcname=f"файлы/{arc_name}")
                return archive_name, tmp_zip, os.path.getsize(tmp_zip)
            except BaseException:
                try:
                    os.remove(tmp_zip)
                except OSError:
                    pass
                raise

    def build_task_archive(self, user: Dict[str, Any], task_id: str) -> Optional[Tuple[str, bytes]]:
        """Compatibility wrapper; the HTTP handler streams build_task_archive_file directly."""
        arc = self.build_task_archive_file(user, task_id)
        if arc is None:
            return None
        name, path, _size = arc
        try:
            with open(path, "rb") as f:
                return name, f.read()
        finally:
            os.remove(path)

    def _resolve_imported_item_locked(
        self,
        conn: sqlite3.Connection,
        user: Dict[str, Any],
        item: Dict[str, Any],
        active_users: List[Dict[str, Any]],
        default_dept_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        raw_assignee = str(item.get("assignee") or "").strip()
        is_shared = self._is_shared_assignee_text(raw_assignee)
        matched, ambiguous = (None, False) if is_shared else self._match_user_by_text(conn, raw_assignee, users_cache=active_users)
        own_dept_only = user["role"] == "dept_head"
        foreign_lead = bool(matched and own_dept_only and matched["department_id"] != user["department_id"])
        if foreign_lead:
            matched = None
        assignee_id = int(matched["id"]) if matched else None
        if own_dept_only:
            if item.get("department_id") not in (None, user["department_id"]):
                raise PermissionError("Начальник отдела может импортировать поручения только своего отдела")
            dept_id = user["department_id"]
        elif item.get("department_id") is not None:
            dept_id = int(item["department_id"])
        elif matched and matched.get("department_id") is not None:
            dept_id = int(matched["department_id"])
        elif default_dept_id is not None:
            dept_id = default_dept_id
        else:
            dept_id = user.get("department_id")

        unrecognized: List[Dict[str, Any]] = []
        needs_binding = 0
        if raw_assignee and not is_shared and (ambiguous or matched is None):
            needs_binding = 1
            unrecognized.append(
                {
                    "source_row": item.get("source_row"),
                    "role": "lead",
                    "raw": raw_assignee,
                    "reason": (
                        "Однофамильцы (требуется ручной выбор)" if ambiguous
                        else "Сотрудник другого отдела" if foreign_lead
                        else "Сотрудник не найден"
                    ),
                }
            )

        co_ids: List[int] = []
        for co_name in item.get("coassignee_names") or []:
            co_clean = str(co_name or "").strip()
            if not co_clean:
                continue
            co_match, co_amb = self._match_user_by_text(conn, co_clean, users_cache=active_users)
            foreign_co = bool(co_match and own_dept_only and co_match["department_id"] != user["department_id"])
            if co_match and not foreign_co:
                cid = int(co_match["id"])
                if cid != assignee_id and cid not in co_ids:
                    co_ids.append(cid)
            else:
                needs_binding = 1
                unrecognized.append(
                    {
                        "source_row": item.get("source_row"),
                        "role": "coassignee",
                        "raw": co_clean,
                        "reason": (
                            "Однофамильцы среди соисполнителей" if co_amb
                            else "Соисполнитель из другого отдела" if foreign_co
                            else "Соисполнитель не найден"
                        ),
                    }
                )

        project = str(item.get("project") or "План работы").strip() or "План работы"
        exec_key = f"uid:{assignee_id}" if assignee_id is not None else f"txt:{normalize_text(raw_assignee)}"
        return {
            "item": item,
            "title": str(item["title"]).strip(),
            "title_norm": normalize_text(item["title"]),
            "date": str(item["date"]).strip(),
            "deadline_raw": str(item.get("deadline_raw") or ""),
            "assignee": matched["full_name"] if matched else raw_assignee,
            "raw_assignee": raw_assignee,
            "assignee_id": assignee_id,
            "department_id": dept_id,
            "project": project,
            "project_norm": normalize_text(project),
            "tag": str(item.get("tag") or "Без тега"),
            "color": str(item.get("color") or "#D8F3DC"),
            "start_hour": item.get("start_hour"),
            "duration": int(item.get("duration") or 1),
            "done": 1 if item.get("done") else 0,
            "review": 1 if (item.get("review") and not item.get("done")) else 0,
            "in_progress": 1 if (item.get("in_progress") and not item.get("done") and not item.get("review")) else 0,
            "returned": 1 if (item.get("returned") and not item.get("done") and not item.get("review")) else 0,
            "completion_ref": str(item.get("completion_ref") or "").strip()[:300],
            "co_ids": co_ids,
            "needs_binding": needs_binding,
            "unrecognized": unrecognized,
            "exec_key": exec_key,
        }

    def _insert_imported_task_locked(
        self,
        conn: sqlite3.Connection,
        user: Dict[str, Any],
        resolved: Dict[str, Any],
        plan_id: Optional[int],
        now_iso: str,
    ) -> str:
        item = resolved["item"]
        tid = str(item.get("id") or uuid.uuid4())
        done = resolved["done"]
        review = resolved["review"]
        conn.execute(
            """INSERT INTO tasks
               (id, title, date, deadline_raw, assignee, assignee_id, department_id,
                created_by, created_by_id, owner_id, is_personal, direct_from_unit_head,
                reviewer_id, review_stage, needs_binding, project, tag, color,
                start_hour, duration, done, in_progress, review, returned, accepted,
                completion_ref, plan_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, 0, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)""",
            (
                tid,
                resolved["title"],
                resolved["date"],
                resolved["deadline_raw"],
                resolved["raw_assignee"] if resolved["needs_binding"] else resolved["assignee"],
                resolved["assignee_id"],
                resolved["department_id"],
                user["full_name"],
                user["id"],
                "dept_head" if review else "",
                resolved["needs_binding"],
                resolved["project"],
                resolved["tag"],
                resolved["color"],
                resolved["start_hour"],
                resolved["duration"],
                done,
                resolved["in_progress"],
                review,
                resolved["returned"],
                resolved["completion_ref"],
                plan_id,
                now_iso,
            ),
        )
        for cid in resolved["co_ids"]:
            conn.execute(
                "INSERT OR IGNORE INTO task_coassignees(task_id, user_id) VALUES (?, ?)",
                (tid, cid),
            )
        note_parts = ["Импорт Word"]
        if resolved["needs_binding"]:
            unrec_txt = ", ".join(u["raw"] for u in resolved["unrecognized"])
            note_parts.append(f"Требует привязки ФИО ({unrec_txt})" if unrec_txt else "Требует привязки ФИО")
        self._record_history(
            conn,
            tid,
            user,
            "imported",
            "",
            "done" if done else ("review:dept_head" if review else ("in_progress" if resolved["in_progress"] else "new")),
            "; ".join(note_parts),
        )
        return tid

    def merge_imported(
        self,
        user: Dict[str, Any],
        imported: List[Dict[str, Any]],
        replace: bool = False,
        plan_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        if user["role"] not in MANAGER_ROLES:
            raise PermissionError("Импорт Word доступен только руководителю или администратору")
        # Stage 1.3: Explicitly block destructive replace=True BEFORE opening DB or starting a transaction
        if replace:
            raise ConflictError(
                "Полная замена плана через старый режим (replace=true) отключена для защиты данных. "
                "Используйте безопасный предпросмотр обновления плана (/api/import-docx/preview)."
            )

        with self._lock:
            conn = self._connect()
            try:
                active_users = [
                    dict(r) for r in conn.execute("SELECT * FROM users WHERE is_active = 1").fetchall()
                ]
                if plan_id is not None:
                    plan_row = conn.execute("SELECT department_id FROM plans WHERE id = ?", (int(plan_id),)).fetchone()
                    if not plan_row:
                        raise ValueError("Указанный план не найден")
                    if user["role"] == "dept_head" and plan_row["department_id"] != user["department_id"]:
                        raise PermissionError("Начальник отдела может пополнять только план своего отдела")
                    existing_rows = conn.execute(
                        """SELECT id, title, date, assignee, assignee_id, department_id, project, completion_ref
                           FROM tasks WHERE is_personal = 0 AND archived = 0 AND plan_id = ?""",
                        (int(plan_id),),
                    ).fetchall()
                else:
                    existing_rows = conn.execute(
                        """SELECT id, title, date, assignee, assignee_id, department_id, project, completion_ref
                           FROM tasks WHERE is_personal = 0 AND archived = 0"""
                    ).fetchall()

                existing_by_key: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
                for r in existing_rows:
                    ekey = f"uid:{r['assignee_id']}" if r["assignee_id"] is not None else f"txt:{normalize_text(r['assignee'])}"
                    k = (
                        r["department_id"],
                        normalize_text(r["project"] or "План работы"),
                        normalize_text(r["title"]),
                        r["date"],
                        ekey,
                    )
                    existing_by_key[k] = {
                        "id": r["id"],
                        "completion_ref": str(r["completion_ref"] or "").strip(),
                    }

                added = 0
                needs_binding_cnt = 0
                skipped_duplicates = 0
                conflicts: List[Dict[str, Any]] = []
                unrecognized_assignees: List[Dict[str, Any]] = []
                now_iso = _now_iso()

                for item in imported:
                    resolved = self._resolve_imported_item_locked(conn, user, item, active_users)
                    key = (
                        resolved["department_id"],
                        resolved["project_norm"],
                        resolved["title_norm"],
                        resolved["date"],
                        resolved["exec_key"],
                    )
                    prev = existing_by_key.get(key)
                    if prev is not None:
                        prev_cref = prev["completion_ref"]
                        new_cref = resolved["completion_ref"]
                        if (prev_cref or new_cref) and prev_cref != new_cref:
                            conflicts.append(
                                {
                                    "source_row": item.get("source_row"),
                                    "existing_task_id": prev["id"],
                                    "title": resolved["title"],
                                    "date": resolved["date"],
                                    "assignee": resolved["raw_assignee"] or resolved["assignee"],
                                    "existing_completion_ref": prev_cref,
                                    "incoming_completion_ref": new_cref,
                                    "reason": "Совпадают поручение, срок и исполнитель, но различаются реквизиты выполнения",
                                }
                            )
                        else:
                            skipped_duplicates += 1
                        continue

                    if resolved["needs_binding"]:
                        needs_binding_cnt += 1
                    unrecognized_assignees.extend(resolved["unrecognized"])
                    tid = self._insert_imported_task_locked(conn, user, resolved, plan_id, now_iso)
                    existing_by_key[key] = {"id": tid, "completion_ref": resolved["completion_ref"]}
                    added += 1

                total = conn.execute("SELECT COUNT(*) FROM tasks WHERE is_personal = 0").fetchone()[0]
                conn.commit()
                return {
                    "added": added,
                    "total": total,
                    "needs_binding": needs_binding_cnt,
                    "skipped_duplicates": skipped_duplicates,
                    "conflicts": conflicts,
                    "unrecognized_assignees": unrecognized_assignees,
                }
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # Stage 3: Scoped Safe Plan Replacement (Preview -> Confirm -> Single Transaction)
    # ------------------------------------------------------------------
    def _find_plan_locked(
        self,
        conn: sqlite3.Connection,
        name: str,
        period: str,
        department_id: Optional[int],
    ) -> Optional[Dict[str, Any]]:
        if department_id is None:
            row = conn.execute(
                "SELECT * FROM plans WHERE name = ? AND period = ? AND department_id IS NULL ORDER BY id ASC LIMIT 1",
                (name, period),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM plans WHERE name = ? AND period = ? AND department_id = ? ORDER BY id ASC LIMIT 1",
                (name, period, int(department_id)),
            ).fetchone()
        return dict(row) if row else None

    def _get_or_create_plan_locked(
        self,
        conn: sqlite3.Connection,
        name: str,
        period: str,
        department_id: Optional[int],
    ) -> Dict[str, Any]:
        found = self._find_plan_locked(conn, name, period, department_id)
        if found:
            return found
        now = _now_iso()
        cur = conn.execute(
            "INSERT INTO plans(name, period, department_id, created_at) VALUES (?, ?, ?, ?)",
            (name, period, department_id, now),
        )
        return {
            "id": int(cur.lastrowid),
            "name": name,
            "period": period,
            "department_id": department_id,
            "created_at": now,
        }

    def list_plans(self, user: Dict[str, Any]) -> Dict[str, Any]:
        if user["role"] not in MANAGER_ROLES:
            raise PermissionError("Просмотр планов доступен только руководителю или администратору")
        with self._lock:
            conn = self._connect()
            try:
                if user["role"] in ("unit_head", "admin"):
                    rows = conn.execute(
                        """SELECT p.*, COALESCE(d.name, '') AS department_name,
                                  (SELECT COUNT(*) FROM tasks t WHERE t.plan_id = p.id AND t.is_personal = 0 AND t.archived = 0) AS active_count,
                                  (SELECT COUNT(*) FROM tasks t WHERE t.plan_id = p.id AND t.is_personal = 0 AND t.archived = 1) AS archived_count
                           FROM plans p
                           LEFT JOIN departments d ON d.id = p.department_id
                           ORDER BY p.period DESC, p.id DESC"""
                    ).fetchall()
                    unbound_cnt = conn.execute(
                        "SELECT COUNT(*) FROM tasks WHERE plan_id IS NULL AND is_personal = 0 AND archived = 0"
                    ).fetchone()[0]
                else:
                    rows = conn.execute(
                        """SELECT p.*, COALESCE(d.name, '') AS department_name,
                                  (SELECT COUNT(*) FROM tasks t WHERE t.plan_id = p.id AND t.is_personal = 0 AND t.archived = 0) AS active_count,
                                  (SELECT COUNT(*) FROM tasks t WHERE t.plan_id = p.id AND t.is_personal = 0 AND t.archived = 1) AS archived_count
                           FROM plans p
                           LEFT JOIN departments d ON d.id = p.department_id
                           WHERE p.department_id = ?
                           ORDER BY p.period DESC, p.id DESC""",
                        (user["department_id"],),
                    ).fetchall()
                    unbound_cnt = conn.execute(
                        "SELECT COUNT(*) FROM tasks WHERE plan_id IS NULL AND is_personal = 0 AND archived = 0 AND department_id = ?",
                        (user["department_id"],),
                    ).fetchone()[0]
                return {"plans": [dict(r) for r in rows], "unbound_tasks_count": int(unbound_cnt)}
            finally:
                conn.close()

    def bind_legacy_tasks_to_plan(
        self,
        user: Dict[str, Any],
        task_ids: List[str],
        plan_id: Optional[int] = None,
        plan_name: str = "",
        period: str = "",
        department_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Stage 3.1/3.2: Explicit confirmed binding of legacy unbound work tasks (plan_id IS NULL) to a plan."""
        if user["role"] not in MANAGER_ROLES:
            raise PermissionError("Привязка задач к плану доступна только руководителю или администратору")
        if not isinstance(task_ids, list) or not task_ids:
            raise ValueError("Укажите список ID задач для привязки к плану")
        with self._lock:
            conn = self._connect()
            try:
                if plan_id is not None:
                    prow = conn.execute("SELECT * FROM plans WHERE id = ?", (int(plan_id),)).fetchone()
                    if not prow:
                        raise ValueError("Указанный план не найден")
                    plan = dict(prow)
                else:
                    clean_name = str(plan_name or "").strip()
                    clean_period = str(period or "").strip()
                    if not clean_name or not re.fullmatch(r"\d{4}-\d{2}", clean_period):
                        raise ValueError("Укажите название плана и период в формате ГГГГ-ММ")
                    eff_dept = user["department_id"] if user["role"] == "dept_head" else department_id
                    plan = self._get_or_create_plan_locked(conn, clean_name, clean_period, eff_dept)

                if user["role"] == "dept_head" and plan.get("department_id") != user["department_id"]:
                    raise PermissionError("Начальник отдела может привязывать задачи только к плану своего отдела")

                bound_ids: List[str] = []
                for raw_tid in task_ids:
                    tid = str(raw_tid or "").strip()
                    if not tid:
                        continue
                    task = self._get_task_locked(conn, tid)
                    if not task or task["is_personal"] or task["archived"] or task.get("plan_id") is not None:
                        continue
                    if user["role"] == "dept_head" and task.get("department_id") != user["department_id"]:
                        raise PermissionError("Начальник отдела не может привязывать задачи чужого отдела")
                    conn.execute("UPDATE tasks SET plan_id = ? WHERE id = ?", (plan["id"], tid))
                    self._record_history(
                        conn,
                        tid,
                        user,
                        "plan_bound",
                        self._state_label(task),
                        self._state_label(task),
                        f"Привязано к плану «{plan['name']}» ({plan['period']})",
                    )
                    bound_ids.append(tid)
                conn.commit()
                return {"plan": plan, "bound_count": len(bound_ids), "bound_ids": bound_ids}
            finally:
                conn.close()

    @staticmethod
    def _is_protected_from_plan_replace(task: Dict[str, Any]) -> bool:
        return bool(
            task.get("done")
            or task.get("accepted")
            or task.get("review")
            or str(task.get("requested_date") or "").strip()
        )

    def _compute_plan_snapshot_locked(
        self,
        conn: sqlite3.Connection,
        plan_id: Optional[int],
        plan_name: str,
        period: str,
        department_id: Optional[int],
    ) -> Tuple[str, List[Dict[str, Any]]]:
        if plan_id is None:
            found = self._find_plan_locked(conn, plan_name, period, department_id)
            if found:
                plan_id = int(found["id"])
        if plan_id is None:
            digest = hashlib.sha256(f"empty:{plan_name}:{period}:{department_id}".encode("utf-8")).hexdigest()
            return digest, []
        rows = conn.execute(
            "SELECT * FROM tasks WHERE plan_id = ? AND is_personal = 0 AND archived = 0 ORDER BY id ASC",
            (int(plan_id),),
        ).fetchall()
        tasks = self._hydrate_tasks(conn, rows)
        snap_items = []
        for t in tasks:
            snap_items.append(
                {
                    "id": t["id"],
                    "title": t["title"],
                    "date": t["date"],
                    "assignee": t["assignee"],
                    "assignee_id": t["assignee_id"],
                    "department_id": t["department_id"],
                    "project": t["project"],
                    "done": t["done"],
                    "in_progress": t["in_progress"],
                    "review": t["review"],
                    "returned": t["returned"],
                    "accepted": t["accepted"],
                    "requested_date": t["requested_date"],
                    "completion_ref": t["completion_ref"],
                    "coassignee_ids": t["coassignee_ids"],
                    "msg_ids": [q["id"] for q in t["questions"]],
                    "att_ids": [a["id"] for a in t["attachments"]],
                }
            )
        raw = json.dumps(snap_items, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return hashlib.sha256(raw).hexdigest(), tasks

    def preview_plan_replacement(
        self,
        user: Dict[str, Any],
        imported: List[Dict[str, Any]],
        file_sha256: str,
        plan_name: str,
        period: str,
        department_id: Optional[int] = None,
        warnings: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Stage 3.3-3.4: Build read-only comparison for scoped plan replacement without modifying tasks."""
        if user["role"] not in MANAGER_ROLES:
            raise PermissionError("Обновление плана доступно только руководителю или администратору")
        if not imported:
            raise ValueError("Документ не содержит поручений. Замена на пустой документ запрещена.")
        clean_name = str(plan_name or "").strip() or "План работы"
        clean_period = str(period or "").strip()
        if not re.fullmatch(r"\d{4}-\d{2}", clean_period):
            raise ValueError("Укажите период плана в формате ГГГГ-ММ перед предпросмотром")

        if user["role"] == "dept_head":
            if department_id not in (None, "") and int(department_id) != user["department_id"]:
                raise PermissionError("Начальник отдела может обновлять только план своего отдела")
            eff_dept_id: Optional[int] = user["department_id"]
        else:
            eff_dept_id = int(department_id) if department_id not in (None, "") else None

        with self._lock:
            conn = self._connect()
            try:
                dept_name = "Всё подразделение"
                if eff_dept_id is not None:
                    drow = conn.execute("SELECT name FROM departments WHERE id = ?", (eff_dept_id,)).fetchone()
                    if not drow:
                        raise ValueError("Указанный отдел не найден")
                    dept_name = str(drow["name"])

                existing_plan = self._find_plan_locked(conn, clean_name, clean_period, eff_dept_id)
                existing_plan_id = int(existing_plan["id"]) if existing_plan else None
                snapshot_hash, plan_tasks = self._compute_plan_snapshot_locked(
                    conn, existing_plan_id, clean_name, clean_period, eff_dept_id
                )
                active_users = [
                    dict(r) for r in conn.execute("SELECT * FROM users WHERE is_active = 1").fetchall()
                ]

                resolved_items: List[Dict[str, Any]] = []
                seen_in_doc: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
                conflicts: List[Dict[str, Any]] = []
                unrecognized_assignees: List[Dict[str, Any]] = []

                for item in imported:
                    res = self._resolve_imported_item_locked(conn, user, item, active_users, default_dept_id=eff_dept_id)
                    doc_key = (res["department_id"], res["project_norm"], res["title_norm"], res["date"], res["exec_key"])
                    prev_doc = seen_in_doc.get(doc_key)
                    if prev_doc is not None:
                        if (prev_doc["completion_ref"] or res["completion_ref"]) and prev_doc["completion_ref"] != res["completion_ref"]:
                            conflicts.append(
                                {
                                    "source_row": item.get("source_row"),
                                    "existing_task_id": None,
                                    "title": res["title"],
                                    "date": res["date"],
                                    "assignee": res["raw_assignee"] or res["assignee"],
                                    "reason": "Внутри документа дублируется поручение с разными реквизитами выполнения",
                                }
                            )
                        continue
                    seen_in_doc[doc_key] = res
                    unrecognized_assignees.extend(res["unrecognized"])
                    resolved_items.append(res)

                # Index existing tasks of THIS plan only
                def task_exec_key(t: Dict[str, Any]) -> str:
                    return f"uid:{t['assignee_id']}" if t.get("assignee_id") is not None else f"txt:{normalize_text(t.get('assignee') or '')}"

                unmatched_existing: Dict[str, Dict[str, Any]] = {t["id"]: t for t in plan_tasks}
                unmatched_incoming_idx: List[int] = list(range(len(resolved_items)))

                unchanged_ids: List[str] = []
                protected_items: List[Dict[str, Any]] = []
                to_update: List[Dict[str, Any]] = []
                to_add_serialized: List[Dict[str, Any]] = []

                # Pass 1: exact (title_norm, exec_key, date) match
                exact_lookup: Dict[Tuple[str, str, str], List[Dict[str, Any]]] = {}
                for t in plan_tasks:
                    ek = (normalize_text(t["title"]), task_exec_key(t), t["date"])
                    exact_lookup.setdefault(ek, []).append(t)

                still_unmatched_inc: List[int] = []
                for idx in unmatched_incoming_idx:
                    res = resolved_items[idx]
                    ek = (res["title_norm"], res["exec_key"], res["date"])
                    cands = [t for t in exact_lookup.get(ek, ()) if t["id"] in unmatched_existing]
                    if len(cands) == 1:
                        t = cands[0]
                        del unmatched_existing[t["id"]]
                        old_cref = str(t.get("completion_ref") or "").strip()
                        new_cref = res["completion_ref"]
                        cref_changed = bool(new_cref and new_cref != old_cref)
                        if self._is_protected_from_plan_replace(t):
                            if cref_changed and old_cref:
                                conflicts.append(
                                    {
                                        "source_row": res["item"].get("source_row"),
                                        "existing_task_id": t["id"],
                                        "title": t["title"],
                                        "date": t["date"],
                                        "assignee": t["assignee"],
                                        "reason": "Защищённая задача (выполнена/на проверке/запрос переноса) имеет отличающийся реквизит выполнения",
                                    }
                                )
                            protected_items.append(
                                {"id": t["id"], "title": t["title"], "date": t["date"], "assignee": t["assignee"], "state": self._state_label(t)}
                            )
                        elif cref_changed and (t["questions"] or t["attachments"]) and old_cref:
                            conflicts.append(
                                {
                                    "source_row": res["item"].get("source_row"),
                                    "existing_task_id": t["id"],
                                    "title": t["title"],
                                    "date": t["date"],
                                    "assignee": t["assignee"],
                                    "reason": "Задача с перепиской/вложениями имеет конфликтующий реквизит выполнения",
                                }
                            )
                        elif cref_changed:
                            to_update.append(
                                {
                                    "task_id": t["id"],
                                    "title": t["title"],
                                    "old_date": t["date"],
                                    "new_date": res["date"],
                                    "deadline_raw": res["deadline_raw"],
                                    "old_completion_ref": old_cref,
                                    "new_completion_ref": new_cref,
                                    "project": res["project"],
                                }
                            )
                        else:
                            unchanged_ids.append(t["id"])
                    elif len(cands) > 1:
                        conflicts.append(
                            {
                                "source_row": res["item"].get("source_row"),
                                "existing_task_id": cands[0]["id"],
                                "title": res["title"],
                                "date": res["date"],
                                "assignee": res["raw_assignee"] or res["assignee"],
                                "reason": "Найдено несколько одинаковых поручений в плане — требуется ручная сверка",
                            }
                        )
                    else:
                        still_unmatched_inc.append(idx)

                # Pass 2: match by (title_norm, exec_key) when deadline changed (Stage 3.3)
                inc_by_te: Dict[Tuple[str, str], List[int]] = {}
                for idx in still_unmatched_inc:
                    res = resolved_items[idx]
                    inc_by_te.setdefault((res["title_norm"], res["exec_key"]), []).append(idx)

                ex_by_te: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
                for t in unmatched_existing.values():
                    ex_by_te.setdefault((normalize_text(t["title"]), task_exec_key(t)), []).append(t)

                for te_key, inc_indices in inc_by_te.items():
                    ex_cands = ex_by_te.get(te_key, [])
                    if not ex_cands:
                        for idx in inc_indices:
                            to_add_serialized.append(resolved_items[idx]["item"])
                        continue
                    if len(inc_indices) > 1 or len(ex_cands) > 1:
                        for idx in inc_indices:
                            r_amb = resolved_items[idx]
                            conflicts.append(
                                {
                                    "source_row": r_amb["item"].get("source_row"),
                                    "existing_task_id": ex_cands[0]["id"],
                                    "title": r_amb["title"],
                                    "date": r_amb["date"],
                                    "assignee": r_amb["raw_assignee"] or r_amb["assignee"],
                                    "reason": "Неоднозначное сопоставление при изменении срока (несколько поручений с одним названием)",
                                }
                            )
                        for t_amb in ex_cands:
                            unmatched_existing.pop(t_amb["id"], None)
                        continue

                    # Unique 1-to-1 deadline change candidate
                    res = resolved_items[inc_indices[0]]
                    t = ex_cands[0]
                    del unmatched_existing[t["id"]]
                    if self._is_protected_from_plan_replace(t):
                        conflicts.append(
                            {
                                "source_row": res["item"].get("source_row"),
                                "existing_task_id": t["id"],
                                "title": t["title"],
                                "date": res["date"],
                                "assignee": t["assignee"],
                                "reason": f"В документе изменён срок ({t['date']} -> {res['date']}), но задача защищена ({self._state_label(t)})",
                            }
                        )
                        protected_items.append(
                            {"id": t["id"], "title": t["title"], "date": t["date"], "assignee": t["assignee"], "state": self._state_label(t)}
                        )
                    elif t["questions"] or t["attachments"]:
                        conflicts.append(
                            {
                                "source_row": res["item"].get("source_row"),
                                "existing_task_id": t["id"],
                                "title": t["title"],
                                "date": res["date"],
                                "assignee": t["assignee"],
                                "reason": f"Изменение срока ({t['date']} -> {res['date']}) у задачи с перепиской или вложениями требует ручного решения",
                            }
                        )
                    else:
                        old_cref = str(t.get("completion_ref") or "").strip()
                        new_cref = res["completion_ref"] or old_cref
                        to_update.append(
                            {
                                "task_id": t["id"],
                                "title": t["title"],
                                "old_date": t["date"],
                                "new_date": res["date"],
                                "deadline_raw": res["deadline_raw"],
                                "old_completion_ref": old_cref,
                                "new_completion_ref": new_cref,
                                "project": res["project"],
                            }
                        )

                # Remaining unmatched existing tasks in this plan: protected stay, active become soft-archive candidates
                to_archive: List[Dict[str, Any]] = []
                for t in sorted(unmatched_existing.values(), key=lambda x: (x["date"], x["id"])):
                    if self._is_protected_from_plan_replace(t):
                        protected_items.append(
                            {"id": t["id"], "title": t["title"], "date": t["date"], "assignee": t["assignee"], "state": self._state_label(t)}
                        )
                    else:
                        to_archive.append(
                            {
                                "id": t["id"],
                                "title": t["title"],
                                "date": t["date"],
                                "assignee": t["assignee"],
                                "messages_count": len(t["questions"]),
                                "attachments_count": len(t["attachments"]),
                            }
                        )

                op_id = str(uuid.uuid4())
                preview_payload = {
                    "op_id": op_id,
                    "plan_id": existing_plan_id,
                    "plan_name": clean_name,
                    "period": clean_period,
                    "department_id": eff_dept_id,
                    "department_name": dept_name,
                    "file_sha256": file_sha256,
                    "snapshot_hash": snapshot_hash,
                    "can_apply": len(conflicts) == 0,
                    "counts": {
                        "to_add": len(to_add_serialized),
                        "unchanged": len(unchanged_ids),
                        "to_update": len(to_update),
                        "to_archive": len(to_archive),
                        "protected": len(protected_items),
                        "conflicts": len(conflicts),
                    },
                    "to_add_items": to_add_serialized,
                    "to_update": to_update,
                    "to_archive": to_archive,
                    "protected": protected_items,
                    "conflicts": conflicts,
                    "unrecognized_assignees": unrecognized_assignees,
                    "warnings": list(warnings or []),
                }
                conn.execute(
                    """INSERT INTO plan_import_ops
                       (op_id, plan_id, actor_id, file_sha256, snapshot_hash, status, preview_json, result_json, created_at)
                       VALUES (?, ?, ?, ?, ?, 'preview', ?, '{}', ?)""",
                    (
                        op_id,
                        existing_plan_id,
                        user["id"],
                        file_sha256,
                        snapshot_hash,
                        json.dumps(preview_payload, ensure_ascii=False),
                        _now_iso(),
                    ),
                )
                conn.commit()
                public_preview = dict(preview_payload)
                public_preview.pop("to_add_items", None)
                return public_preview
            finally:
                conn.close()

    def _create_pre_replace_safety_backup(self, op_id: str, actor_name: str) -> str:
        """Stage 3.5: Create a verified DB + registered-attachments snapshot before applying plan replacement."""
        backups_dir = os.path.join(os.path.dirname(os.path.abspath(self.db_path)), "server_backups")
        os.makedirs(backups_dir, exist_ok=True)
        pseudo_admin = {"id": 0, "full_name": actor_name, "role": "admin"}
        _fname, tmp_zip, _sz = self.create_backup_zip_file(pseudo_admin)
        dst_zip = os.path.join(backups_dir, f"pre_plan_replace_{op_id[:8]}.zip")
        os.replace(tmp_zip, dst_zip)
        # Keep at most 5 automatic pre-plan backups so disk space stays bounded
        existing = sorted(
            [
                os.path.join(backups_dir, f)
                for f in os.listdir(backups_dir)
                if f.startswith("pre_plan_replace_") and f.endswith(".zip")
            ],
            key=lambda p: os.path.getmtime(p),
        )
        while len(existing) > 5:
            old = existing.pop(0)
            try:
                os.remove(old)
            except OSError:
                pass
        return dst_zip

    def apply_plan_replacement(
        self,
        user: Dict[str, Any],
        op_id: str,
        file_sha256: str = "",
        _fail_mid_batch_for_test: bool = False,
    ) -> Dict[str, Any]:
        """Stage 3.5-3.7: Re-verify permissions, file hash, safety backup, and snapshot hash, then apply in ONE transaction."""
        if user["role"] not in MANAGER_ROLES:
            raise PermissionError("Обновление плана доступно только руководителю или администратору")
        clean_op = str(op_id or "").strip()
        if not clean_op:
            raise ValueError("Не указан идентификатор операции предпросмотра (op_id)")

        # Read op metadata first to check idempotent replay or file mismatch
        with self._lock:
            conn = self._connect()
            try:
                op_row = conn.execute("SELECT * FROM plan_import_ops WHERE op_id = ?", (clean_op,)).fetchone()
                if not op_row:
                    raise ValueError("Операция предпросмотра не найдена. Выполните предпросмотр заново.")
                if file_sha256 and op_row["file_sha256"] != file_sha256:
                    raise ConflictError("Контрольная сумма файла не совпадает с предпросмотром. Выполните новый предпросмотр.")
                if op_row["status"] == "applied":
                    saved = json.loads(op_row["result_json"] or "{}")
                    saved["idempotent_replay"] = True
                    return saved
                preview = json.loads(op_row["preview_json"])
            finally:
                conn.close()

        if user["role"] == "dept_head" and preview.get("department_id") != user["department_id"]:
            raise PermissionError("Начальник отдела может подтверждать обновление только плана своего отдела")
        if not preview.get("can_apply") or preview.get("counts", {}).get("conflicts", 0) > 0:
            raise ConflictError("Обновление плана заблокировано: имеются неразрешённые конфликты в предпросмотре.")

        # Stage 3.5: Prepare verified backup snapshot before starting destructive/batch replacement
        safety_backup_path = self._create_pre_replace_safety_backup(clean_op, user["full_name"])

        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                op_row2 = conn.execute("SELECT * FROM plan_import_ops WHERE op_id = ?", (clean_op,)).fetchone()
                if not op_row2:
                    raise ValueError("Операция предпросмотра не найдена")
                if op_row2["status"] == "applied":
                    conn.rollback()
                    saved = json.loads(op_row2["result_json"] or "{}")
                    saved["idempotent_replay"] = True
                    return saved

                current_hash, current_tasks = self._compute_plan_snapshot_locked(
                    conn,
                    preview.get("plan_id"),
                    preview["plan_name"],
                    preview["period"],
                    preview.get("department_id"),
                )
                if current_hash != op_row2["snapshot_hash"]:
                    conn.rollback()
                    raise ConflictError(
                        "Состояние задач плана было изменено другим пользователем после предпросмотра. "
                        "Повторите предпросмотр."
                    )

                plan = self._get_or_create_plan_locked(
                    conn,
                    preview["plan_name"],
                    preview["period"],
                    preview.get("department_id"),
                )
                plan_id = int(plan["id"])
                tasks_by_id = {t["id"]: t for t in current_tasks}
                active_users = [
                    dict(r) for r in conn.execute("SELECT * FROM users WHERE is_active = 1").fetchall()
                ]
                now_iso = _now_iso()
                wrote_any = False

                # 1. Apply in-place updates
                updated_ids: List[str] = []
                for upd in preview.get("to_update") or []:
                    t_cur = tasks_by_id.get(upd["task_id"])
                    if not t_cur:
                        raise ConflictError("Задача для обновления не найдена; повторите предпросмотр")
                    conn.execute(
                        "UPDATE tasks SET date = ?, deadline_raw = ?, completion_ref = ?, project = ? WHERE id = ?",
                        (
                            upd["new_date"],
                            upd["deadline_raw"],
                            upd["new_completion_ref"],
                            upd["project"],
                            upd["task_id"],
                        ),
                    )
                    self._record_history(
                        conn,
                        upd["task_id"],
                        user,
                        "plan_updated",
                        t_cur["date"],
                        upd["new_date"],
                        f"Обновлено по плану «{plan['name']}» ({plan['period']})",
                    )
                    updated_ids.append(upd["task_id"])
                    wrote_any = True
                    if _fail_mid_batch_for_test:
                        raise RuntimeError("Искусственный сбой посреди транзакции обновления плана")

                # 2. Insert new tasks bound to plan_id
                added_ids: List[str] = []
                needs_binding_cnt = 0
                for raw_item in preview.get("to_add_items") or []:
                    res = self._resolve_imported_item_locked(
                        conn, user, raw_item, active_users, default_dept_id=preview.get("department_id")
                    )
                    if res["needs_binding"]:
                        needs_binding_cnt += 1
                    tid = self._insert_imported_task_locked(conn, user, res, plan_id, now_iso)
                    added_ids.append(tid)
                    wrote_any = True
                    if _fail_mid_batch_for_test:
                        raise RuntimeError("Искусственный сбой посреди транзакции обновления плана")

                # 3. Soft-archive tasks missing from the new Word plan (single transaction, attachments intact)
                archived_ids: List[str] = []
                for arch in preview.get("to_archive") or []:
                    t_cur = tasks_by_id.get(arch["id"])
                    if not t_cur:
                        raise ConflictError("Архивируемая задача изменилась; повторите предпросмотр")
                    self._archive_task_locked(
                        conn,
                        user,
                        t_cur,
                        now_iso,
                        f"Архивировано при обновлении плана «{plan['name']}» ({plan['period']})",
                    )
                    archived_ids.append(arch["id"])
                    wrote_any = True
                    if _fail_mid_batch_for_test:
                        raise RuntimeError("Искусственный сбой посреди транзакции обновления плана")

                if _fail_mid_batch_for_test and not wrote_any:
                    raise RuntimeError("Искусственный сбой посреди транзакции обновления плана")

                result_payload = {
                    "op_id": clean_op,
                    "plan_id": plan_id,
                    "plan_name": plan["name"],
                    "period": plan["period"],
                    "department_id": plan["department_id"],
                    "added": len(added_ids),
                    "updated": len(updated_ids),
                    "archived": len(archived_ids),
                    "unchanged": int(preview["counts"]["unchanged"]),
                    "protected": int(preview["counts"]["protected"]),
                    "needs_binding": needs_binding_cnt,
                    "added_ids": added_ids,
                    "updated_ids": updated_ids,
                    "archived_ids": archived_ids,
                    "safety_backup": os.path.basename(safety_backup_path),
                    "idempotent_replay": False,
                }
                conn.execute(
                    "UPDATE plan_import_ops SET plan_id = ?, status = 'applied', result_json = ? WHERE op_id = ?",
                    (plan_id, json.dumps(result_payload, ensure_ascii=False), clean_op),
                )
                conn.commit()
                return result_payload
            except Exception:
                try:
                    conn.rollback()
                except sqlite3.Error:
                    pass
                raise
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # Offline LAN Client Self-Update Distribution (x64 / x86 + SHA-256)
    # ------------------------------------------------------------------
    def _update_manifest_path(self) -> str:
        return os.path.join(self.updates_dir, "manifest.json")

    def _read_update_manifest(self) -> Dict[str, Any]:
        mpath = self._update_manifest_path()
        if not os.path.exists(mpath):
            return {"version": "", "notes": "", "updated_at": "", "updated_by": "", "builds": {}}
        try:
            with open(mpath, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("builds", {})
                return data
        except (OSError, json.JSONDecodeError):
            pass
        return {"version": "", "notes": "", "updated_at": "", "updated_by": "", "builds": {}}

    def save_client_update(
        self,
        user: Dict[str, Any],
        arch: str,
        version: str,
        payload: bytes,
        notes: str = "",
    ) -> Dict[str, Any]:
        if user["role"] != "admin":
            raise PermissionError("Публикация обновлений доступна только администратору")
        arch_clean = arch.strip().lower()
        raw, release, signed_fields = update_security.unpack_release(
            payload, self._update_public_key(), arch_clean, version.strip()
        )
        with self._lock:
            manifest = self._read_update_manifest()
            builds = manifest.get("builds") if isinstance(manifest.get("builds"), dict) else {}
            previous = builds.get(arch_clean)
            if isinstance(previous, dict):
                try:
                    old_release = update_security.verify_info(previous, self._update_public_key(), arch_clean)
                except ValueError:
                    old_release = None  # legacy unsigned manifests never count as trusted releases
                if old_release and update_security.version_tuple(release["version"]) <= update_security.version_tuple(old_release["version"]):
                    raise ValueError("Версия должна быть новее уже опубликованной версии этой разрядности")
            os.makedirs(self.updates_dir, exist_ok=True)
            # Content-addressed file preserves the previous publication until the manifest commit.
            fname = f"PoryadokClient_{arch_clean}_{release['sha256']}.exe"
            dst = os.path.join(self.updates_dir, fname)
            tmp = dst + ".tmp"
            with open(tmp, "wb") as f:
                f.write(raw)
            os.replace(tmp, dst)
            builds[arch_clean] = {
                **release, **signed_fields, "filename": fname, "updated_at": _now_display(),
            }
            manifest.update({"version": release["version"], "notes": release["notes"],
                             "updated_at": _now_display(), "updated_by": user["full_name"], "builds": builds})
            mpath = self._update_manifest_path()
            mtmp = mpath + ".tmp"
            with open(mtmp, "w", encoding="utf-8") as f:
                json.dump(manifest, f, ensure_ascii=False, indent=2)
            os.replace(mtmp, mpath)
            if isinstance(previous, dict) and previous.get("filename") != fname:
                old_name = str(previous.get("filename", ""))
                if re.fullmatch(r"PoryadokClient_" + arch_clean + r"_[0-9a-f]{64}\.exe", old_name):
                    try:
                        os.remove(os.path.join(self.updates_dir, old_name))
                    except OSError:
                        pass
            return self.get_client_update_info(arch_clean)

    def _update_public_key(self) -> str:
        return os.path.join(os.path.dirname(os.path.abspath(self.db_path)), update_security.PUBLIC_KEY_FILENAME)

    def get_client_update_info(self, arch: str = "") -> Dict[str, Any]:
        with self._lock:
            manifest = self._read_update_manifest()
            builds = manifest.get("builds") if isinstance(manifest.get("builds"), dict) else {}
            clean_builds: Dict[str, Any] = {}
            for a_key in ("x64", "x86"):
                b = builds.get(a_key)
                if isinstance(b, dict) and b.get("filename"):
                    try:
                        release = update_security.verify_info(b, self._update_public_key(), a_key)
                    except ValueError:
                        continue  # never advertise a legacy or untrusted publication
                    fname = f"PoryadokClient_{a_key}_{release['sha256']}.exe"
                    fpath = os.path.join(self.updates_dir, fname)
                    if b["filename"] == fname and os.path.isfile(fpath) and os.path.getsize(fpath) == release["size"]:
                        clean_builds[a_key] = b
            arch_clean = arch.strip().lower()
            if arch_clean in ("x64", "x86"):
                b = clean_builds.get(arch_clean)
                if b:
                    return {
                        "available": True,
                        "arch": arch_clean,
                        "version": str(b.get("version") or manifest.get("version") or ""),
                        "notes": str(b["notes"]),
                        "signed_manifest": b["signed_manifest"], "signature": b["signature"],
                        "sha256": str(b.get("sha256") or ""),
                        "size": int(b.get("size") or 0),
                        "filename": str(b.get("filename") or f"PoryadokClient_{arch_clean}.exe"),
                        "updated_at": str(b.get("updated_at") or manifest.get("updated_at") or ""),
                        "builds": clean_builds,
                    }
                return {
                    "available": False,
                    "arch": arch_clean,
                    "version": "",
                    "notes": "",
                    "sha256": "",
                    "size": 0,
                    "filename": "",
                    "updated_at": "",
                    "builds": clean_builds,
                }
            return {
                "available": bool(clean_builds),
                "version": str(manifest.get("version") or ""),
                "notes": str(manifest.get("notes") or ""),
                "updated_at": str(manifest.get("updated_at") or ""),
                "updated_by": str(manifest.get("updated_by") or ""),
                "builds": clean_builds,
            }

    def get_client_update_binary(self, arch: str) -> Optional[Tuple[str, bytes]]:
        arch_clean = arch.strip().lower()
        if arch_clean not in ("x64", "x86"):
            return None
        with self._lock:
            info = self.get_client_update_info(arch_clean)
            if not info.get("available"):
                return None
            fname = os.path.basename(info["filename"])
            fpath = os.path.join(self.updates_dir, fname)
            if not os.path.exists(fpath):
                return None
            try:
                with open(fpath, "rb") as f:
                    raw = f.read(update_security.MAX_EXE_BYTES + 1)
                release = update_security.verify_info(info, self._update_public_key(), arch_clean)
                update_security.verify_payload(raw, release)
            except (OSError, ValueError):
                return None
            return "PoryadokClient.exe", raw
