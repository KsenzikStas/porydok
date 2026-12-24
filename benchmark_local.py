"""Opt-in, synthetic loopback benchmark of GET /api/tasks on a fresh SQLite DB.

Examples (never uses an existing task database or external host):
  python benchmark_local.py --clients 10 --tasks 100
  python benchmark_local.py --clients 10,50,100 --tasks 1000,5000 --rounds 3

Each matrix cell starts its own server process with one fixture admin session.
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
import sqlite3
import statistics
import sys
import tempfile
import threading
import time
from typing import Dict, Any, List

import server


def seed_tasks(db_path: str, user: Dict[str, Any], count: int) -> None:
    # Match the schema used by test_server's 5000-task boundary fixture so
    # fixture generation is outside the timings and does not create giant logs.
    rows = (
        (f'bench-{i:05d}', f'Поручение {i}', '2030-01-01', '', user['full_name'], user['id'], user['department_id'],
         user['full_name'], user['id'], None, 0, 0, None, '', 0, 'План работы', 'Без тега', '#D8F3DC',
         None, 1, 0, 0, 0, 0, 0, None, 0, '', '', '', None, '', '', None, '2026-01-01 12:00:00')
        for i in range(count)
    )
    with sqlite3.connect(db_path) as db:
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


def server_worker(pipe, task_count: int) -> None:
    try:
        with tempfile.TemporaryDirectory(prefix='poryadok_benchmark_') as td:
            db_path = os.path.join(td, 'synthetic.db')
            httpd, _, _ = server.create_server(host='127.0.0.1', port=0, db_path=db_path,
                                               legacy_json_path=None, admin_password='BenchmarkFixture123!')
            try:
                token, user = httpd.store.authenticate('admin', 'BenchmarkFixture123!')
                seed_tasks(db_path, user, task_count)
                # Avoid logging every benchmark request; authentication stays enabled.
                httpd.RequestHandlerClass.log_message = lambda *a, **k: None
                thread = threading.Thread(target=httpd.serve_forever, daemon=True)
                thread.start()
                try:
                    pipe.send({'port': httpd.server_address[1], 'token': token, 'peak_rss_before_mib': peak_rss_mib()})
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


def read_list(port: int, token: str, timeout: float, decode: bool = False):
    """Use direct HTTPConnection to force loopback and avoid environment proxies."""
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=timeout)
    try:
        conn.request('GET', '/api/tasks?only_mine=false', headers={'Authorization': 'Bearer ' + token,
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


def run_case(ctx, task_count: int, clients: int, rounds: int, timeout: float) -> Dict[str, Any]:
    parent, child = ctx.Pipe()
    proc = ctx.Process(target=server_worker, args=(child, task_count))
    proc.start()
    child.close()
    result: Dict[str, Any] = {'tasks': task_count, 'clients': clients, 'rounds': rounds}
    try:
        if not parent.poll(60):
            raise TimeoutError('server fixture startup timed out')
        ready = parent.recv()
        if 'error' in ready:
            raise RuntimeError(ready['error'])
        port, token = ready['port'], ready['token']
        _, warm = read_list(port, token, timeout, decode=True)
        if not isinstance(warm, list) or len(warm) != task_count:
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

                def request():
                    try:
                        gate.wait(timeout=15)
                        t0 = time.perf_counter()
                        size, _ = read_list(port, token, timeout)
                        return (time.perf_counter() - t0) * 1000, size, None
                    except Exception as exc:
                        return None, 0, f'{type(exc).__name__}: {exc}'

                batch = [pool.submit(request) for _ in range(clients)]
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
    parser.add_argument('--rounds', type=int, default=1)
    parser.add_argument('--timeout', type=float, default=60, help='socket inactivity timeout, seconds')
    args = parser.parse_args()
    if max(args.clients) > 100 or max(args.tasks) > 5000 or not 1 <= args.rounds <= 5 or not 1 <= args.timeout <= 120:
        parser.error('limit: 100 simultaneous clients, 5000 tasks, 1–5 rounds, 1–120s timeout per socket')
    ctx = multiprocessing.get_context('spawn')  # also exercises the Windows worker model
    failed = False
    for tasks in args.tasks:
        for clients in args.clients:
            result = run_case(ctx, tasks, clients, args.rounds, args.timeout)
            print(json.dumps(result, ensure_ascii=False), flush=True)
            failed = failed or 'error' in result or result.get('failed', 0) > 0
    return int(failed)


if __name__ == '__main__':
    multiprocessing.freeze_support()
    raise SystemExit(main())
