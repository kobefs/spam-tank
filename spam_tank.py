# -*- coding: utf-8 -*-
"""
迷惑メールタンク - UI (Tkinter)
使う人の流れで設計する:
  ①受信する → ②タンクの中身を確認する → ③迷惑は捨てる / 誤判定は解除する
売りは「フィルター(消す)」ではなく「タンク(溜めて分離する)」。
実行: python spam_tank.py / 無人実行: SpamTank.exe --auto-once
"""
import datetime
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import os as _os
import sys as _sys
# 設定・DB・ログはEXE(またはスクリプト)のあるフォルダに置く。
# タスクスケジューラ起動時は作業フォルダがSystem32になるため、必ずここへ寄せる
BASE_DIR = _os.path.dirname(_sys.executable) if getattr(_sys, "frozen", False) else _os.path.dirname(_os.path.abspath(__file__))
_os.chdir(BASE_DIR)

from credential_store import forget_password, load_password, save_password, saved_exists
from demo_data import DEMO_MESSAGES
from settings_store import load_settings, save_settings
from tank_engine import PopConfig, Tank, check_once, judge, run_polling
from task_register import register_task, task_exists, unregister_task

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("迷惑メールタンク")
        self.geometry("1020x680")
        self.tank = Tank()
        self.stop_flag = threading.Event()
        self.worker = None
        self.last_check = tk.StringVar(value="最終受信: まだ")
        self.tank_count = tk.StringVar(value="")
        self.status = tk.StringVar(value="「受信する」を押すと、怪しいメールだけがタンクに分かれます。通常メールはそのままメールソフトで受け取れます。")
        self._build()
        self.refresh()

    # ---------- 画面構成: 上から使う順番に並べる ----------
    def _build(self):
        head = ttk.Frame(self); head.pack(fill="x", padx=10, pady=6)
        ttk.Label(head, text="迷惑メールタンク", font=("", 14, "bold")).pack(side="left")
        ttk.Label(head, textvariable=self.tank_count, font=("", 11)).pack(side="left", padx=12)
        ttk.Label(head, textvariable=self.last_check).pack(side="right")

        # ① 受信
        f1 = ttk.LabelFrame(self, text="① 受信する")
        f1.pack(fill="x", padx=10, pady=4)
        row = ttk.Frame(f1); row.pack(fill="x", padx=6, pady=4)
        ttk.Label(row, text="メールサーバ:").pack(side="left")
        self.host = tk.StringVar(value="pop.example.co.jp")
        ttk.Entry(row, textvariable=self.host, width=24).pack(side="left", padx=2)
        ttk.Label(row, text="ユーザー:").pack(side="left", padx=(8, 0))
        self.user = tk.StringVar()
        ttk.Entry(row, textvariable=self.user, width=18).pack(side="left", padx=2)
        ttk.Label(row, text="パスワード:").pack(side="left", padx=(8, 0))
        self.pw = tk.StringVar()
        ttk.Entry(row, textvariable=self.pw, width=16, show="*").pack(side="left", padx=2)
        big = ttk.Button(row, text="▶ 受信する", command=self.run_once)
        big.pack(side="left", padx=10)
        ttk.Button(row, text="デモで試す", command=self.run_demo).pack(side="left")

        opt = ttk.Frame(f1); opt.pack(fill="x", padx=6, pady=2)
        self.delete_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(opt, text="受信した迷惑メールはサーバから消して、タンクにだけ残す",
                        variable=self.delete_var).pack(side="left")
        self.save_pw_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(opt, text="パスワードを保存(暗号化のみ・平文なし)",
                        variable=self.save_pw_var).pack(side="left", padx=10)
        if saved_exists():
            try:
                self.pw.set(load_password()); self.save_pw_var.set(True)
            except Exception:
                pass

        auto = ttk.Frame(f1); auto.pack(fill="x", padx=6, pady=4)
        ttk.Label(auto, text="自動受信:").pack(side="left")
        self.interval_min = tk.IntVar(value=10)
        ttk.Spinbox(auto, from_=1, to=120, width=4, textvariable=self.interval_min).pack(side="left", padx=2)
        ttk.Label(auto, text="分ごとに").pack(side="left")
        ttk.Button(auto, text="自動受信をはじめる", command=self.start_poll).pack(side="left", padx=4)
        ttk.Button(auto, text="とめる", command=self.stop_poll).pack(side="left")
        ttk.Label(auto, text="／ PC起動中だけ自動にしたい時は:").pack(side="left", padx=(12, 2))
        self.schedule = tk.StringVar(value="HOURLY1")
        ttk.Combobox(auto, textvariable=self.schedule, width=10, state="readonly",
                     values=["HOURLY1", "HOURLY3", "DAILY9"]).pack(side="left")
        ttk.Button(auto, text="Windowsタスクに任せる", command=self.register).pack(side="left", padx=4)
        ttk.Button(auto, text="タスク解除", command=self.unregister).pack(side="left")
        self.task_status = tk.StringVar(value="")
        ttk.Label(auto, textvariable=self.task_status).pack(side="left", padx=6)
        self._refresh_task_status()

        # ② タンク確認 + ③ 処置
        f2 = ttk.LabelFrame(self, text="② タンクに入ったメールを確認する")
        f2.pack(fill="both", expand=True, padx=10, pady=4)
        sbar = ttk.Frame(f2); sbar.pack(fill="x", padx=6, pady=4)
        ttk.Label(sbar, text="探す:").pack(side="left")
        self.query = tk.StringVar()
        ttk.Entry(sbar, textvariable=self.query, width=32).pack(side="left", padx=4)
        ttk.Button(sbar, text="検索", command=self.refresh).pack(side="left", padx=2)
        ttk.Button(sbar, text="全表示", command=self.clear_search).pack(side="left", padx=2)
        ttk.Label(sbar, text="メールを選ぶと下に中身が出ます。迷惑なら捨てる、違ったら解除、それだけです。").pack(side="left", padx=12)

        paned = ttk.PanedWindow(f2, orient="vertical")
        paned.pack(fill="both", expand=True, padx=6, pady=2)
        top = ttk.Frame(paned); paned.add(top, weight=3)
        self.tree = ttk.Treeview(top, columns=("score", "sender", "subject", "reasons"),
                                 show="headings", height=8, selectmode="extended")
        for col, w, label in [("score", 60, "怪しさ"), ("sender", 190, "差出人"),
                              ("subject", 250, "件名"), ("reasons", 420, "タンクに入った理由")]:
            self.tree.heading(col, text=label); self.tree.column(col, width=w)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.show_detail)

        bottom = ttk.Frame(paned); paned.add(bottom, weight=2)
        self.detail_head = tk.StringVar(value="メールを選ぶと、ここに中身を表示します。")
        ttk.Label(bottom, textvariable=self.detail_head, font=("", 10, "bold")).pack(fill="x", padx=4, pady=2)
        self.detail = tk.Text(bottom, height=7, wrap="word")
        self.detail.pack(fill="both", expand=True, padx=4)

        f3 = ttk.LabelFrame(self, text="③ 選んだメールをどうする")
        f3.pack(fill="x", padx=10, pady=4)
        brow = ttk.Frame(f3); brow.pack(fill="x", padx=6, pady=6)
        ttk.Button(brow, text="✔ 誤判定を解除する（通常メールに戻す）", command=self.restore).pack(side="left", padx=4)
        ttk.Button(brow, text="🗑 迷惑メールとして捨てる", command=self.discard).pack(side="left", padx=4)
        ttk.Button(brow, text="15日過ぎた分をまとめて捨てる", command=self.purge).pack(side="left", padx=4)
        ttk.Label(brow, text="何もしなければ15日で自動的に流れます").pack(side="left", padx=8)

        ttk.Label(self, textvariable=self.status, wraplength=990).pack(fill="x", padx=10, pady=4)

        s = load_settings()
        if s.get("host"):
            self.host.set(s["host"])
        if s.get("username"):
            self.user.set(s["username"])
        if s.get("delete_from_server"):
            self.delete_var.set(True)
        if s.get("interval_min"):
            self.interval_min.set(int(s["interval_min"]))

    # ---------- 設定 ----------
    def _config(self):
        try:
            if self.save_pw_var.get() and self.pw.get():
                save_password(self.pw.get())
            elif not self.save_pw_var.get():
                forget_password()
        except Exception:
            pass
        try:
            save_settings({"host": self.host.get().strip(), "port": 995, "use_ssl": True,
                           "username": self.user.get().strip(),
                           "delete_from_server": self.delete_var.get(),
                           "interval_min": int(self.interval_min.get())})
        except Exception:
            pass
        return PopConfig(host=self.host.get().strip(), username=self.user.get().strip(),
                         password=self.pw.get(), delete_from_server=self.delete_var.get(),
                         interval_sec=max(60, int(self.interval_min.get()) * 60))

    def log(self, s):
        self.after(0, lambda: self.status.set(s))

    def _done_check(self, processed, tanked):
        now = datetime.datetime.now().strftime("%H:%M")
        self.last_check.set(f"最終受信: {now}")
        if tanked:
            self.status.set(f"受信しました。{processed}件のうち{tanked}件がタンクに入りました。下の②で確認してください。")
        else:
            self.status.set(f"受信しました。{processed}件すべて通常メールでした。タンクには何も入っていません。")
        self.refresh()

    # ---------- ① 受信 ----------
    def run_demo(self):
        n = 0
        for i, raw in enumerate(DEMO_MESSAGES):
            v = judge(raw)
            if v.to_tank:
                self.tank.add(f"demo-{i}", raw, v); n += 1
        self._done_check(len(DEMO_MESSAGES), n)

    def run_once(self):
        self.status.set("受信中です…")
        def job():
            try:
                p, t = check_once(self._config(), self.tank, self.log)
                self.after(0, lambda: self._done_check(p, t))
            except Exception as e:
                self.log(f"受信できませんでした: {e}（サーバ名・ユーザー・パスワードを確認してください）")
        threading.Thread(target=job, daemon=True).start()

    def start_poll(self):
        if self.worker and self.worker.is_alive():
            self.status.set("自動受信はすでに動いています。")
            return
        self.stop_flag.clear()
        def job():
            run_polling(self._config(), self.tank, self.log, should_stop=self.stop_flag.is_set)
            self.after(0, self.refresh)
        self.worker = threading.Thread(target=job, daemon=True); self.worker.start()
        self.status.set(f"自動受信中です（{self.interval_min.get()}分ごと）。「とめる」か STOP_TANK ファイルで止まります。連続エラー3回・最大100回でも自動停止します。")

    def stop_poll(self):
        self.stop_flag.set(); self.status.set("自動受信をとめます。")

    def register(self):
        self._config()
        try:
            register_task(self.schedule.get())
            label = {"HOURLY1": "1時間ごと", "HOURLY3": "3時間ごと", "DAILY9": "毎日9時"}[self.schedule.get()]
            self.status.set(f"Windowsタスクに任せました（{label}に1回だけ受信して終了します。この画面を閉じても大丈夫です）。")
        except Exception as e:
            self.status.set(f"タスク登録に失敗: {e}")
        self._refresh_task_status()

    def unregister(self):
        try:
            unregister_task()
            self.status.set("Windowsタスクへの依頼を取り消しました。")
        except Exception as e:
            self.status.set(f"タスク解除に失敗: {e}")
        self._refresh_task_status()

    def _refresh_task_status(self):
        try:
            self.task_status.set("タスク: 登録済み" if task_exists() else "タスク: 未登録")
        except Exception:
            self.task_status.set("")

    # ---------- ② 確認 ----------
    def show_detail(self, _event=None):
        sel = self.tree.selection()
        if not sel:
            return
        d = self.tank.detail(int(sel[0]))
        if not d:
            return
        self.detail_head.set(f"{d['subject']} ｜ {d['sender']} ｜ {d['date']} ｜ タンクに入った理由: {d['reasons']}")
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", d["body"][:4000])

    def clear_search(self):
        self.query.set(""); self.refresh()

    def refresh(self):
        for item in self.tree.get_children():
            self.tree.delete(item)
        q = self.query.get().strip() if hasattr(self, "query") else ""
        rows = self.tank.search(q) if q else self.tank.list_tank()
        for row in rows:
            tid, subject, sender, score, reasons, _ = row
            self.tree.insert("", "end", iid=str(tid), values=(score, sender, subject, reasons))
        self.tank_count.set(f"タンクの中: {self.tank.count()}件")
        self.detail_head.set("メールを選ぶと、ここに中身を表示します。")
        self.detail.delete("1.0", "end")

    # ---------- ③ 処置 ----------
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
        self.status.set("誤判定を解除しました。メールソフトへ取り込める形(.eml)で書き出したので、取り込めば元通り読めます: " + ", ".join(paths))
        self.refresh()

    def discard(self):
        ids = self._selected("迷惑メールとして捨てる")
        if not ids:
            return
        if not messagebox.askyesno("捨てる", f"選んだ{len(ids)}件をタンクから完全に捨てます。よろしいですか？"):
            return
        n = sum(self.tank.discard(tid) for tid in ids)
        self.status.set(f"{n}件を捨てました。")
        self.refresh()

    def purge(self):
        n = self.tank.purge_expired()
        self.status.set(f"保持期限(15日)を過ぎた分を {n} 件捨てました。")
        self.refresh()

def auto_once():
    """タスクスケジューラから呼ばれる無人モード: 1回チェックして必ず終了する。
    設定は spam_tank_config.json、パスワードはDPAPI保存分のみを使う。結果はログへ。"""
    def log(s):
        line = f"{datetime.datetime.now().isoformat(timespec='seconds')} {s}"
        try:
            with open("spam_tank.log", "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass
        print(line)
    s = load_settings()
    if not s.get("host") or not s.get("username"):
        log("auto-once: 設定が未保存のため何もせず終了")
        return 2
    try:
        pw = load_password()
    except Exception:
        pw = ""
    cfg = PopConfig(host=s["host"], port=int(s.get("port") or 995),
                    use_ssl=bool(s.get("use_ssl", True)), username=s["username"],
                    password=pw, delete_from_server=bool(s.get("delete_from_server")))
    tank = Tank()
    tank.purge_expired()
    try:
        p, t = check_once(cfg, tank, log)
        log(f"auto-once完了: 処理{p}件 / タンク{t}件")
        return 0
    except Exception as e:
        log(f"auto-onceエラー: {e}")
        return 1

if __name__ == "__main__":
    import sys
    if "--auto-once" in sys.argv:
        raise SystemExit(auto_once())
    App().mainloop()
