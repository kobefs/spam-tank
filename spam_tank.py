# -*- coding: utf-8 -*-
"""
迷惑メールタンク - 試作UI (Tkinter)
売りは「フィルター(消す)」ではなく「タンク(溜めて分離する)」。
怪しいメールはタンク一覧に出て、救済/放置(保持日数で自動消去)ができる。
実行: python spam_tank.py
"""
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from credential_store import forget_password, load_password, save_password, saved_exists
from demo_data import DEMO_MESSAGES
from tank_engine import PopConfig, Tank, check_once, judge, run_polling

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("迷惑メールタンク (試作)")
        self.geometry("860x560")
        self.tank = Tank()
        self.stop_flag = threading.Event()
        self.worker = None
        self._build()

    def _build(self):
        cfg = ttk.LabelFrame(self, text="POP設定 (実サーバを使う場合)")
        cfg.pack(fill="x", padx=8, pady=6)
        self.host = self._field(cfg, "ホスト", 0, "pop.example.co.jp")
        self.user = self._field(cfg, "ユーザー", 1, "")
        self.pw = self._field(cfg, "パスワード", 2, "", show="*")
        self.delete_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(cfg, text="タンク行きはPOPサーバから削除して手元にキープする(戻す時は .eml で書き出し)",
                        variable=self.delete_var).grid(row=3, column=1, sticky="w", pady=2)
        # パスワードは丸見え・平文保存は禁止。入力欄はマスク、保存はDPAPI暗号化のみ
        self.save_pw_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(cfg, text="パスワードを保存する(Windows DPAPIで暗号化。平文では保存しない)",
                        variable=self.save_pw_var).grid(row=4, column=1, sticky="w", pady=2)
        if saved_exists():
            try:
                self.pw.set(load_password())
                self.save_pw_var.set(True)
            except Exception:
                pass

        bar = ttk.Frame(self); bar.pack(fill="x", padx=8)
        ttk.Button(bar, text="デモで試す", command=self.run_demo).pack(side="left", padx=2)
        ttk.Button(bar, text="1回チェック", command=self.run_once).pack(side="left", padx=2)
        ttk.Button(bar, text="監視開始", command=self.start_poll).pack(side="left", padx=2)
        ttk.Button(bar, text="停止", command=self.stop_poll).pack(side="left", padx=2)
        ttk.Button(bar, text="期限切れを流す(15日)", command=self.purge).pack(side="left", padx=2)

        search_bar = ttk.Frame(self); search_bar.pack(fill="x", padx=8)
        ttk.Label(search_bar, text="メール検索:").pack(side="left")
        self.query = tk.StringVar()
        ttk.Entry(search_bar, textvariable=self.query, width=36).pack(side="left", padx=4)
        ttk.Button(search_bar, text="検索", command=self.refresh).pack(side="left", padx=2)
        ttk.Button(search_bar, text="全表示", command=self.clear_search).pack(side="left", padx=2)

        mid = ttk.LabelFrame(self, text="タンクの中身 (POPから自動受信し、サーバから削除してここにキープ。戻すこともできる)")
        mid.pack(fill="both", expand=True, padx=8, pady=6)
        self.tree = ttk.Treeview(mid, columns=("score", "sender", "subject", "reasons"), show="headings", height=10)
        for col, w, label in [("score", 60, "スコア"), ("sender", 200, "差出人"),
                              ("subject", 220, "件名"), ("reasons", 340, "理由")]:
            self.tree.heading(col, text=label); self.tree.column(col, width=w)
        self.tree.pack(fill="both", expand=True)
        btns = ttk.Frame(mid); btns.pack(fill="x")
        ttk.Button(btns, text="選んだメールを戻す (.emlで書き出し)", command=self.restore).pack(side="right", padx=4, pady=4)
        ttk.Button(btns, text="選んだメールを救済する(通常メールだった)", command=self.rescue).pack(side="right", padx=4, pady=4)

        self.status = tk.StringVar(value="まずは「デモで試す」で動きを確認してください。サーバ削除は既定OFFです。")
        ttk.Label(self, textvariable=self.status, wraplength=840).pack(fill="x", padx=8, pady=4)
        self.refresh()

    def _field(self, parent, label, row, initial, show=None):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="e", padx=4, pady=2)
        var = tk.StringVar(value=initial)
        ttk.Entry(parent, textvariable=var, width=44, show=show or "").grid(row=row, column=1, sticky="w")
        return var

    def _config(self):
        # 保存ONの時だけDPAPI暗号化して保存。OFFなら保存ファイルを消す
        try:
            if self.save_pw_var.get() and self.pw.get():
                save_password(self.pw.get())
            elif not self.save_pw_var.get():
                forget_password()
        except Exception:
            pass
        return PopConfig(host=self.host.get().strip(), username=self.user.get().strip(),
                         password=self.pw.get(), delete_from_server=self.delete_var.get())

    def log(self, s):
        self.after(0, lambda: self.status.set(s))

    def run_demo(self):
        n = 0
        for i, raw in enumerate(DEMO_MESSAGES):
            v = judge(raw)
            if v.to_tank:
                self.tank.add(f"demo-{i}", raw, v); n += 1
        self.status.set(f"デモ完了: {len(DEMO_MESSAGES)}件中 {n}件がタンクに入りました。残りは通常メールとして通過扱いです。")
        self.refresh()

    def run_once(self):
        def job():
            try:
                p, t = check_once(self._config(), self.tank, self.log)
                self.log(f"チェック完了: 処理{p}件 / タンク{t}件")
            except Exception as e:
                self.log(f"エラー: {e}")
            self.after(0, self.refresh)
        threading.Thread(target=job, daemon=True).start()

    def start_poll(self):
        if self.worker and self.worker.is_alive():
            return
        self.stop_flag.clear()
        def job():
            run_polling(self._config(), self.tank, self.log, should_stop=self.stop_flag.is_set)
            self.after(0, self.refresh)
        self.worker = threading.Thread(target=job, daemon=True); self.worker.start()
        self.status.set("監視中です。「停止」ボタンか STOP_TANK ファイルで止まります。連続エラー3回/最大100サイクルでも自動停止します。")

    def stop_poll(self):
        self.stop_flag.set(); self.status.set("停止信号を出しました。")

    def purge(self):
        n = self.tank.purge_expired()
        self.status.set(f"保持期限(15日)を過ぎたタンク内メールを {n} 件流しました。")
        self.refresh()

    def rescue(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("救済", "タンク内のメールを選んでください。")
            return
        for item in sel:
            self.tank.rescue(int(item))
        self.refresh()

    def clear_search(self):
        self.query.set(""); self.refresh()

    def restore(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("戻す", "タンク内のメールを選んでください。")
            return
        paths = []
        for item in sel:
            p = self.tank.restore_to_eml(int(item))
            if p:
                paths.append(p)
        self.status.set("戻しました(POPは再投入できないため .eml で書き出し、メールソフトへ取り込めます): " + ", ".join(paths))
        self.refresh()

    def refresh(self):
        for item in self.tree.get_children():
            self.tree.delete(item)
        q = self.query.get().strip() if hasattr(self, "query") else ""
        rows = self.tank.search(q) if q else self.tank.list_tank()
        for row in rows:
            tid, subject, sender, score, reasons, _ = row
            self.tree.insert("", "end", iid=str(tid), values=(score, sender, subject, reasons))

if __name__ == "__main__":
    App().mainloop()
