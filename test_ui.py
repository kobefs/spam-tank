"""Real Tk regression tests, isolated from user data; no network allowed."""
import ast
import json
import os
from pathlib import Path
import shutil
import socket
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent


def check_password_saving(mod, app):
    def widgets(parent):
        for child in parent.winfo_children():
            yield child
            yield from widgets(child)

    def no_opt_in():
        assert not any(w.winfo_class() == 'TCheckbutton' and '保存' in w.cget('text')
                       for w in widgets(app))

    def saved(account, password):
        filename = mod.credential_file(account['id'])
        assert mod.load_password(file_name=filename) == password
        assert password not in Path(filename).read_text(encoding='utf-8')
        assert mod.load_account_password(account) == password

    no_opt_in()
    app.accounts = []
    mod.save_accounts([])
    app.s_host.set('localhost')
    app.s_addr.set('dummy@example.invalid')
    app.s_pw.set('setup-secret-010')
    with patch.object(mod, 'check_once', return_value=(0, 0)):
        app.setup_and_receive()
        deadline = time.monotonic() + 5
        def wait_for_account():
            if app.accounts or time.monotonic() >= deadline:
                app.quit()
            else:
                app.after(10, wait_for_account)
        app.after(10, wait_for_account)
        app.mainloop()
    assert '●接続OK' in app.connection_status.get()
    assert len(app.accounts) == 1
    account = app.accounts[0]
    saved(account, 'setup-secret-010')

    app.open_fix_dialog(account, on_success=lambda: None)
    dialog = next(w for w in app.winfo_children() if w.winfo_class() == 'Toplevel')
    no_opt_in()
    entries = [w for w in widgets(dialog) if w.winfo_class() == 'TEntry']
    password_entry = next(w for w in entries if w.cget('show'))
    assert password_entry.get() == 'setup-secret-010'
    password_entry.delete(0, 'end')
    password_entry.insert(0, 'fixed-secret-010')
    button = next(w for w in widgets(dialog)
                  if w.winfo_class() == 'TButton' and '保存する' in w.cget('text'))
    with patch.object(app, '_test_login'):
        button.invoke()
    saved(account, 'fixed-secret-010')

    app.new_account()
    app.f_host.set('localhost')
    app.f_user.set('expert@example.invalid')
    app.f_pw.set('expert-secret-010')
    with patch('poplib.POP3_SSL'):
        app.test_and_save_account()
    saved(app.accounts[-1], 'expert-secret-010')
    app.session_passwords.clear()
    app.acc_list.selection_clear(0, 'end')
    app.acc_list.selection_set(len(app.accounts) - 1)
    app._on_account_select()
    assert app.f_pw.get() == 'expert-secret-010'
    app.update()
    print('Password saving: setup, fix, expert, DPAPI, saved-password loading, no opt-in UI PASS')



def check_connection_history_poll(mod, app):
    def pump_until(done):
        deadline = time.monotonic() + 5
        def tick():
            if done() or time.monotonic() >= deadline:
                app.quit()
            else:
                app.after(10, tick)
        app.after(10, tick)
        app.mainloop()
        assert done(), "Worker did not complete"
        app.update()

    account = {'id': 'poll-dummy', 'name': 'Poll Dummy', 'host': 'localhost',
               'port': 995, 'username': 'dummy@example.invalid', 'use_ssl': True}
    cfgs = [(account, mod.account_config(account, 'dummy'))]
    with patch.object(app, '_configs', return_value=cfgs), patch.object(mod, 'MAX_CYCLES', 1):
        # Skip the interval without changing the production timing/safety limits.
        with patch.object(mod.threading.Event, 'wait', return_value=False), \
             patch.object(mod, 'check_once', return_value=(2, 0)), \
             patch.object(app, '_offer_fix') as offer:
            app.start_poll()
            pump_until(lambda: not app.worker.is_alive())
            assert '●接続OK Poll Dummy' in app.connection_status.get()
            assert 'に確認)' in app.connection_status.get()
            offer.assert_not_called()
        # Three consecutive errors must stop without a modal or repair prompt.
        with patch.object(mod, 'MAX_CYCLES', 5), \
             patch.object(mod.threading.Event, 'wait', return_value=False), \
             patch.object(mod, 'check_once', side_effect=RuntimeError('poll simulated failure')), \
             patch.object(app, '_offer_fix') as offer, \
             patch.object(mod.messagebox, 'showinfo') as info, \
             patch.object(mod.messagebox, 'showerror') as error, \
             patch.object(mod.messagebox, 'askyesno') as ask:
            app.start_poll()
            pump_until(lambda: not app.worker.is_alive())
            assert '●接続エラー Poll Dummy' in app.connection_status.get()
            offer.assert_not_called(); info.assert_not_called()
            error.assert_not_called(); ask.assert_not_called()
            assert '連続エラーのため自動受信を停止' in Path('spam_tank.log').read_text(encoding='utf-8')
        with patch.object(mod, 'check_once', side_effect=RuntimeError('manual simulated failure')), \
             patch.object(app, '_offer_fix') as offer:
            app.run_once()
            pump_until(lambda: offer.called)
            offer.assert_called_once_with(account)

    # A single file is the source, including entries from before this window opened.
    app.log('history regression marker')
    app.update()
    app.open_history()
    dialog = next(w for w in app.winfo_children()
                  if w.winfo_class() == 'Toplevel' and w.title() == '履歴（情報ログ）')
    view = next(w for w in dialog.winfo_children() if w.winfo_class() == 'Text')
    assert view.cget('state') == 'disabled'
    assert view.get('1.0', 'end-1c') == Path('spam_tank.log').read_text(encoding='utf-8')
    app.log('history refresh marker'); app.update()
    next(w for w in dialog.winfo_children() if w.winfo_class() == 'TButton').invoke()
    assert view.get('1.0', 'end-1c') == Path('spam_tank.log').read_text(encoding='utf-8')
    dialog.destroy()
    print('Connection state, shared read-only history, automatic errors/stop without dialogs, manual repair PASS')


