"""Opt-in, synthetic loopback benchmark of GET /api/tasks on a fresh SQLite DB.

Examples (never uses an existing task database or external host):
  python benchmark_local.py --clients 10 --tasks 100
  python benchmark_local.py --clients 10,50,100 --tasks 1000,5000 --rounds 3

Each matrix cell starts its own server process with synthetic admin sessions.
Use --user-mode distinct to create an independent admin user/session per client.
Use --rich for representative discussion history and per-user unread counters.
Independent concurrent HTTP clients read the full list and check Content-Length.
The latency includes server authentication, DB reads, JSON and loopback transfer;
client-side JSON parsing, real LAN delay, SSE, writes and GUI are not measured.
Linux/macOS peak RSS is for the isolated server process (not the load clients).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import http.client
import json
import math
import multiprocessing
import os
import secrets
import sqlite3
from contextlib import closing
import statistics
import sys
import tempfile
import threading
import time
from typing import Dict, Any, List

import server
import storage


def seed_tasks(db_path: str, user: Dict[str, Any], count: int) -> None:
    # Match the schema used by test_server's 5000-task boundary fixture so
    # fixture generation is outside the timings and does not create giant logs.
    rows = (
        (f'bench-{i:05d}', f'Поручение {i}', '2030-01-01', '', user['full_name'], user['id'], user['department_id'],
         user['full_name'], user['id'], None, 0, 0, None, '', 0, 'План работы', 'Без тега', '#D8F3DC',
         None, 1, 0, 0, 0, 0, 0, None, 0, '', '', '', None, '', '', None, '2026-01-01 12:00:00')
        for i in range(count)
    )
    with closing(sqlite3.connect(db_path)) as db, db:
        db.executemany('''INSERT INTO tasks (
            id, title, date, deadline_raw, assignee, assignee_id, department_id,
            created_by, created_by_id, owner_id, is_personal, direct_from_unit_head,
            reviewer_id, review_stage, needs_binding, project, tag, color,
            start_hour, duration, done, in_progress, review, returned, accepted,
            accepted_by_id, archived, archived_at, requested_date, requested_date_reason,
            requested_date_by_id, requested_date_by_name, completion_ref, plan_id, created_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', rows)


def peak_rss_mib():
    try:
        import resource
    except ImportError:
        return None  # Standard-library ru_maxrss is not available on Windows.
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(rss / (1024 * 1024 if sys.platform == 'darwin' else 1024), 2)


def server_worker(pipe, task_count: int, clients: int, user_mode: str, rich: bool) -> None:
    try:
        with tempfile.TemporaryDirectory(prefix='poryadok_benchmark_') as td:
            db_path = os.path.join(td, 'synthetic.db')
            httpd, _, _ = server.create_server(host='127.0.0.1', port=0, db_path=db_path,
                                               legacy_json_path=None, admin_password='BenchmarkFixture123!')
            try:
                token, user = httpd.store.authenticate('admin', 'BenchmarkFixture123!')
                tokens = [token]
                users = [user]
                if user_mode == 'distinct':
                    # Fixtures share a synthetic password hash to keep setup outside the timings.
                    # Tokens are independent, valid server-created sessions; no real user data.
                    with closing(sqlite3.connect(db_path)) as db, db:
                        pwd_hash = db.execute("SELECT password_hash FROM users WHERE id = ?", (user['id'],)).fetchone()[0]
                        for i in range(1, clients):
                            login = f'benchmark{i}'
                            uid = db.execute("INSERT INTO users (login,login_norm,full_name,full_name_norm,password_hash,role,department_id,is_active,created_at) VALUES (?,?,?,?,?,'admin',?,1,?)",
                                             (login,login,login,login,pwd_hash,user['department_id'],storage._now_iso())).lastrowid
                            fixture_token = secrets.token_urlsafe(32)
                            now = storage._now_iso()
                            db.execute("INSERT INTO sessions(token,user_id,remember,created_at,last_seen_at) VALUES (?,?,0,?,?)",
                                       (httpd.store._session_hash(fixture_token),uid,now,now))
                            tokens.append(fixture_token)
                            users.append({'id':uid,'full_name':login})
                seed_tasks(db_path, user, task_count)
                if rich:
                    with closing(sqlite3.connect(db_path)) as db, db:
                        # Two synthetic messages per fifth task; distribute authors and assign inventory.
                        rows = ((f'msg-{i}-{j}',f'bench-{i:05d}',users[(i+j)%len(users)]['full_name'],
                                 users[(i+j)%len(users)]['id'],1,'Синтетическое обсуждение поручения '*3,'2026-01-01 12:00:00')
                                for i in range(0,task_count,5) for j in range(2))
                        db.executemany("INSERT INTO task_messages(id,task_id,author,author_id,is_admin,text,created_at) VALUES (?,?,?,?,?,?,?)", rows)
                        for i in range(0,task_count,7):
                            assignee = users[(i//7)%len(users)]
                            db.execute('UPDATE tasks SET assignee = ?, assignee_id = ? WHERE id = ?',
                                       (assignee['full_name'],assignee['id'],f'bench-{i:05d}'))
                        for i, reader in enumerate(users):
                            db.execute('INSERT INTO task_message_reads(user_id,task_id,last_read_seq) SELECT ?,task_id,MAX(seq) FROM task_messages WHERE task_id = ? GROUP BY task_id',
                                       (reader['id'],f'bench-{(i*5)%task_count:05d}'))

                # Avoid logging every benchmark request; authentication stays enabled.
                httpd.RequestHandlerClass.log_message = lambda *a, **k: None
                thread = threading.Thread(target=httpd.serve_forever, daemon=True)
                thread.start()
                try:
                    pipe.send({'port': httpd.server_address[1], 'tokens': tokens, 'peak_rss_before_mib': peak_rss_mib()})
                    pipe.recv()  # shutdown requested after the load clients finish
                    pipe.send({'peak_rss_after_mib': peak_rss_mib()})
                finally:
                    httpd.shutdown()
                    thread.join(timeout=5)
            finally:
                httpd.server_close()
    except Exception as exc:
        try:
            pipe.send({'error': f'{type(exc).__name__}: {exc}'})
        except (BrokenPipeError, OSError):
            pass
    finally:
        pipe.close()


def read_list(port: int, token: str, timeout: float, decode: bool = False, limit: int = 0):
    """Use direct HTTPConnection to force loopback and avoid environment proxies."""
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=timeout)
    try:
        url = '/api/tasks?only_mine=false' + (f'&limit={limit}' if limit else '')
        conn.request('GET', url, headers={'Authorization': 'Bearer ' + token,
                                                                'Connection': 'close'})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f'HTTP {response.status}')
        expected = response.getheader('Content-Length')
        if decode:
            body = response.read()
            size = len(body)
            decoded = json.loads(body)
        else:
            size = 0
            while True:
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                size += len(chunk)
            decoded = None
        if expected is None or size != int(expected):
            raise RuntimeError('missing or truncated response')
        return size, decoded
    finally:
        conn.close()


def run_case(ctx, task_count: int, clients: int, rounds: int, timeout: float, user_mode: str, rich: bool, limit: int = 0) -> Dict[str, Any]:
    parent, child = ctx.Pipe()
    proc = ctx.Process(target=server_worker, args=(child, task_count, clients, user_mode, rich))
    proc.start()
    child.close()
    result: Dict[str, Any] = {'tasks': task_count, 'clients': clients, 'rounds': rounds, 'user_mode': user_mode, 'rich': rich}
    try:
        if not parent.poll(60):
            raise TimeoutError('server fixture startup timed out')
        ready = parent.recv()
        if 'error' in ready:
            raise RuntimeError(ready['error'])
        port, tokens = ready['port'], ready['tokens']
        result['limit'] = limit
        _, warm = read_list(port, tokens[0], timeout, decode=True, limit=limit)
        if not isinstance(warm, list) or len(warm) != min(limit or task_count, task_count):
            raise RuntimeError('warmup task count mismatch')
        del warm
        result['peak_rss_before_mib'] = ready['peak_rss_before_mib']
        latencies: List[float] = []
        errors: List[str] = []
        total_bytes = 0
        start_wall = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=clients) as pool:
            for _ in range(rounds):
                gate = threading.Barrier(clients)

                def request(index):
                    try:
                        gate.wait(timeout=15)
                        t0 = time.perf_counter()
                        size, _ = read_list(port, tokens[index % len(tokens)], timeout, limit=limit)
                        return (time.perf_counter() - t0) * 1000, size, None
                    except Exception as exc:
                        return None, 0, f'{type(exc).__name__}: {exc}'

                batch = [pool.submit(request, index) for index in range(clients)]
                for future in batch:
                    latency, size, error = future.result()
                    if error:
                        errors.append(error)
                    else:
                        latencies.append(latency)
                        total_bytes += size
        elapsed = time.perf_counter() - start_wall
        parent.send('stop')
        if parent.poll(10):
            finish = parent.recv()
            result['peak_rss_after_mib'] = finish.get('peak_rss_after_mib')
        result.update({'success': len(latencies), 'failed': len(errors), 'wall_seconds': round(elapsed, 3),
                       'requests_per_second': round(len(latencies) / elapsed, 2),
                       'response_mib': round(total_bytes / 1024**2, 2)})
        if latencies:
            result['p50_ms'] = round(statistics.median(latencies), 1)
            result['p95_ms'] = round(sorted(latencies)[math.ceil(len(latencies) * 0.95) - 1], 1)
        if errors:
            result['sample_errors'] = sorted(set(errors))[:3]
    except Exception as exc:
        result['error'] = f'{type(exc).__name__}: {exc}'
        try:
            parent.send('stop')
        except (BrokenPipeError, EOFError, OSError):
            pass
    finally:
        parent.close()
        proc.join(timeout=5)
        if proc.is_alive():
            proc.terminate()
            proc.join(timeout=5)
    return result


def csv_positive(value: str) -> List[int]:
    try:
        values = [int(x) for x in value.split(',')]
        if not values or any(x <= 0 for x in values):
            raise ValueError
        return values
    except ValueError:
        raise argparse.ArgumentTypeError('expected comma-separated positive integers')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--tasks', type=csv_positive, default=[1000, 5000])
    parser.add_argument('--clients', type=csv_positive, default=[10, 50, 100])
    parser.add_argument('--user-mode', choices=['same','distinct','both'], default='same')
    parser.add_argument('--rich', action='store_true')
    parser.add_argument('--rounds', type=int, default=1)
    parser.add_argument('--timeout', type=float, default=60, help='socket inactivity timeout, seconds')
    parser.add_argument('--limit', type=int, default=0, help='0 for the legacy full response, 1–500 for a page')
    args = parser.parse_args()
    if not 0 <= args.limit <= 500:
        parser.error('limit must be 0–500')
    if max(args.clients) > 100 or max(args.tasks) > 5000 or not 1 <= args.rounds <= 5 or not 1 <= args.timeout <= 120:
        parser.error('limit: 100 simultaneous clients, 5000 tasks, 1–5 rounds, 1–120s timeout per socket')
    ctx = multiprocessing.get_context('spawn')  # also exercises the Windows worker model
    failed = False
    for user_mode in (('same','distinct') if args.user_mode == 'both' else (args.user_mode,)):
        for tasks in args.tasks:
            for clients in args.clients:
                result = run_case(ctx, tasks, clients, args.rounds, args.timeout, user_mode, args.rich, args.limit)
                print(json.dumps(result, ensure_ascii=False), flush=True)
                failed = failed or 'error' in result or result.get('failed', 0) > 0
    return int(failed)


if __name__ == '__main__':
    multiprocessing.freeze_support()
    raise SystemExit(main())
