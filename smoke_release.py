"""Smoke-test real frozen Windows applications in distinct temporary folders.

No real configurations, databases, certificates or credentials are opened.
Run only against freshly built/verified architecture outputs.
"""
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.request import build_opener, ProxyHandler, Request
from urllib.error import HTTPError, URLError
import uuid

from check_pe import verify_pe

OPENER = build_opener(ProxyHandler({}))


def wait_for(predicate, seconds, message):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(0.25)
    raise RuntimeError(message)


def request(base, route, body=None, token=None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = Request(base + route, headers=headers,
                  data=json.dumps(body).encode("utf-8") if body is not None else None)
    with OPENER.open(req, timeout=3) as response:
        return response.status, response.read()


def exercise_server_api(base, secret):
    """Check the real application API contract without logging bodies/credentials."""
    def expect(route, *, body=None, token=None, expected=200):
        method = "POST" if body is not None else "GET"
        try:
            status, data = request(base, route, body, token)
        except HTTPError as exc:
            status = exc.code
            exc.close()
            raise RuntimeError(f"{method} {route}: expected HTTP {expected}, got {status}") from None
        if status != expected:
            raise RuntimeError(f"{method} {route}: expected HTTP {expected}, got {status}")
        try:
            return json.loads(data)
        except (ValueError, UnicodeError):
            raise RuntimeError(f"{method} {route}: response was not JSON") from None

    login = expect("/api/login", body={"login": "admin", "password": secret})
    token = login.get("token") if isinstance(login, dict) else None
    if not isinstance(token, str) or not token:
        raise RuntimeError("Login succeeded without a session token.")
    who = expect("/api/me", token=token)
    if not isinstance(who, dict) or who.get("login") != "admin":
        raise RuntimeError("Authenticated identity did not match synthetic admin.")
    # Unlike other entity creation routes, POST /api/tasks explicitly returns 200.
    task = expect("/api/tasks", body={"title": "Synthetic smoke task", "is_personal": True}, token=token)
    if not isinstance(task, dict) or not task.get("id") or not task.get("is_personal"):
        raise RuntimeError("Task creation did not return the synthetic personal task.")
    task_id = task["id"]
    tasks = expect("/api/tasks", token=token)
    if not isinstance(tasks, list) or not any(isinstance(t, dict) and t.get("id") == task_id for t in tasks):
        raise RuntimeError("Created task was not returned by the authenticated list.")
    logged_out = expect("/api/logout", body={}, token=token)
    if not isinstance(logged_out, dict) or logged_out.get("ok") is not True:
        raise RuntimeError("Logout did not return its success status.")
    try:
        request(base, "/api/me", token=token)
    except HTTPError as exc:
        status = exc.code
        exc.close()
        if status != 401:
            raise RuntimeError(f"Revoked-session check expected HTTP 401, got {status}") from None
    else:
        raise RuntimeError("Revoked session still returned authenticated data.")
    return task_id


def print_safe_diagnostic(log):
    """Only print recent diagnostics from the isolated synthetic test folder."""
    try:
        raw = log.read_bytes()[-8192:]
    except OSError:
        return
    message = raw.decode("utf-8", errors="replace")
    safe_lines = []
    for line in message.splitlines():
        # Never pass along a password or token-bearing log line, even from this
        # disposable database. Server stack traces and route/status lines remain.
        lower = line.lower()
        if any(word in lower for word in ("парол", "password", "smokeonly-", "bearer ", "authorization:", "token=")):
            continue
        safe_lines.append(line)
    if safe_lines:
        print("Isolated application diagnostic (sensitive lines omitted):", flush=True)
        for line in safe_lines:
            print(line.encode("ascii", "backslashreplace").decode("ascii"), flush=True)


def cleanup_test_process(process):
    if process.poll() is None:
        # Only the PID of the isolated synthetic test process is targeted here,
        # never existing processes by image name.
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           check=False, timeout=10)
        if process.poll() is None:
            process.kill()
        process.wait(timeout=10)