def main():
    tree = ast.parse((ROOT / 'spam_tank.py').read_text(encoding='utf-8'))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'App')
    attrs = [n for n in ast.walk(cls) if isinstance(n, ast.Attribute)
             and isinstance(n.value, ast.Name) and n.value.id == 'self']
    assigned = {n.attr for n in attrs if isinstance(n.ctx, ast.Store)}
    methods = {n.name for n in cls.body if isinstance(n, ast.FunctionDef)}
    import tkinter as tk
    missing = {n.attr for n in attrs if isinstance(n.ctx, ast.Load)} - assigned - methods - set(dir(tk.Tk))
    assert not missing, missing
    print(f'Attribute audit: {len(assigned)} attributes, {len(methods)} methods; unresolved=0')
    with tempfile.TemporaryDirectory(prefix='spam-tank-ui-') as folder:
        for path in ROOT.glob('*.py'):
            shutil.copy2(path, folder)
        import importlib.util
        spec = importlib.util.spec_from_file_location('isolated_ui', Path(folder) / 'spam_tank.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        try:
            with patch.object(socket.socket, 'connect', side_effect=AssertionError('Network forbidden')):
                for registered in (False, True):
                    Path('spam_tank.db').unlink(missing_ok=True)
                    accounts = [{'id': 'dummy', 'name': 'Dummy', 'host': 'localhost', 'port': 995,
                                 'username': 'dummy@example.invalid', 'use_ssl': True, 'delete_from_server': False}] if registered else []
                    mod.save_accounts(accounts)
                    app = mod.App()
                    errors = []
                    app.report_callback_exception = lambda *args: errors.append(args)
                    try:
                        app.update()
                        for widget in app.simple_frame.pack_slaves():
                            assert widget.winfo_y() + widget.winfo_height() <= app.simple_frame.winfo_height()
                        assert bool(app.setup_frame.winfo_ismapped()) == (not registered)
                        assert bool(app.r1_frame.winfo_ismapped()) == registered
                        for accs in (accounts or [{'id': 'dummy', 'name': 'Dummy'}], [], accounts):
                            app.accounts = accs
                            app._refresh_accounts_ui()
                            app.update()
                            children = app.simple_frame.pack_slaves()
                            shown = app.r1_frame if accs else app.setup_frame
                            assert children.index(shown) < children.index(app.r2_frame)
                        for mode in ('expert', 'simple'):
                            app.mode.set(mode); app._apply_mode(); app.update()
                            assert mod.load_settings()['ui_mode'] == mode
                        app.run_demo(); app.update()
                        assert len(app.tree.get_children()) == 3
                        app.tree.selection_set(app.tree.get_children()[0]); app.show_detail()
                        assert app.detail.get('1.0', 'end').strip()
                        app.query.set('no-match-test'); app.refresh(); app.update()
                        assert not app.tree.get_children()
                        assert app.empty_label.winfo_ismapped()
                        app.clear_search(); app.update()
                        assert not app.empty_label.winfo_ismapped()
                        app.s_host.set('localhost'); app.s_addr.set('dummy@example.invalid'); app.s_pw.set('dummy')
                        with patch.object(mod, 'check_once', side_effect=RuntimeError('simulated failure')):
                            app.setup_and_receive()
                            app.after(1200, app.quit)
                            app.mainloop()
                        assert not errors, errors
                        assert 'simulated failure' in Path('spam_tank.log').read_text(encoding='utf-8')
                        assert '●接続エラー' in app.connection_status.get()
                        check_connection_history_poll(mod, app)
                        if not registered:
                            check_password_saving(mod, app)
                        print(f'Tk state registered={registered}: initialization, layout, mode, detail, search, async error PASS')
                    finally:
                        app.destroy()
        finally:
            os.chdir(ROOT)


if __name__ == '__main__':
    main()
