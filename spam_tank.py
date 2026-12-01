# -*- coding: utf-8 -*-
"""
迷惑メールタンク - UI (Tkinter)
設計原則 (SPEC.md の UIの原則):
  使う人の流れ ①受信する → ②タンクを確認 → ③迷惑は捨てる / 誤判定は解除する
  簡単モード(既定) と エキスパートモード。直ちに要らないものはメニューとエキスパート側へ。
  エラー表示・ログは最初から実装する。複数アカウント対応。
実行: python spam_tank.py / 無人実行: SpamTank.exe --auto-once
"""
import datetime
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import os as _os
import sys as _sys
BASE_DIR = _os.path.dirname(_sys.executable) if getattr(_sys, "frozen", False) else _os.path.dirname(_os.path.abspath(__file__))
_os.chdir(BASE_DIR)

from accounts_store import credential_file, load_accounts, new_id, save_accounts
from credential_store import forget_password, load_password, save_password, saved_exists
from demo_data import DEMO_MESSAGES
from settings_store import load_settings, save_settings
from tank_engine import PopConfig, Tank, check_once, judge
from task_register import register_task, task_exists, unregister_task

STOP_FILE = "STOP_TANK"
MAX_CYCLES = 100
MAX_ERRORS = 3

def account_config(a, password):
    return PopConfig(host=a.get("host", ""), port=int(a.get("port") or 995),
                     use_ssl=bool(a.get("use_ssl", True)), username=a.get("username", ""),
                     password=password, delete_from_server=bool(a.get("delete_from_server")))

