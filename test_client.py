"""Run with python -m unittest test_client on a machine with Tk."""
import gc
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

import widget_client as client


class LoginTest(unittest.TestCase):
    @staticmethod
    def _pump_until(root, predicate, timeout=3.0):
        deadline = time.monotonic() + timeout
        while not predicate():
            if time.monotonic() >= deadline:
                raise AssertionError("Timed out waiting for Tk condition")
            root.update()
            time.sleep(0.01)

    def test_first_launch(self):
        root = client.tk.Tk()
        self.addCleanup(gc.collect)
        self.addCleanup(root.destroy)
        errors = []
        root.report_callback_exception = lambda *exc: errors.append(exc)
        for name in ("save_cache", "save_cache_async", "save_config", "WindowsTrayIcon.start", "SSEWorker.start"):
            mocked = patch("widget_client." + name)
            mocked.start()
            self.addCleanup(mocked.stop)
        login_resp = (200, {"token": "tok-ivanov", "user": {"login": "Иванов", "full_name": "Иванов С.И.", "role": "employee"}, "is_admin": False})
        with patch.object(client, "load_cache", return_value=[]), patch.object(client, "http_request", return_value=login_resp) as req_mock:
            client.start_client(root, dict(client.DEFAULT_CONFIG, pin_mode=2))
            root.update()
            wrap = root.winfo_children()[0]
            wrap.grid_slaves(row=1, column=1)[0].insert(0, "Иванов")
            wrap.grid_slaves(row=2, column=1)[0].insert(0, "secret123")
            # Stage 6.4: Double Enter must trigger only ONE login request
            root.event_generate("<Return>")
            root.event_generate("<Return>")
            self._pump_until(root, lambda: hasattr(root, "app"))
            login_calls = [c for c in req_mock.call_args_list if "/api/login" in str(c)]
            self.assertEqual(len(login_calls), 1)
            self.assertFalse(errors, errors)
            self.assertIs(root.app.root, root)
            self.assertTrue(root.app.container.winfo_ismapped())
            self.assertEqual(root.app.cfg["user_login"], "Иванов")
            self.assertEqual(root.app.cfg["session_token"], "tok-ivanov")
            self.assertFalse(root.bind("<Return>"))
            client.SSEWorker.start.assert_called_once()
            for job in root.tk.splitlist(root.tk.call("after", "info")):
                root.after_cancel(job)

    def test_async_login_error_retry_and_cancel_during_flight(self):
        root = client.tk.Tk()
        self.addCleanup(gc.collect)
        self.addCleanup(root.destroy)
        errors = []
        root.report_callback_exception = lambda *exc: errors.append(exc)

        # 1. Server error -> re-enables form -> retry succeeds
        calls = []
        def fake_http(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                return 401, {"detail": "Неверный пароль"}
            return 200, {"token": "tok-2", "user": {"login": "petrov", "full_name": "Петров П.П.", "role": "employee"}}

        done_results = []
        dlg1 = client.tk.Toplevel(root)
        with patch.object(client.messagebox, "showwarning") as warn_mock, patch.object(client, "http_request", side_effect=fake_http):
            client._populate_login_form(dlg1, dict(client.DEFAULT_CONFIG, user_login="petrov"), done_results.append)
            root.update()
            wrap1 = dlg1.winfo_children()[0]
            wrap1.grid_slaves(row=2, column=1)[0].insert(0, "badpass")
            dlg1.event_generate("<Return>")
            self._pump_until(root, lambda: warn_mock.call_count == 1)
            self.assertEqual(len(done_results), 0)
            self.assertTrue(dlg1.winfo_exists())
            # Retry after failure
            dlg1.event_generate("<Return>")
            self._pump_until(root, lambda: len(done_results) == 1)
            self.assertEqual(done_results[0]["session_token"], "tok-2")

        # 2. Closing window while request is in flight ignores late response cleanly
        gate = threading.Event()
        late_results = []
        def slow_http(*args, **kwargs):
            gate.wait(1.5)
            return 200, {"token": "tok-late", "user": {"login": "late", "full_name": "Late", "role": "employee"}}

        dlg2 = client.tk.Toplevel(root)
        with patch.object(client, "http_request", side_effect=slow_http):
            client._populate_login_form(dlg2, dict(client.DEFAULT_CONFIG, user_login="late"), late_results.append)
            root.update()
            wrap2 = dlg2.winfo_children()[0]
            wrap2.grid_slaves(row=2, column=1)[0].insert(0, "pass")
            dlg2.event_generate("<Return>")
            root.update()
            # Cancel/close window before network thread finishes
            dlg2.protocol("WM_DELETE_WINDOW")
            dlg2.destroy()
            gate.set()
            time.sleep(0.08)
            root.update()
            self.assertEqual(late_results, [])
            self.assertEqual(errors, [])


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.root = client.tk.Tk()
        self.addCleanup(gc.collect)
        self.addCleanup(self.root.destroy)
        self.errors = []
        self.root.report_callback_exception = lambda *exc: self.errors.append(exc)
        for name in ("save_cache", "save_cache_async", "save_config", "WindowsTrayIcon.start", "SSEWorker.start",
                     "messagebox.showwarning", "messagebox.askyesno"):
            mock = patch("widget_client." + name)
            mock.start()
            self.addCleanup(mock.stop)
        tasks = [dict(id=str(n), title="Test " + str(n), date="2026-12-15", done=False)
                 for n in range(30)]
        with patch.object(client, "load_cache", return_value=tasks):
            self.app = client.DesktopTaskWidget(self.root, dict(client.DEFAULT_CONFIG))
        self.app._handle_sync_payload({"tasks":tasks, "workflow":False})
        self.root.update()

    def tearDown(self):
        for handle in self.root.tk.splitlist(self.root.tk.call("after", "info")):
            self.root.after_cancel(handle)
        self.assertEqual(self.errors, [])

    def pump(self, condition):
        deadline = time.monotonic() + 3
        while not condition():
            self.assertLess(time.monotonic(), deadline)
            self.root.update()
            time.sleep(.005)

    def _screen(self, win, scale):
        client._dpi_scale.return_value = scale
        win._dpi_at = 0
        client.follow_dpi(win)
        self.root.update()

    def test_window_and_fonts_follow_screen_scale(self):
        root, app = self.root, self.app
        px = lambda: int(root.tk.call("font", "configure", "{Segoe UI} 12 bold", "-size"))
        with patch.object(client, "_dpi_scale", return_value=1.0), \
                patch.object(client, "_mouse_down", return_value=False):
            self._screen(root, 1.0)
            root.geometry("460x540")
            root.update()
            self.assertEqual(px(), -16)
            cards = {key: card for key, (_, card) in app.cards.items()}
            with patch.object(client, "_mouse_down", return_value=True):
                self._screen(root, 1.5)
                # Destroying the cards would cancel the drag.
                self.assertTrue(cards and all(card.winfo_exists() for card in cards.values()))
            self.pump(lambda: not any(card.winfo_exists() for card in cards.values()))
            self.assertEqual((px(), app.dpi_scale, root.winfo_width()), (-24, 1.5, 690))
            self._screen(root, 1.0)
            self.assertEqual((px(), root.winfo_width(), root.winfo_height()), (-16, 460, 540))
            # Windows cancels a drag and puts the former size back before the scale changes again.
            self._screen(root, 1.5)
            root.geometry("460x540")
            root.update()
            self._screen(root, 1.0)
            self.assertEqual((root.winfo_width(), root.winfo_height()), (460, 540))

    def test_dialog_has_one_size_per_screen_scale(self):
        with patch.object(client, "_dpi_scale", return_value=1.0):
            self._screen(self.root, 1.0)
            dlg = client.AddTaskDialog(self.root, client.datetime.date.today(), "t", ["План"])
            self.root.update()
            sizes = []
            for scale in (1.0, 1.5, 1.0, 1.5):
                self._screen(dlg, scale)
                sizes.append((dlg.winfo_width(), dlg.winfo_height()))
                self.assertEqual(dlg.minsize(), dlg.maxsize())
            self.assertEqual(sizes[:2], sizes[2:])
            self.assertGreater(sizes[1][0], sizes[0][0])
            dlg.destroy()

    def test_large_compact_list_paginates_and_searches_all_tasks(self):
        app = self.app
        tasks = [dict(id=str(n), title=f"Large list task {n}", date="2026-12-15", done=False)
                 for n in range(250)]
        with patch.object(client, "save_cache_async"):
            app._handle_sync_payload({"tasks": tasks, "workflow": False})
        self.assertEqual(len(app.tasks), 250)
        self.assertEqual(len(app.cards), 100)
        self.assertEqual(app._card_page_count, 3)
        app._change_card_page(1)
        self.assertEqual(set(app.cards), {str(n) for n in range(100, 200)})
        app._change_card_page(1)
        self.assertEqual(set(app.cards), {str(n) for n in range(200, 250)})
        app.query.set("Large list task 249")
        app._render_tasks()
        self.assertEqual(set(app.cards), {"249"})
        self.assertEqual(app._card_page, 0)
        app.query.set("")
        app._render_tasks()
        self.assertEqual(len(app.cards), 100)
        app._toggle_mode()
        self.assertEqual(len(app.table.get_children()), 250)

    def test_settings_session_rebuild_ignores_old_callback_and_disk_cache(self):
        old = self.app
        self.root.app = old
        old.cfg.update({"session_token": "old-token", "user_login": "old", "user_id": 41,
                        "user_department_id": 51})
        old.users = [{"id": 41}]
        stale = []
        old._after(10, lambda: stale.append("timer"))
        old._net_queue.put(("result", lambda: stale.append("network")))
        settings = {"session_token": "new-token", "user_login": "new", "user_role": "employee",
                    "server_url": "http://127.0.0.1:8000", "remember_login": False}
        with patch.object(client, "LoginSettingsDialog") as dialog, \
                patch.object(self.root, "wait_window"), \
                patch.object(client, "http_request", return_value=(401, {})), \
                patch.object(client, "load_cache", return_value=[{"id": "stale-private-task"}]) as cached:
            dialog.return_value.result = settings
            old._open_settings()
            new = self.root.app
            self.assertIsNot(old, new)
            self.assertTrue(old.closing)
            self.assertFalse(old._after_ids)
            self.assertEqual(new.tasks, [])
            self.assertEqual(new.users, [])
            self.assertIsNone(new.cfg.get("user_id"))
            self.assertIsNone(new.cfg.get("user_department_id"))
            cached.assert_not_called()
            self.assertEqual(new.cfg["user_login"], "new")
            time.sleep(.17)
            self.root.update()
            self.assertEqual(stale, [])
            new._replace_session()
            self.assertFalse(hasattr(self.root, "app"))
            self.assertFalse(new._after_ids)
            self.assertFalse(self.root.bind("<F10>"))
            self.assertTrue(self.root.bind("<Return>"))
            time.sleep(.17)
            self.root.update()
            self.assertEqual(stale, [])

    def test_delayed_change(self):
        app = self.app
        first = app.cards["0"][1].controls[0]
        other = app.cards["1"][1]
        gate = threading.Event()
        def delayed(*args, **kwargs):
            if not gate.wait(2):
                raise TimeoutError()
            return 200, {"done": True}
        with patch.object(client, "http_request", side_effect=delayed) as request:
            first.invoke()
            first.invoke()
            self.assertEqual(str(first["state"]), "disabled")
            self.assertFalse(app.tasks[0]["done"])
            self.root.after(20, gate.set)
            self.pump(lambda: not app.pending)
            self.assertEqual(request.call_count, 1)
        self.assertTrue(app.tasks[0]["done"])
        self.assertIs(app.cards["1"][1], other)

    def test_rejected_update_and_delete(self):
        app = self.app
        with patch.object(client, "http_request", return_value=(404, {"detail": "Нет задачи"})):
            check, more = app.cards["0"][1].controls
            for invoke in (check.invoke, lambda:app._delete_task("0")):
                invoke()
                self.pump(lambda: not app.pending)
                self.assertEqual(str(check["state"]), "normal")
                self.assertEqual(str(more["state"]), "normal")
            self.assertEqual(int(self.root.getvar(check["variable"])), 0)
            self.assertEqual(len(app.tasks), 30)
            self.assertEqual(client.messagebox.showwarning.call_count, 2)

    def test_tray_fallback_and_reopen(self):
        app = self.app
        with patch.object(self.root, "iconify") as minimize:
            app.hide_to_tray()
            minimize.assert_called_once()
        app.tray.ready.set()
        app.hide_to_tray()
        self.assertEqual(self.root.state(), "withdrawn")
        app.show_window()
        self.root.update()
        self.assertEqual(self.root.state(), "normal")

    def test_refresh(self):
        app = self.app
        app.tasks_scroll.canvas.yview_moveto(.4)
        before = app.tasks_scroll.canvas.yview()[0]
        app._sync_queue.put(("sync", {"tasks": []}))
        app._sync_queue.put(("sync", {"tasks": [dict(t, done=True) for t in app.tasks]}))
        self.pump(lambda: app._sync_queue.empty())
        self.root.update()
        self.assertAlmostEqual(app.tasks_scroll.canvas.yview()[0], before, delta=.02)
        self.assertEqual(len(app.cards), 30)
        for tab in (1, 0):
            app._switch_tab(tab)
            self.root.update()

    def test_table_updates_only_changed_rows(self):
        app = self.app
        app._toggle_mode()
        app.table.selection_set("5")
        with patch.object(app.table, "delete", wraps=app.table.delete) as delete, \
             patch.object(app.table, "insert", wraps=app.table.insert) as insert, \
             patch.object(app.table, "item", wraps=app.table.item) as item:
            changed = list(app.tasks)
            changed[0] = dict(changed[0], title="Новый заголовок")
            app._handle_sync_payload({"tasks": changed, "workflow": False})
            delete.assert_not_called()
            insert.assert_not_called()
            self.assertEqual(item.call_count, 1)
        self.assertEqual(app.table.selection(), ("5",))
        self.assertEqual(app.table.set("0", "title"), "Новый заголовок")
        app._fill_table(list(reversed(changed)))
        self.assertEqual(app.table.get_children()[0], "29")
        app._fill_table([])
        self.assertEqual(app.table.get_children(), ())

    def test_read_badge_refresh_does_not_mutate_snapshot(self):
        app = self.app
        task = dict(app.tasks[0], unread_count=1, questions=[{"id":"q"}])
        app._handle_sync_payload({"tasks":[task], "workflow":False})
        previous = app.cards["0"][1]
        app.cfg["session_token"] = ""
        app._mark_task_read("0")
        self.assertEqual(task["unread_count"], 1)
        self.assertEqual(app.tasks[0]["unread_count"], 0)
        self.assertIsNot(app.cards["0"][1], previous)
        self.assertFalse(previous.winfo_exists())

    def test_table(self):
        app = self.app
        app._toggle_mode()
        self.root.update()
        self.assertEqual(len(app.table.get_children()), 30)
        app.query.set("test 29")
        app._sort("title")
        self.assertEqual(app.table.get_children(), ("29",))
        app.table.selection_set("29")
        with patch.object(client, "http_request", return_value=(200, {"done":True})):
            app._row_action("toggle")
            self.pump(lambda: not app.pending)
        self.assertEqual(app.table.set("29", "status"), "Выполнено")
        app._toggle_mode()
        self.assertEqual(list(app.cards), ["29"])
        self.assertEqual(len(app.pages), 2)

    def test_manager(self):
        app=self.app
        tasks=[dict(t,date="2099-12-12") for t in app.tasks[:5]]
        tasks[0].update(in_progress=True,date="2001-12-01")
        tasks[1].update(in_progress=True)
        tasks[2].update(review=True)
        tasks[3].update(done=True)
        app._handle_sync_payload(dict(tasks=tasks,is_admin=True,workflow=True))
        self.assertEqual(app.section["text"], "Задачи отдела")
        for key,count in (("review",1),("progress",2),("overdue",1),("all",5)):
            self.assertEqual(str(app.stats[key]["text"]),str(count))
            app.stats[key].invoke()
            self.assertEqual(len(app.cards),count)
        app.nav[2].invoke()
        app.stats["review"].invoke()
        self.assertEqual(app.table.get_children(),("2",))
        app.nav[0].invoke()
        app._handle_sync_payload(dict(tasks=tasks,is_admin=False,workflow=True))
        self.assertEqual(app.section["text"],"Мои задачи")
        self.assertEqual(len(app.cards["1"][1].controls),2)
        self.assertFalse(app.stats)

    def test_alpha(self):
        app = self.app
        app.cfg.update(compact_alpha=17, wide_alpha=0, hover_alpha=3, away_alpha=48)
        app._apply_alpha()
        self.assertEqual(app._last_alpha, 17)
        app._toggle_mode()
        self.assertEqual(app._last_alpha, 0)
        app.cfg["dynamic"] = True
        with patch.object(self.root, "winfo_pointerxy", return_value=(-1000,-1000)):
            app._apply_alpha()
            self.assertEqual(app._last_alpha, 48)

    def test_menu_and_slider(self):
        app = self.app
        self.assertEqual(str(app.menu_btn.cget("menu")), str(app.menu))
        self.assertGreaterEqual(app.menu.index("end"), 6)
        if sys.platform != "win32":
            self.root.tk.call("tk::MbPost", str(app.menu_btn))
            self.root.update()
            self.assertTrue(app.menu.winfo_ismapped())
            self.root.tk.call("tk::MenuUnpost", str(app.menu))
        opened = []
        def dismiss():
            dlg = self.root.grab_current()
            if dlg and dlg is not self.root:
                opened.append(dlg.title())
                dlg.tk.call(dlg.protocol("WM_DELETE_WINDOW"))
        self.root.after(100, dismiss)
        app.menu.invoke(0)
        self.assertEqual(opened, ["Внешний вид"])
        app.slider.set(32)
        self.root.update()
        self.assertEqual(app.cfg["compact_alpha"], 32)
        self.assertEqual(app.alpha_value.cget("text"), "32%")
        self.assertAlmostEqual(float(self.root.attributes("-alpha")), .68, delta=.01)
        app._focus_search()
        self.root.update()
        self.assertTrue(app.search.winfo_ismapped())

    def test_system_theme_tracks_windows_without_changing_user_choice(self):
        app = self.app
        app.cfg.update(theme="system", density="spacious")
        with patch.object(client, "windows_theme", return_value="dark"):
            app._apply_theme()
            self.assertEqual(app.theme, "dark")
            self.assertEqual(app.density, "spacious")
        with patch.object(client, "windows_theme", return_value="light"):
            app._check_accent()
            self.assertEqual(app.theme, "light")
            self.assertEqual(app.cfg["theme"], "system")
            app._toggle_theme()
            app._check_accent()
            self.assertEqual(app.theme, "dark")
            self.assertEqual(app.cfg["theme"], "dark")

    def test_theme_and_density(self):
        app = self.app
        self.assertEqual(app.theme, "light")
        self.assertEqual(app.density, "comfortable")
        app._toggle_theme()
        self.root.update()
        self.assertEqual(app.theme, "dark")
        self.assertEqual(app.cfg["theme"], "dark")
        self.assertEqual(app.root.cget("bg"), client.THEMES["dark"]["bg"])
        app.cfg["density"] = "compact"
        app._apply_theme()
        app._switch_tab(1)
        self.root.update()
        self.assertEqual(app.density, "compact")
        self.assertEqual(app.cal_scroll.inner.cget("bg"), client.THEMES["dark"]["surface"])
        add_dlg = client.AddTaskDialog(self.root, app.selected_date, "Иванов", ["План"], theme="dark")
        self.root.update()
        self.assertEqual(add_dlg.cget("bg"), client.THEMES["dark"]["surface"])
        add_dlg.destroy()
        q_dlg = client.TaskQuestionsDialog(self.root, app.tasks[0], "Иванов", lambda *_: None, theme="dark")
        self.root.update()
        self.assertEqual(q_dlg.cget("bg"), client.THEMES["dark"]["surface"])
        q_dlg.destroy()
        app._toggle_theme()
        self.root.update()
        self.assertEqual(app.theme, "light")

    def test_theme_transition_updates_live_dialogs_and_controls(self):
        app = self.app
        light, dark = client.THEMES["light"], client.THEMES["dark"]
        task = dict(app.tasks[0], completion_ref="", attachments=[{"id": "a", "original_name": "Документ.pdf", "size_bytes": 100}],
                    questions=[{"author": "Иванов", "text": "Тест", "created_at": "12:00"}])
        dlg = client.TaskQuestionsDialog(self.root, task, "Иванов", lambda *_: None,
                                         theme="light", accent=app.accent, accent_ink=app.ink,
                                         on_download=lambda *_: None)
        app.open_q_dialog = dlg
        dlg.msg_var.set("Набросок сообщения")
        dlg.ref_var.set("Неотправленный реквизит")
        dlg.start_cooldown(3)
        # Keep disabled/cooldown state but avoid a live timer in teardown.
        dlg.after_cancel(dlg._cooldown_job)
        dlg._cooldown_job = None
        self.root.update()
        app._toggle_theme()
        self.root.update()
        self.assertEqual(dlg.theme, "dark")
        self.assertIs(dlg.pal, dark)
        self.assertEqual(dlg.cget("bg"), dark["surface"])
        self.assertEqual(dlg.entry.cget("bg"), dark["surface_alt"])
        self.assertEqual(dlg.ref_entry.cget("fg"), dark["ink"])
        self.assertEqual(dlg.msg_var.get(), "Набросок сообщения")
        self.assertEqual(dlg.ref_var.get(), "Неотправленный реквизит")
        self.assertEqual(dlg.send_btn.cget("state"), "disabled")
        self.assertEqual(str(app.menu.cget("bg")), dark["surface"])
        self.assertEqual(str(app.filters.cget("fg")), dark["ink"])
        app.cfg["custom_color"] = "#D9A441"
        app._paint_accent()
        self.assertEqual(app.accent, "#D9A441")
        self.assertEqual(dlg.send_btn.cget("bg"), "#D9A441")
        self.assertGreaterEqual(client.contrast_ratio(dlg.send_btn.cget("fg"), dlg.send_btn.cget("bg")), 4.5)
        app._toggle_theme()
        self.root.update()
        self.assertEqual(dlg.theme, "light")
        self.assertEqual(dlg.entry.cget("bg"), light["surface_alt"])
        self.assertEqual(dlg.msg_var.get(), "Набросок сообщения")
        if dlg._cooldown_job is not None:
            dlg.after_cancel(dlg._cooldown_job)
        dlg.destroy()

        # Login/settings and readonly Combobox/drop-down must follow the actual app theme.
        app._toggle_theme()
        settings = client.LoginSettingsDialog(self.root, app.cfg)
        self.root.update()
        self.assertEqual(settings.cget("bg"), dark["surface"])
        form = settings.winfo_children()[0]
        login_entry = form.grid_slaves(row=1, column=1)[0]
        self.assertEqual(login_entry.cget("bg"), dark["surface_alt"])
        self.assertEqual(login_entry.cget("fg"), dark["ink"])
        app._toggle_theme()
        self.assertEqual(settings.cget("bg"), light["surface"])
        self.assertEqual(login_entry.cget("bg"), light["surface_alt"])
        settings.destroy()

        add = client.AddTaskDialog(self.root, app.selected_date, "Иванов", ["План"],
                                   theme="light", accent=app.accent, accent_ink=app.ink)
        add.title_var.set("Новая задача")
        self.root.update()
        app._toggle_theme()
        self.root.update()
        self.assertEqual(add.cget("bg"), dark["surface"])
        self.assertEqual(add.title_var.get(), "Новая задача")
        style = client.ttk.Style(self.root)
        self.assertEqual(style.lookup("TCombobox", "fieldbackground", ("readonly",)), dark["surface_alt"])
        self.assertEqual(style.lookup("TCombobox", "foreground", ("readonly",)), dark["ink"])
        combos = [w for w in add.winfo_children()[0].winfo_children() if isinstance(w, client.ttk.Combobox)]
        self.assertTrue(combos)
        popup = combos[0].tk.call("ttk::combobox::PopdownWindow", str(combos[0]))
        self.assertEqual(combos[0].tk.call(popup + ".f.l", "cget", "-background"), dark["surface"])
        add.destroy()
        app._toggle_theme()
        self.assertEqual(style.lookup("TCombobox", "fieldbackground", ("readonly",)), light["surface_alt"])

    def test_appearance_changes_its_own_theme_and_cancel_restores(self):
        app = self.app
        seen = []
        def descend(widget):
            yield widget
            for child in widget.winfo_children():
                yield from descend(child)
        def preview():
            win = self.root.grab_current()
            try:
                dark_radio = next(w for w in descend(win) if isinstance(w, client.tk.Radiobutton)
                                  and w.cget("text") == "Тёмная")
                dark_radio.invoke()
                seen.append((win.cget("bg"), app.theme))
            finally:
                win.tk.call(win.protocol("WM_DELETE_WINDOW"))
        self.root.after(100, preview)
        app._appearance()
        self.assertEqual(seen, [(client.THEMES["dark"]["surface"], "dark")])
        self.assertEqual(app.theme, "light")

    def test_auxiliary_dialogs_use_dark_palette(self):
        app = self.app
        app._toggle_theme()
        p = client.THEMES["dark"]
        app.user_role = "admin"
        app.is_admin = True
        app.users = [{"id": 2, "login": "test", "full_name": "Тест", "is_active": True}]
        app.departments = [{"id": 1, "name": "Отдел"}]
        task = dict(app.tasks[0], id="synthetic", title="Тестовая задача")
        app._bind_assignee(task)
        win = next(w for w in self.root.winfo_children() if isinstance(w, client.tk.Toplevel))
        self.assertEqual(win.cget("bg"), p["surface"])
        win.destroy()
        app._request_reschedule(task)
        win = next(w for w in self.root.winfo_children() if isinstance(w, client.tk.Toplevel))
        self.assertEqual(win.cget("bg"), p["surface"])
        entries = [w for w in win.winfo_children()[0].winfo_children() if isinstance(w, client.tk.Entry)]
        self.assertTrue(entries)
        self.assertEqual(entries[0].cget("bg"), p["surface_alt"])
        win.destroy()
        with patch.object(client, "http_request", return_value=(200, [task])):
            app._open_archive_dialog()
            self.pump(lambda: any(isinstance(w, client.tk.Toplevel) and w.title() == "Архив задач"
                                  for w in self.root.winfo_children()))
        win = next(w for w in self.root.winfo_children() if isinstance(w, client.tk.Toplevel))
        self.assertEqual(win.cget("bg"), p["surface"])
        app._toggle_theme()
        self.assertEqual(win.cget("bg"), client.THEMES["light"]["surface"])
        win.destroy()
        with patch.object(client, "http_request", return_value=(200, [{"action":"created","note":"Тест"}])):
            app._open_task_history(task, self.root)
            self.pump(lambda: any(isinstance(w, client.tk.Toplevel) and w.title() == "История переходов"
                                  for w in self.root.winfo_children()))
        win = next(w for w in self.root.winfo_children() if isinstance(w, client.tk.Toplevel))
        app._toggle_theme()
        self.assertEqual(win.cget("bg"), p["surface"])
        win.destroy()

    def test_notifications_and_deadline_reminders(self):
        app = self.app
        sent = []
        app.tray.notify = lambda title, text: sent.append((title, text))
        app.cfg["notifications_enabled"] = True
        app.cfg["notification_sound"] = False

        app._notify_event({"event": {"kind": "task_assigned", "title": "Отчёт", "date": "2026-12-25", "author": "Начальник"}})
        app._notify_event({"event": {"kind": "task_returned", "title": "Отчёт", "reason": "Дополнить", "author": "Начальник"}})
        app._notify_event({"event": {"kind": "task_approved", "title": "Отчёт", "author": "Руководитель"}})
        app._notify_event({"event": {"kind": "reschedule_approved", "title": "Отчёт", "new_date": "28.12.2026", "author": "Начальник"}})
        self.assertEqual(len(sent), 4)
        self.assertEqual(sent[0][0], "Новое поручение")
        self.assertIn("Дополнить", sent[1][1])
        self.assertEqual(sent[2][0], "Задача принята")
        self.assertIn("28.12.2026", sent[3][1])

        # Disabled notifications suppress delivery
        app.cfg["notifications_enabled"] = False
        app._notify_event({"event": {"kind": "task_assigned", "title": "Тишина", "author": "Начальник"}})
        self.assertEqual(len(sent), 4)

        # Deadline reminder fires once per day per task (no spam)
        app.cfg["notifications_enabled"] = True
        app._reminded_keys.clear()
        today = client.datetime.date.today()
        app.tasks = [
            {"id": "d1", "title": "Срочная", "date": today.isoformat(), "done": False, "archived": False, "review": False},
            {"id": "d2", "title": "Старая", "date": (today - client.datetime.timedelta(days=2)).isoformat(), "done": False, "archived": False, "review": False},
        ]
        app._check_deadline_reminders()
        self.assertEqual(len(sent), 5)
        self.assertEqual(sent[-1][0], "Напоминание о сроках")
        self.assertIn("Просрочено: 1", sent[-1][1])
        self.assertIn("Сегодня: 1", sent[-1][1])
        # Second call on the same day must not repeat
        app._check_deadline_reminders()
        self.assertEqual(len(sent), 5)

    def test_questions_dialog_fixed_and_pinned_composer(self):
        heavy_task = {
            "id": "q1",
            "title": "Большая задача с вложениями и перепиской",
            "assignee": "Иванов И.И.",
            "date": "2027-01-20",
            "done": False,
            "review": False,
            "in_progress": True,
            "completion_ref": "",
            "attachments": [
                {"id": f"a{i}", "original_name": f"Очень_длинное_название_документа_отчёта_{i}.docx", "size_bytes": 102400}
                for i in range(5)
            ],
            "questions": [
                {"id": f"m{i}", "author": "Иванов И.И.", "text": f"Сообщение номер {i} с длинным текстом для проверки прокрутки.", "created_at": "21.12.2026 10:00", "is_admin": (i % 2 == 0)}
                for i in range(15)
            ],
        }
        dlg = client.TaskQuestionsDialog(
            self.root,
            heavy_task,
            "Иванов И.И.",
            lambda *_: None,
            on_upload=lambda *_: None,
            on_download=lambda *_: None,
            on_delete_att=lambda *_: None,
            on_submit_ref=lambda *_: None,
            theme="dark",
        )
        self.root.update()
        self.assertEqual(dlg.minsize(), (560, 680))
        self.assertEqual(dlg.maxsize(), (560, 680))
        self.assertEqual(dlg.submit_ref_btn.cget("text"), "Отправить")
        # Bottom composer bar and send button must stay inside visible dialog height
        dlg_h = dlg.winfo_height()
        bot_y = dlg.bottom_bar.winfo_y()
        bot_h = dlg.bottom_bar.winfo_height()
        self.assertGreater(bot_h, 20)
        self.assertLessEqual(bot_y + bot_h, dlg_h + 2)
        dlg.start_cooldown(3.0)
        self.assertTrue(dlg.is_in_cooldown())
        self.assertEqual(str(dlg.send_btn.cget("state")), "disabled")
        dlg.destroy()

    def test_unread_widgets_and_submit_ref_send_button(self):
        app = self.app
        tasks = [
            {"id": "u1", "title": "Задача с новыми", "assignee": "Иванов", "date": "2027-01-20", "done": False, "review": False, "in_progress": True, "questions": [{"id": "m1", "text": "Hi"}], "unread_count": 2},
            {"id": "u2", "title": "Обычная задача", "assignee": "Петров", "date": "2027-01-21", "done": False, "review": False, "in_progress": False, "questions": [], "unread_count": 0},
        ]
        app._handle_sync_payload({"tasks": tasks, "is_admin": True, "workflow": True})
        self.root.update()
        self.assertIsNotNone(getattr(app, "unread_banner", None))
        self.assertIn("2", app.unread_banner.cget("text"))
        app._apply_filter("status", "unread")
        self.root.update()
        self.assertEqual(list(app.cards.keys()), ["u1"])

        # Verify _prompt_completion_ref primary button label is "Отправить"
        app._prompt_completion_ref(tasks[0], lambda _v: None)
        self.root.update()
        ref_win = next(w for w in self.root.winfo_children() if isinstance(w, client.tk.Toplevel) and w.title() == "Реквизит выполнения")
        btn_texts = []
        def walk(w):
            for ch in w.winfo_children():
                if isinstance(ch, client.tk.Button):
                    btn_texts.append(ch.cget("text"))
                walk(ch)
        walk(ref_win)
        ref_win.destroy()
        self.assertIn("Отправить", btn_texts)

    def test_safe_word_import_dialog_buttons(self):
        self.app._open_word_import_dialog("plan_dec_2026.docx")
        self.root.update()
        dlg = next(w for w in self.root.winfo_children() if isinstance(w, client.tk.Toplevel) and "Импорт плана" in w.title())
        labels = []
        def collect(w):
            for ch in w.winfo_children():
                if isinstance(ch, client.tk.Button):
                    labels.append(ch.cget("text"))
                collect(ch)
        collect(dlg)
        dlg.destroy()
        self.assertIn("Добавить поручения", labels)
        self.assertIn("Обновить план (предпросмотр)…", labels)
        self.assertIn("Отмена", labels)


class ClientUnitSafetyTest(unittest.TestCase):
    def test_custom_accent_contrast_preserves_fill_and_legibility(self):
        for color in ("#2563EB", "#808080", "#D9A441", "#FFFFFF", "#000000", "#5F8DA0", "#F8B4D9"):
            with self.subTest(color=color):
                self.assertEqual(client.system_color({"custom_color": color}), color)
                self.assertGreaterEqual(client.contrast_ratio(color, client.contrast(color)), 4.5)
                for p in client.THEMES.values():
                    foreground = client.readable_accent(color, p["surface"])
                    self.assertGreaterEqual(client.contrast_ratio(foreground, p["surface"]), 4.5)

    def test_config_recovers_invalid_json_and_saves_atomically_without_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "widget_config.json")
            with patch.object(client, "CONFIG_FILE", path):
                for invalid in (b"[]", b"42", b"{bad json", b"\xff"):
                    with open(path, "wb") as file:
                        file.write(invalid)
                    self.assertEqual(client.load_config(), client.DEFAULT_CONFIG)
                cfg = dict(client.DEFAULT_CONFIG, user_login="test-user", session_token="test-token")
                client.save_config(cfg)
                with open(path, "rb") as file:
                    before = file.read()
                self.assertNotIn(b"test-token", before)
                self.assertEqual(json.loads(before)["user_login"], "test-user")
                with patch.object(client.os, "replace", side_effect=OSError("test")):
                    client.save_config(dict(cfg, user_login="different"))
                with open(path, "rb") as file:
                    self.assertEqual(file.read(), before)
                self.assertFalse(os.path.exists(path + ".tmp"))
                with open(path, "w", encoding="utf-8") as file:
                    json.dump({"user_login": "old", "session_token": "legacy"}, file)
                self.assertEqual(client.load_config()["session_token"], "")
                with open(path, "r", encoding="utf-8") as file:
                    self.assertNotIn("session_token", json.load(file))

    def test_cache_generation_blocks_stale_user_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_file = os.path.join(tmp, "tasks_cache.json")
            with patch.object(client, "CACHE_FILE", cache_file):
                old_gen = client.bump_cache_session_generation()
                self.assertTrue(client.save_cache([{"id": "u-old"}], expected_gen=old_gen))
                # User logs out / switches account -> generation advances and clears cache
                new_gen = client.bump_cache_session_generation()
                self.assertGreater(new_gen, old_gen)
                self.assertTrue(client.save_cache([], expected_gen=new_gen))
                # Late write from previous session generation MUST be rejected
                self.assertFalse(client.save_cache([{"id": "leaked-from-old-user"}], expected_gen=old_gen))
                client.save_cache_async([{"id": "leaked-async"}], expected_gen=old_gen)
                time.sleep(0.06)
                with open(cache_file, "r", encoding="utf-8") as f:
                    self.assertEqual(json.load(f), [])

    def test_streaming_download_preserves_previous_backup_on_truncation(self):
        class TruncatedHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path == "/truncated":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header("Content-Length", "1000")
                    self.end_headers()
                    self.wfile.write(b"PARTIAL_DATA" * 10)
                else:
                    payload = b"VALID_FULL_ARCHIVE_PAYLOAD" * 20
                    self.send_response(200)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)

        srv = HTTPServer(("127.0.0.1", 0), TruncatedHandler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = f"http://127.0.0.1:{srv.server_address[1]}"

        with tempfile.TemporaryDirectory() as tmp:
            dst = os.path.join(tmp, "backup.zip")
            with open(dst, "wb") as f:
                f.write(b"PREVIOUS_VERIFIED_BACKUP")

            st_bad, err_bad = client.http_download_to_file(base + "/truncated", {}, dst, timeout=5)
            self.assertIsNone(st_bad)
            self.assertIn("Обрыв передачи", err_bad)
            self.assertFalse(os.path.exists(dst + ".part"))
            with open(dst, "rb") as f:
                self.assertEqual(f.read(), b"PREVIOUS_VERIFIED_BACKUP")

            st_ok, err_ok = client.http_download_to_file(base + "/complete", {}, dst, timeout=5)
            self.assertEqual(st_ok, 200)
            self.assertEqual(err_ok, "")
            self.assertFalse(os.path.exists(dst + ".part"))
            with open(dst, "rb") as f:
                self.assertEqual(f.read(), b"VALID_FULL_ARCHIVE_PAYLOAD" * 20)
