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
                        assert not app.s_savepw.get() and not app.f_savepw.get()
                        print(f'Tk state registered={registered}: initialization, layout, mode, detail, search, async error PASS')
                    finally:
                        app.destroy()
        finally:
            os.chdir(ROOT)


if __name__ == '__main__':
    main()