def smoke_server(exe, work):
    work.mkdir()
    target = work / exe.name
    shutil.copy2(exe, target)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    (work / "server_config.json").write_text(json.dumps({
        "host": "127.0.0.1", "port": port, "tls_certfile": "", "tls_keyfile": "",
    }), encoding="utf-8")
    secret = "SmokeOnly-Aa1!" + uuid.uuid4().hex
    env = dict(os.environ, TASKWIDGET_ADMIN_PASSWORD=secret, PYTHONUNBUFFERED="1",
               PYTHONIOENCODING="utf-8")
    base = f"http://127.0.0.1:{port}"
    log = work / "smoke-server.log"
    try:
        with log.open("wb") as stream:
            process = subprocess.Popen([str(target)], cwd=work, env=env, stdin=subprocess.DEVNULL,
                                       stdout=stream, stderr=subprocess.STDOUT,
                                       creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
            try:
                def ready():
                    if process.poll() is not None:
                        raise RuntimeError(f"Frozen server exited early ({process.returncode}).")
                    try:
                        code, html = request(base, "/")
                    except (URLError, OSError):
                        return False
                    return code == 200 and b"theme.js" in html and b"app.js" in html
                wait_for(ready, 45, "Frozen server did not start on loopback.")
                print("Frozen server opened its loopback web panel.", flush=True)
                for route in ("/assets/app.css", "/assets/theme.js", "/assets/app.js"):
                    code, payload = request(base, route)
                    if code != 200 or len(payload) < 50:
                        raise RuntimeError(f"Missing packaged web asset: {route}")
                task_id = exercise_server_api(base, secret)
                print("Frozen server API: synthetic auth/task/logout and token revocation OK.", flush=True)
                # Ctrl+Break goes to this process group only; server maps it to
                # KeyboardInterrupt and executes its normal server_close() cleanup.
                process.send_signal(signal.CTRL_BREAK_EVENT)
                process.wait(timeout=20)
                if process.returncode != 0:
                    raise RuntimeError(f"Frozen server did not exit cleanly ({process.returncode}).")
                print("Frozen server returned exit code 0 after Ctrl+Break.", flush=True)
            finally:
                cleanup_test_process(process)
    except Exception:
        print_safe_diagnostic(log)
        raise
    db = work / "server_tasks.db"
    if not db.is_file() or (work / "initial_admin_password.txt").exists():
        raise RuntimeError("Unexpected server bootstrap output.")
    conn = sqlite3.connect(str(db))
    try:
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Frozen server database failed SQLite integrity_check.")
        row = conn.execute("SELECT title FROM tasks WHERE id=?", (task_id,)).fetchone()
        if row != ("Synthetic smoke task",):
            raise RuntimeError("Synthetic task did not persist after the clean shutdown.")
    finally:
        conn.close()
    print("Frozen server: loopback HTTP/assets, synthetic auth/task, console shutdown and SQLite integrity OK.")


def find_client_window(exe):
    """Match only a visible, exact-title window from the copied synthetic EXE."""
    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user.EnumWindows.restype = wintypes.BOOL
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.IsWindowVisible.restype = wintypes.BOOL
    user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.GetWindowTextW.restype = ctypes.c_int
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.GetWindowThreadProcessId.restype = wintypes.DWORD
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                  ctypes.POINTER(wintypes.DWORD)]
    kernel.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    found = []

    @callback_type
    def callback(hwnd, _):
        if not user.IsWindowVisible(hwnd):
            return True
        title = ctypes.create_unicode_buffer(256)
        user.GetWindowTextW(hwnd, title, len(title))
        if title.value != "Порядок":
            return True
        pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        handle = kernel.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if handle:
            try:
                image = ctypes.create_unicode_buffer(32768)
                length = wintypes.DWORD(len(image))
                if kernel.QueryFullProcessImageNameW(handle, 0, image, ctypes.byref(length)):
                    if os.path.normcase(os.path.realpath(image.value)) == os.path.normcase(str(exe.resolve())):
                        found.append(hwnd)
                        return False
            finally:
                kernel.CloseHandle(handle)
        return True

    user.EnumWindows(callback, 0)
    return found[0] if found else None


def smoke_client(exe, work):
    work.mkdir()
    target = work / exe.name
    shutil.copy2(exe, target)
    icon = exe.with_name("widget.ico")
    if icon.is_file():
        shutil.copy2(icon, work / "widget.ico")
    (work / "widget_config.json").write_text(json.dumps({
        "server_url": "http://127.0.0.1:8000", "remember_login": False, "theme": "dark",
    }), encoding="utf-8")
    process = subprocess.Popen([str(target)], cwd=work, stdin=subprocess.DEVNULL)
    try:
        def ready():
            if process.poll() is not None:
                raise RuntimeError(f"Frozen client exited before its login window ({process.returncode}).")
            err_log = work / "client_error.log"
            if err_log.is_file() and err_log.stat().st_size:
                print_safe_diagnostic(err_log)
                raise RuntimeError("Frozen client reported a startup error.")
            return find_client_window(target)
        hwnd = wait_for(ready, 45, "Frozen client did not show its login window.")
        user = ctypes.WinDLL("user32", use_last_error=True)
        user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user.PostMessageW.restype = wintypes.BOOL
        if not user.PostMessageW(hwnd, 0x0010, 0, 0):  # WM_CLOSE, normal application close
            raise ctypes.WinError(ctypes.get_last_error())
        process.wait(timeout=20)
        if process.returncode != 0:
            raise RuntimeError(f"Frozen client did not exit cleanly ({process.returncode}).")
    finally:
        cleanup_test_process(process)
    print("Frozen client: actual login window shown and closed normally.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("built_dir", type=Path)
    parser.add_argument("architecture", choices=("x86", "x64"))
    parser.add_argument("--server-only", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Actual frozen EXE smoke test requires Windows.")
    server = (args.built_dir / "PoryadokServer.exe").resolve()
    client = (args.built_dir / "PoryadokClient.exe").resolve()
    verify_pe(server, args.architecture)
    verify_pe(client, args.architecture)
    with tempfile.TemporaryDirectory(prefix="poryadok-release-smoke-") as directory:
        path = Path(directory)
        if args.server_only:
            smoke_server(server, path / "server")
            return
        # The CI runner may not have a console. A separate controller with a
        # dedicated console owns the server's process group and Ctrl+Break.
        controller = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()),
                                     str(args.built_dir.resolve()), args.architecture, "--server-only"],
                                    creationflags=subprocess.CREATE_NEW_CONSOLE,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    env=dict(os.environ, PYTHONIOENCODING="utf-8"),
                                    check=False, timeout=100)
        # New console does not inherit the CI console's output. Capture its
        # pipe explicitly so every progress line and traceback reaches CI.
        if controller.stdout:
            print(controller.stdout.decode("utf-8", errors="replace"), end="", flush=True)
        if controller.returncode:
            raise RuntimeError(f"Frozen-server controller exited with status {controller.returncode}.")
        smoke_client(client, path / "client")


if __name__ == "__main__":
    main()