def load_account_password(a):
    try:
        return load_password(file_name=credential_file(a["id"]))
    except Exception:
        return ""

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        try:
            self.iconbitmap(_os.path.join(BASE_DIR, "spam_tank.ico"))
        except Exception:
            pass
        self.title("迷惑メールタンク")
        self.geometry("980x640")
        self.tank = Tank()
        self.stop_flag = threading.Event()
        self.worker = None
        self.accounts = load_accounts()
        self.session_passwords = {}
        self.editing_id = None
        ui = load_settings()
        self.mode = tk.StringVar(value=ui.get("ui_mode") or "simple")
        self.interval_min = tk.IntVar(value=int(ui.get("interval_min") or 10))
        self.status = tk.StringVar(value="「受信する」を押すと、怪しいメールだけがタンクに分かれます。")
        self.connection_status = tk.StringVar(value="●未確認")
        self.tank_count = tk.StringVar(value="")
        self.last_check = tk.StringVar(value=ui.get("last_check") or "最終受信: まだ")
        self.recv_stats = tk.StringVar(value=ui.get("recv_stats") or "")
        self._build_menu()
        self._build_simple()
        self._build_expert()
        self._apply_mode()
        self._refresh_accounts_ui()
        self.refresh()
        self.after(60_000, self._purge_timer)

    # ---------- メニュー: 直ちに要らないものはここへ ----------
    def _build_menu(self):
        menubar = tk.Menu(self)
        m_mode = tk.Menu(menubar, tearoff=0)
        m_mode.add_radiobutton(label="簡単モード", variable=self.mode, value="simple", command=self._apply_mode)
        m_mode.add_radiobutton(label="エキスパートモード", variable=self.mode, value="expert", command=self._apply_mode)
        menubar.add_cascade(label="表示", menu=m_mode)
        m_tools = tk.Menu(menubar, tearoff=0)
        m_tools.add_command(label="ログファイルを開く", command=self.open_log_file)
        m_tools.add_command(label="デモで試す", command=self.run_demo)
        m_tools.add_separator()
        m_tools.add_command(label="バージョン情報", command=lambda: messagebox.showinfo(
            "迷惑メールタンク", "迷惑メールタンク v0.9\nソース公開: https://github.com/kobefs/spam-tank"))
        menubar.add_cascade(label="ツール", menu=m_tools)
        self.config(menu=menubar)

    def _apply_mode(self):
        if self.mode.get() == "expert":
            self.simple_frame.pack_forget()
            self.expert_frame.pack(fill="both", expand=True)
        else:
            self.expert_frame.pack_forget()
            self.simple_frame.pack(fill="both", expand=True)
        try:
            save_settings({**load_settings(), "ui_mode": self.mode.get(),
                           "interval_min": int(self.interval_min.get())})
        except Exception:
            pass

    # ---------- 簡単モード: 流れだけ ----------
    def _build_simple(self):
        f = ttk.Frame(self)
        self.simple_frame = f
        head = ttk.Frame(f); head.pack(fill="x", padx=10, pady=6)
        ttk.Label(head, text="迷惑メールタンク", font=("", 14, "bold")).pack(side="left")
        ttk.Label(head, textvariable=self.tank_count, font=("", 11)).pack(side="left", padx=12)
        ttk.Button(head, text="履歴", command=self.open_history).pack(side="right", padx=4)
        ttk.Label(head, textvariable=self.recv_stats).pack(side="right", padx=8)
        ttk.Label(head, textvariable=self.last_check).pack(side="right")

        # 初回設定: アカウントが無い時だけ出る。サーバ・メールアドレス・パスワード・ポートの4つだけ
        sf = ttk.LabelFrame(f, text="はじめの設定（この4つだけで受信できます）")
        self.setup_frame = sf
        sf.pack(fill="x", padx=10, pady=4)
        _f = self._account_fields(sf)
        self.s_host, self.s_addr, self.s_pw, self.s_port = _f["host"], _f["addr"], _f["pw"], _f["port"]
        ttk.Button(sf, text="▶ 受信テストして登録する", command=self.setup_and_receive).grid(
            row=4, column=1, sticky="w", pady=6)
        ttk.Label(sf, text="まず実際に受信できるか試します。成功した時だけ登録されるので、間違えたまま登録されません").grid(
            row=6, column=1, sticky="w", pady=2)
        ttk.Label(sf, text="パスワードは暗号化して保存します").grid(
            row=5, column=1, sticky="w", pady=2)

        r1 = ttk.LabelFrame(f, text="① 受信する")
        self.r1_frame = r1
        r1.pack(fill="x", padx=10, pady=4)
        row = ttk.Frame(r1); row.pack(fill="x", padx=6, pady=6)
        ttk.Label(row, text="アカウント:").pack(side="left")
        self.account_choice = tk.StringVar()
        self.account_combo = ttk.Combobox(row, textvariable=self.account_choice, width=22, state="readonly")
        self.account_combo.pack(side="left", padx=4)
        ttk.Button(row, text="▶ 受信する", command=self.run_once).pack(side="left", padx=8)
        ttk.Button(row, text="⚙ 設定を直す", command=self.open_fix_dialog).pack(side="left", padx=2)
        ttk.Button(row, text="自動受信をはじめる", command=self.start_poll).pack(side="left", padx=2)
        ttk.Button(row, text="とめる", command=self.stop_poll).pack(side="left", padx=2)
        ttk.Label(row, text="アカウントの追加は「表示 → エキスパートモード」にあります").pack(side="left", padx=10)

        ttk.Label(r1, textvariable=self.connection_status).pack(fill="x", padx=6, pady=(0, 4))

        r2 = ttk.LabelFrame(f, text="② タンクに入ったメールを確認する")
        self.r2_frame = r2
        r2.pack(fill="both", expand=True, padx=10, pady=4)
        sbar = ttk.Frame(r2); sbar.pack(fill="x", padx=6, pady=4)
        ttk.Label(sbar, text="探す:").pack(side="left")
        self.query = tk.StringVar()
        ttk.Entry(sbar, textvariable=self.query, width=28).pack(side="left", padx=4)
        ttk.Button(sbar, text="検索", command=self.refresh).pack(side="left", padx=2)
        ttk.Button(sbar, text="全表示", command=self.clear_search).pack(side="left", padx=2)
        paned = ttk.PanedWindow(r2, orient="vertical"); paned.pack(fill="both", expand=True, padx=6, pady=2)
        self.mail_paned = paned
        top = ttk.Frame(paned); paned.add(top, weight=3)
        self.tree = ttk.Treeview(top, columns=("date", "score", "sender", "subject", "reasons"),
                                 show="headings", height=8, selectmode="extended")
        for col, w, label in [("date", 120, "受信日時"), ("score", 60, "怪しさ"), ("sender", 170, "差出人"),
                              ("subject", 220, "件名"), ("reasons", 330, "タンクに入った理由")]:
            self.tree.heading(col, text=label); self.tree.column(col, width=w)
        self.tree.pack(fill="both", expand=True)
        self.empty_label = ttk.Label(r2, text="タンクは空です。①で受信すると、怪しいメールがここに入ります。",
                                     foreground="#2e7d32")
        self.tree.bind("<<TreeviewSelect>>", self.show_detail)
        bottom = ttk.Frame(paned); paned.add(bottom, weight=2)
        self.detail_head = tk.StringVar(value="メールを選ぶと、ここに中身を表示します。")
        ttk.Label(bottom, textvariable=self.detail_head, font=("", 10, "bold")).pack(fill="x", padx=4, pady=2)
        self.detail = tk.Text(bottom, height=6, wrap="word")
        self.detail.pack(fill="both", expand=True, padx=4)

        r3 = ttk.LabelFrame(f, text="③ 選んだメールをどうする")
        r3.pack(side="bottom", fill="x", padx=10, pady=4, before=r2)
        brow = ttk.Frame(r3); brow.pack(fill="x", padx=6, pady=6)
        ttk.Button(brow, text="✔ 誤判定を解除する（通常メールに戻す）", command=self.restore).pack(side="left", padx=4)
        ttk.Button(brow, text="🗑 迷惑メールとして捨てる", command=self.discard).pack(side="left", padx=4)
        ttk.Label(brow, text="何もしなければ15日で自動的に流れます").pack(side="left", padx=8)
        ttk.Label(f, textvariable=self.status, wraplength=950).pack(side="bottom", fill="x", padx=10, pady=4, before=r3)

    # ---------- エキスパートモード: 設定・自動化・ログ ----------
    def _build_expert(self):
        f = ttk.Frame(self)
        self.expert_frame = f
        nb = ttk.Notebook(f); nb.pack(fill="both", expand=True, padx=8, pady=8)

        # アカウントタブ
        tab = ttk.Frame(nb); nb.add(tab, text="アカウント")
        left = ttk.Frame(tab); left.pack(side="left", fill="y", padx=6, pady=6)
        self.acc_list = tk.Listbox(left, width=24, height=12)
        self.acc_list.pack(fill="y")
        self.acc_list.bind("<<ListboxSelect>>", self._on_account_select)
        ttk.Button(left, text="＋ 新規アカウント", command=self.new_account).pack(fill="x", pady=4)
        form = ttk.Frame(tab); form.pack(side="left", fill="both", expand=True, padx=6, pady=6)
        fields = self._account_fields(form)
        self.f_host, self.f_user = fields["host"], fields["addr"]
        self.f_pw, self.f_port = fields["pw"], fields["port"]
        self.pw_entry, self.pw_shown = fields["entry"], fields["shown"]
        self.f_name = self._field(form, "名前（任意）", 4, "")
        self.f_ssl = tk.BooleanVar(value=True)
        ttk.Checkbutton(form, text="SSLを使う", variable=self.f_ssl).grid(row=5, column=1, sticky="w", pady=2)
        self.f_del = tk.BooleanVar(value=False)
        ttk.Checkbutton(form, text="受信した迷惑メールはサーバから消してタンクにだけ残す",
                        variable=self.f_del).grid(row=6, column=1, sticky="w", pady=2)
        ttk.Label(form, text="パスワードは暗号化して保存します").grid(row=7, column=1, sticky="w", pady=2)
        btns = ttk.Frame(form); btns.grid(row=8, column=1, sticky="w", pady=8)
        ttk.Button(btns, text="受信テストして保存する", command=self.test_and_save_account).pack(side="left", padx=4)
        ttk.Button(btns, text="接続テスト", command=self.test_connection).pack(side="left", padx=4)
        ttk.Button(btns, text="このアカウントを削除", command=self.delete_account).pack(side="left", padx=4)

        # 自動化タブ
        tab2 = ttk.Frame(nb); nb.add(tab2, text="自動化")
        a1 = ttk.Frame(tab2); a1.pack(fill="x", padx=8, pady=8)
        ttk.Label(a1, text="自動受信の間隔:").pack(side="left")
        ttk.Spinbox(a1, from_=1, to=120, width=4, textvariable=self.interval_min).pack(side="left", padx=2)
        ttk.Label(a1, text="分ごと（簡単モードの「自動受信」が使います）").pack(side="left")
        a2 = ttk.LabelFrame(tab2, text="Windowsタスクに任せる（画面を閉じても定期受信する）")
        a2.pack(fill="x", padx=8, pady=8)
        ttk.Label(a2, text="間隔:").pack(side="left", padx=4)
        self.schedule = tk.StringVar(value="HOURLY1")
        ttk.Combobox(a2, textvariable=self.schedule, width=10, state="readonly",
                     values=["HOURLY1", "HOURLY3", "DAILY9"]).pack(side="left", padx=2)
        ttk.Label(a2, text="HOURLY1=1時間ごと / HOURLY3=3時間ごと / DAILY9=毎日9時").pack(side="left", padx=4)
        ttk.Button(a2, text="タスクに登録", command=self.register).pack(side="left", padx=4)
        ttk.Button(a2, text="タスクを解除", command=self.unregister).pack(side="left", padx=2)
        self.task_status = tk.StringVar(value="")
        ttk.Label(a2, textvariable=self.task_status).pack(side="left", padx=6)
        self._refresh_task_status()
        a3 = ttk.Frame(tab2); a3.pack(fill="x", padx=8, pady=4)
        ttk.Button(a3, text="15日過ぎた分をまとめて捨てる", command=self.purge).pack(side="left")

        # ログタブ
        tab3 = ttk.Frame(nb); nb.add(tab3, text="ログ")
        self.log_text = tk.Text(tab3, height=20, wrap="word", state="disabled")
        self.log_text.tag_config("error", foreground="red")
        self.log_text.tag_config("ok", foreground="green")
        self.log_text.pack(fill="both", expand=True, padx=6, pady=6)
        lb = ttk.Frame(tab3); lb.pack(fill="x")
        ttk.Button(lb, text="ログファイルを開く", command=self.open_log_file).pack(side="left", padx=4)
        ttk.Button(lb, text="表示をクリア", command=self.clear_log_view).pack(side="left", padx=4)
        self._load_log_tail()

    def _toggle_pw(self):
        self.pw_entry.configure(show="" if self.pw_shown.get() else "*")

    def _account_fields(self, parent, host="", addr="", pw="", port=995):
        """設定フォームは1種類だけ。初回設定も「設定を直す」もこれを使う。"""
        v = {}
        v["host"] = self._setup_field(parent, "メールサーバ", 0, host)
        v["addr"] = self._setup_field(parent, "メールアドレス", 1, addr)
        ttk.Label(parent, text="パスワード").grid(row=2, column=0, sticky="e", padx=4, pady=2)
        v["pw"] = tk.StringVar(value=pw)
        entry = ttk.Entry(parent, textvariable=v["pw"], width=36, show="*")
        v["entry"] = entry
        entry.grid(row=2, column=1, sticky="w")
        shown = tk.BooleanVar(value=False)
        v["shown"] = shown
        ttk.Checkbutton(parent, text="👁 見せる", variable=shown,
                        command=lambda: entry.configure(show="" if shown.get() else "*")).grid(
            row=2, column=2, sticky="w", padx=4)
        ttk.Label(parent, text="POP3Sポート").grid(row=3, column=0, sticky="e", padx=4, pady=2)
        v["port"] = tk.IntVar(value=port)
        ttk.Entry(parent, textvariable=v["port"], width=8).grid(row=3, column=1, sticky="w")
        ttk.Label(parent, text="ふつうは995のままでOK").grid(row=3, column=2, sticky="w")
        return v

    def _test_login(self, host, port, use_ssl, username, password):
        import poplib
        cls = poplib.POP3_SSL if use_ssl else poplib.POP3
        conn = cls(host, port, timeout=15)
        try:
            conn.user(username); conn.pass_(password); conn.stat()
        finally:
            try: conn.quit()
            except Exception: pass

    def _setup_field(self, parent, label, row, initial):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="e", padx=4, pady=2)
        var = tk.StringVar(value=initial)
        ttk.Entry(parent, textvariable=var, width=36).grid(row=row, column=1, sticky="w")
        return var

    def open_fix_dialog(self, account=None, on_success=None):
        """流れ: エラー/直したい → この画面(初回と同じフォーム) → テスト成功 → 保存して元の作業へ戻る。"""
        a = account
        if a is None:
            sel = self._selected_accounts()
            if not sel:
                messagebox.showinfo("設定を直す", "まずアカウントを登録してください。")
                return
            a = sel[0]
        dlg = tk.Toplevel(self)
        dlg.title("設定を直す")
        dlg.transient(self); dlg.grab_set()
        try:
            pw0 = load_password(file_name=credential_file(a["id"])) if saved_exists(file_name=credential_file(a["id"])) else ""
        except Exception:
            pw0 = ""
        pw0 = self.session_passwords.get(a["id"], pw0)
        v = self._account_fields(dlg, a.get("host", ""), a.get("username", ""), pw0, int(a.get("port", 995)))
        ttk.Label(dlg, text="パスワードは暗号化して保存します").grid(row=6, column=1, sticky="w")
        st = tk.StringVar(value="")
        ttk.Label(dlg, textvariable=st, foreground="#c62828").grid(row=4, column=1, sticky="w", padx=6)
        def test_and_save():
            try:
                p = int(v["port"].get())
            except Exception:
                p = 995
            na = dict(a)
            na.update({"host": v["host"].get().strip(), "username": v["addr"].get().strip(),
                       "name": v["addr"].get().strip(), "port": p, "use_ssl": p != 110})
            try:
                self._test_login(na["host"], p, na["use_ssl"], na["username"], v["pw"].get())
            except Exception as e:
                self._connection_result(na, False)
                st.set(self._error_hint(e))
                self.log(f"設定の修正: 受信テスト失敗のため保存しませんでした（{e}）", error=True)
                return
            self._connection_result(na, True)
            self.accounts = [na if x["id"] == na["id"] else x for x in self.accounts]
            save_accounts(self.accounts)
            self.session_passwords[na["id"]] = v["pw"].get()
            try:
                save_password(v["pw"].get(), file_name=credential_file(na["id"]))
            except Exception as e2:
                self.log(f"パスワード保存に失敗: {e2}", error=True)
            self.log(f"設定を直しました（受信テスト成功）: {na['username']}", ok=True)
            self._refresh_accounts_ui()
            self.account_choice.set(na["name"])
            dlg.destroy()
            if on_success:
                on_success()
            else:
                self.run_once()
        ttk.Button(dlg, text="▶ 受信テストして保存する", command=test_and_save).grid(
            row=5, column=1, sticky="w", padx=6, pady=8)
        ttk.Button(dlg, text="やめる", command=dlg.destroy).grid(row=5, column=2, padx=2)

    def setup_and_receive(self):
        """登録前に必ず受信テストする。成功した時だけ登録する。
        テスト = 実際に1回受信してみること。失敗したら登録せず、直して再挑戦できる。"""
        host = self.s_host.get().strip()
        addr = self.s_addr.get().strip()
        if not host or not addr or not self.s_pw.get():
            messagebox.showinfo("はじめの設定", "メールサーバ、メールアドレス、パスワードを入れてください。")
            return
        try:
            port = int(self.s_port.get())
        except Exception:
            port = 995
        a = {"id": new_id(), "name": addr, "host": host, "port": port,
             "use_ssl": port != 110, "username": addr, "delete_from_server": False}
        cfg = account_config(a, self.s_pw.get())
        self.status.set("受信テスト中です…")
        def job():
            try:
                p, t = check_once(cfg, self.tank, self.log)
            except Exception as e:
                hint = self._error_hint(e)
                self._connection_result(a, False)
                self.log(f"受信テスト失敗: {hint}（詳細: {e}）登録はしていません。", error=True)
                return
            self._connection_result(a, True)
            # 成功した時だけ登録する
            def complete():
                self.accounts.append(a)
                save_accounts(self.accounts)
                self.session_passwords[a["id"]] = cfg.password
                try:
                    save_password(cfg.password, file_name=credential_file(a["id"]))
                except Exception as e2:
                    self.log(f"パスワード保存に失敗: {e2}", error=True)
                self.s_pw.set("")
                self._refresh_accounts_ui()
                self.account_choice.set(addr)
                self._done_check(p, t)
            self.after(0, complete)
        threading.Thread(target=job, daemon=True).start()

    def _field(self, parent, label, row, initial, show=None):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="e", padx=4, pady=2)
        var = tk.StringVar(value=initial)
        ttk.Entry(parent, textvariable=var, width=40, show=show or "").grid(row=row, column=1, sticky="w")
        return var

    # ---------- ログとエラー ----------
    def log(self, s, error=False, ok=False):
        line = f"{datetime.datetime.now().strftime('%H:%M:%S')} {s}"
        try:
            with open("spam_tank.log", "a", encoding="utf-8") as fx:
                fx.write(f"{datetime.datetime.now().isoformat(timespec='seconds')} {s}\n")
        except Exception:
            pass
        def append():
            if hasattr(self, "log_text"):
                self.log_text.configure(state="normal")
                tag = "error" if error else ("ok" if ok else "")
                self.log_text.insert("end", line + "\n", tag)
                self.log_text.see("end")
                self.log_text.configure(state="disabled")
            self.status.set(s)
        self.after(0, append)

    def _load_log_tail(self):
        try:
            with open("spam_tank.log", encoding="utf-8") as fx:
                lines = fx.readlines()[-30:]
        except Exception:
            return
        self.log_text.configure(state="normal")
        for ln in lines:
            self.log_text.insert("end", ln)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _connection_result(self, account, success):
        name = account.get("name") or account.get("username") or ""
        state = "●接続OK" if success else "●接続エラー"
        text = f"{state} {name} ({datetime.datetime.now():%H:%M}に確認)"
        self.after(0, lambda: self.connection_status.set(text))

    def open_history(self):
        dlg = tk.Toplevel(self)
        dlg.title("履歴（情報ログ）")
        dlg.geometry("800x450")
        text = tk.Text(dlg, wrap="word", state="disabled")
        scroll = ttk.Scrollbar(dlg, command=text.yview)
        scroll.pack(side="right", fill="y")
        text.configure(yscrollcommand=scroll.set)
        def reload():
            try:
                with open("spam_tank.log", encoding="utf-8") as source:
                    content = source.read()
            except FileNotFoundError:
                content = ""
            except OSError as e:
                content = f"ログファイルを読めませんでした: {e}"
            text.configure(state="normal")
            text.delete("1.0", "end")
            text.insert("1.0", content)
            text.see("end")
            text.configure(state="disabled")
        ttk.Button(dlg, text="更新", command=reload).pack(side="bottom", pady=4)
        text.pack(fill="both", expand=True)
        reload()

    def open_log_file(self):
        import os
        try:
            os.startfile(os.path.abspath("spam_tank.log"))
        except Exception as e:
            messagebox.showinfo("ログ", f"ログファイルを開けませんでした: {e}")

    def clear_log_view(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _error_hint(self, e):
        s = str(e).lower()
        if "err" in s and ("auth" in s or "login" in s or "password" in s):
            return "ログインに失敗しました。ユーザー名とパスワードを確認してください。"
        if "getaddrinfo" in s or "11001" in s:
            return "サーバが見つかりません。メールサーバ名を確認してください。"
        if "timed out" in s or "timeout" in s or "10060" in s:
            return "サーバに繋がりませんでした。ネット接続とサーバ名を確認してください。"
        if "ssl" in s or "certificate" in s:
            return "暗号化(SSL)の接続で失敗しました。サーバの設定を確認してください。"
        return "受信できませんでした。設定を確認してください。"

    # ---------- アカウント管理 ----------
    def _refresh_accounts_ui(self):
        # アカウントが無い時だけ初回設定を出し、ある時は隠す
        if hasattr(self, "setup_frame"):
            if self.accounts:
                self.setup_frame.pack_forget()
                self.r1_frame.pack(fill="x", padx=10, pady=4, before=self.r2_frame)
            else:
                self.setup_frame.pack(fill="x", padx=10, pady=4, before=self.r2_frame)
                self.r1_frame.pack_forget()
        names = [a.get("name") or a.get("username") or "?" for a in self.accounts]
        self.account_combo["values"] = ["全部のアカウント"] + names if len(names) > 1 else names
        if names and self.account_choice.get() not in (["全部のアカウント"] + names):
            self.account_choice.set(names[0])
        self.acc_list.delete(0, "end")
        for n in names:
            self.acc_list.insert("end", n)

    def _selected_accounts(self):
        choice = self.account_choice.get()
        if choice == "全部のアカウント":
            return list(self.accounts)
        for a in self.accounts:
            if (a.get("name") or a.get("username")) == choice:
                return [a]
        return list(self.accounts)

    def new_account(self):
        self.editing_id = None
        self.acc_list.selection_clear(0, "end")
        for v, val in [(self.f_name, ""), (self.f_host, ""), (self.f_port, "995"),
                       (self.f_user, ""), (self.f_pw, "")]:
            v.set(val)
        self.f_ssl.set(True); self.f_del.set(False)

    def _on_account_select(self, _e=None):
        sel = self.acc_list.curselection()
        if not sel:
            return
        a = self.accounts[sel[0]]
        self.editing_id = a["id"]
        self.f_name.set(a.get("name", "")); self.f_host.set(a.get("host", ""))
        self.f_port.set(str(a.get("port") or 995)); self.f_user.set(a.get("username", ""))
        self.f_ssl.set(bool(a.get("use_ssl", True))); self.f_del.set(bool(a.get("delete_from_server")))
        self.f_pw.set(self.session_passwords.get(a["id"], load_account_password(a)))
        self.pw_shown.set(False); self._toggle_pw()  # アカウントを切り替えたら必ずマスクに戻す

    def _form_account(self):
        try:
            port = int(self.f_port.get())
        except Exception:
            port = 995
        return {"id": self.editing_id or new_id(), "name": self.f_name.get().strip(),
                "host": self.f_host.get().strip(), "port": port, "use_ssl": self.f_ssl.get(),
                "username": self.f_user.get().strip(), "delete_from_server": self.f_del.get()}

    def save_account(self):
        a = self._form_account()
        if not a["host"] or not a["username"]:
            messagebox.showinfo("アカウント", "メールサーバとユーザーを入れてください。")
            return
        if self.editing_id:
            self.accounts = [a if x["id"] == a["id"] else x for x in self.accounts]
        else:
            self.accounts.append(a)
            self.editing_id = a["id"]
        save_accounts(self.accounts)
        self.session_passwords[a["id"]] = self.f_pw.get()
        cf = credential_file(a["id"])
        try:
            save_password(self.f_pw.get(), file_name=cf)
        except Exception as e:
            self.log(f"パスワード保存に失敗: {e}", error=True)
        self.log(f"アカウント「{a['name'] or a['username']}」を保存しました。", ok=True)
        self._refresh_accounts_ui()

    def test_and_save_account(self):
        """保存前にも受信テスト(ログイン確認)を必須にする。失敗したら保存しない。"""
        import poplib
        a = self._form_account()
        if not a["host"] or not a["username"]:
            messagebox.showinfo("アカウント", "メールサーバとユーザーを入れてください。")
            return
        try:
            cls = poplib.POP3_SSL if a["use_ssl"] else poplib.POP3
            conn = cls(a["host"], a["port"], timeout=15)
            try:
                conn.user(a["username"]); conn.pass_(self.f_pw.get())
                conn.stat()
            finally:
                try: conn.quit()
                except Exception: pass
        except Exception as e:
            hint = self._error_hint(e)
            self._connection_result(a, False)
            self.log(f"受信テスト失敗のため保存しませんでした: {hint}（詳細: {e}）", error=True)
            messagebox.showerror("受信テスト失敗", f"{hint}\n\n保存はしていません。\n\n詳細: {e}")
            return
        self._connection_result(a, True)
        self.log("受信テスト成功。保存します。", ok=True)
        self.save_account()

    def delete_account(self):
        if not self.editing_id:
            messagebox.showinfo("アカウント", "まず左の一覧でアカウントを選んでください。")
            return
        if not messagebox.askyesno("削除", "このアカウント設定を削除しますか？（タンクの中身は消えません）"):
            return
        forget_password(file_name=credential_file(self.editing_id))
        self.accounts = [x for x in self.accounts if x["id"] != self.editing_id]
        save_accounts(self.accounts)
        self.new_account()
        self._refresh_accounts_ui()
        self.log("アカウントを削除しました。", ok=True)

    def test_connection(self):
        import poplib
        a = self._form_account()
        try:
            cls = poplib.POP3_SSL if a["use_ssl"] else poplib.POP3
            conn = cls(a["host"], a["port"], timeout=15)
            try:
                conn.user(a["username"]); conn.pass_(self.f_pw.get())
                n, _size = conn.stat()
                self._connection_result(a, True)
                messagebox.showinfo("接続テスト", f"接続できました。サーバに {n} 件のメールがあります。")
                self.log(f"接続テスト成功: {a['host']} に {n} 件", ok=True)
            finally:
                try: conn.quit()
                except Exception: pass
        except Exception as e:
            hint = self._error_hint(e)
            self._connection_result(a, False)
            self.log(f"接続テスト失敗: {hint}（詳細: {e}）", error=True)
            messagebox.showerror("接続テスト", f"{hint}\n\n詳細: {e}")

    # ---------- ① 受信 ----------
    def _configs(self):
        return [(a, account_config(a, self.session_passwords.get(a["id"], load_account_password(a)))) for a in self._selected_accounts()]

    def run_demo(self):
        n = 0
        for i, raw in enumerate(DEMO_MESSAGES):
            v = judge(raw)
            if v.to_tank:
                self.tank.add(f"demo-{i}", raw, v); n += 1
        self._done_check(len(DEMO_MESSAGES), n)

    def _done_check(self, processed, tanked):
        self.last_check.set(f"最終受信: {datetime.datetime.now().strftime('%Y/%m/%d %H:%M')}")
        self.recv_stats.set(f"今回の受信: {processed}件（タンクへ {tanked}件）")
        save_settings({**load_settings(), "last_check": self.last_check.get(), "recv_stats": self.recv_stats.get()})
        if tanked:
            msg = f"受信しました。{processed}件のうち{tanked}件がタンクに入りました。②で確認してください。"
        else:
            msg = f"受信しました。処理{processed}件、今回タンクに入ったメールは0件です。"
        self.log(msg, ok=True)
        self.refresh()

    def _offer_fix(self, account):
        """受信エラーの直後に、探させずその場で直す場所を出す。"""
        if account is None:
            return
        dlg = tk.Toplevel(self)
        dlg.title("受信できませんでした")
        dlg.transient(self); dlg.grab_set()
        ttk.Label(dlg, text="受信できませんでした。サーバやパスワードの設定が違うかもしれません。").pack(padx=14, pady=10)
        row = ttk.Frame(dlg); row.pack(pady=6)
        def fix():
            dlg.destroy()
            self.open_fix_dialog(account=account, on_success=self.run_once)
        ttk.Button(row, text="⚙ 設定を直す", command=fix).pack(side="left", padx=6)
        ttk.Button(row, text="閉じる", command=dlg.destroy).pack(side="left", padx=6)

    def run_once(self):
        cfgs = self._configs()
        if not cfgs:
            messagebox.showinfo("受信", "アカウントがありません。表示 → エキスパートモード → アカウント で追加してください。")
            return
        self.log("受信をはじめます")
        def job():
            total_p = total_t = 0
            failed = False
            failed_acc = [None]
            for a, cfg in cfgs:
                try:
                    p, t = check_once(cfg, self.tank, self.log)
                    self._connection_result(a, True)
                    total_p += p; total_t += t
                except Exception as e:
                    self._connection_result(a, False)
                    failed = True
                    if failed_acc[0] is None:
                        failed_acc[0] = a
                    hint = self._error_hint(e)
                    self.log(f"エラー[{a.get('name') or a.get('username')}]: {hint}（詳細: {e}）", error=True)
            if not failed:
                self.after(0, lambda: self._done_check(total_p, total_t))
            else:
                self.after(0, self.refresh)
            if failed:
                self.after(0, lambda: self._offer_fix(failed_acc[0]))
        threading.Thread(target=job, daemon=True).start()

    def start_poll(self):
        if self.worker and self.worker.is_alive():
            self.status.set("自動受信はすでに動いています。")
            return
        cfgs = self._configs()
        if not cfgs:
            self.log("自動受信: アカウントがありません。エキスパートモードで追加してください。", error=True)
            return
        self.stop_flag.clear()
        try:
            interval = max(60, int(self.interval_min.get()) * 60)
        except (ValueError, tk.TclError):
            self.status.set("自動受信の間隔は1分以上の整数で指定してください。")
            return
        def job():
            errors = 0
            for cycle in range(1, MAX_CYCLES + 1):
                if self.stop_flag.is_set() or _os.path.exists(STOP_FILE):
                    self.log("自動受信を停止しました。", ok=True); return
                try:
                    total_p = total_t = 0
                    for _a, cfg in cfgs:
                        p, t = check_once(cfg, self.tank, self.log)
                        self._connection_result(_a, True)
                        total_p += p; total_t += t
                    errors = 0
                    self.after(0, lambda p=total_p, t=total_t: self._done_check(p, t))
                except Exception as e:
                    errors += 1
                    self.log(f"自動受信エラー({errors}/{MAX_ERRORS}): {e}", error=True)
                    self._connection_result(_a, False)
                    if errors >= MAX_ERRORS:
                        self.log("連続エラーのため自動受信を停止しました。", error=True); return
                waited = 0
                while waited < interval:
                    if self.stop_flag.is_set() or _os.path.exists(STOP_FILE):
                        self.log("自動受信を停止しました。", ok=True); return
                    threading.Event().wait(1); waited += 1
            self.log("最大回数に達したため自動受信を停止しました。")
        self.worker = threading.Thread(target=job, daemon=True); self.worker.start()
        self.log(f"自動受信をはじめました（{self.interval_min.get()}分ごと）。", ok=True)

    def stop_poll(self):
        self.stop_flag.set(); self.log("自動受信をとめます。")

    # ---------- 自動化 ----------
    def register(self):
        save_settings({**load_settings(), "interval_min": int(self.interval_min.get())})
        try:
            register_task(self.schedule.get())
            label = {"HOURLY1": "1時間ごと", "HOURLY3": "3時間ごと", "DAILY9": "毎日9時"}[self.schedule.get()]
            self.log(f"Windowsタスクに任せました（{label}に全アカウントを1回受信して終了します）。", ok=True)
        except Exception as e:
            self.log(f"タスク登録に失敗: {e}", error=True)
        self._refresh_task_status()

    def unregister(self):
        try:
            unregister_task()
            self.log("Windowsタスクへの依頼を取り消しました。", ok=True)
        except Exception as e:
            self.log(f"タスク解除に失敗: {e}", error=True)
        self._refresh_task_status()

    def _refresh_task_status(self):
        try:
            self.task_status.set("タスク: 登録済み" if task_exists() else "タスク: 未登録")
        except Exception:
            self.task_status.set("")

    # ---------- ② 確認 / ③ 処置 ----------
    def show_detail(self, _event=None):
        sel = self.tree.selection()
        if not sel:
            return
        d = self.tank.detail(int(sel[0]))
        if not d:
            return
        self.detail_head.set(f"{d['subject']} ｜ {d['sender']} ｜ {d['date']} ｜ 理由: {d['reasons']}")
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", d["body"][:4000])

    def clear_search(self):
        self.query.set(""); self.refresh()

    def refresh(self):
        self.tank.purge_expired()
        for item in self.tree.get_children():
            self.tree.delete(item)
        q = self.query.get().strip() if hasattr(self, "query") else ""
        rows = self.tank.search(q) if q else self.tank.list_tank()
        import datetime as _dt
        for row in rows:
            tid, subject, sender, score, reasons, created = row
            date_str = _dt.datetime.fromtimestamp(created).strftime("%Y/%m/%d %H:%M") if created else ""
            self.tree.insert("", "end", iid=str(tid), values=(date_str, score, sender, subject, reasons))
        self.tank_count.set(f"タンクの中: {self.tank.count()}件")
        if rows:
            self.empty_label.pack_forget()
        else:
            self.empty_label.configure(text="検索に一致するメールはありません。" if q else "タンクは空です。①で受信すると、怪しいメールがここに入ります。")
            self.empty_label.pack(pady=6, before=self.mail_paned)
        if hasattr(self, "detail_head"):
            self.detail_head.set("メールを選ぶと、ここに中身を表示します。")
            self.detail.delete("1.0", "end")

    def _purge_timer(self):
        self.refresh()
        self.after(60_000, self._purge_timer)

    def _selected(self, action_name):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo(action_name, "まず②でメールを選んでください。")
            return None
        return [int(x) for x in sel]

    def restore(self):
        ids = self._selected("誤判定を解除する")
        if not ids:
            return
        paths = []
        for tid in ids:
            p = self.tank.restore_to_eml(tid)
            if p:
                paths.append(p)
        self.log("誤判定を解除しました。.emlで書き出したのでメールソフトへ取り込めます: " + ", ".join(paths), ok=True)
        self.refresh()

    def discard(self):
        ids = self._selected("迷惑メールとして捨てる")
        if not ids:
            return
        if not messagebox.askyesno("捨てる", f"選んだ{len(ids)}件をタンクから完全に捨てます。よろしいですか？"):
            return
        n = sum(self.tank.discard(tid) for tid in ids)
        self.log(f"{n}件を迷惑メールとして捨てました。", ok=True)
        self.refresh()

    def purge(self):
        n = self.tank.purge_expired()
        self.log(f"保持期限(15日)を過ぎた分を {n} 件捨てました。", ok=True)
        self.refresh()

def auto_once():
    """タスクから呼ばれる無人モード: 全アカウントを1回受信して必ず終了する。"""
    def log(s):
        line = f"{datetime.datetime.now().isoformat(timespec='seconds')} {s}"
        try:
            with open("spam_tank.log", "a", encoding="utf-8") as fx:
                fx.write(line + "\n")
        except Exception:
            pass
        print(line)
    accounts = load_accounts()
    if not accounts:
        log("auto-once: アカウント未登録のため何もせず終了")
        return 2
    tank = Tank()
    tank.purge_expired()
    rc = 0
    for a in accounts:
        cfg = account_config(a, load_account_password(a))
        try:
            p, t = check_once(cfg, tank, log)
            log(f"auto-once[{a.get('name') or a.get('username')}]: 処理{p}件 / タンク{t}件")
        except Exception as e:
            log(f"auto-onceエラー[{a.get('name') or a.get('username')}]: {e}")
            rc = 1
    return rc

if __name__ == "__main__":
    import sys
    if "--auto-once" in sys.argv:
        raise SystemExit(auto_once())
    App().mainloop()
