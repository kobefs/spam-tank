# -*- coding: utf-8 -*-
"""
迷惑メールタンク - 判定エンジン / タンク保存 / POP3クライアント
方針:
- フィルター(消す)ではなくタンク(保留槽)。怪しいメールはタンクに分離し、救済できる。
- 既定ではサーバから削除しない。削除は明示設定 delete_from_server=True の時だけ。
- 常駐ポーリングには安全装置: STOPファイル、最小間隔、最大サイクル、連続エラーで自動停止。
"""
import math
import os
import poplib
import re
import sqlite3
from contextlib import closing
import time
from dataclasses import dataclass, field
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr

STOP_FILE = "STOP_TANK"
MIN_INTERVAL_SEC = 60          # これ未満のポーリング間隔は受け付けない
MAX_CONSECUTIVE_ERRORS = 3     # 連続エラーがこの回数で自動停止
DEFAULT_KEEP_DAYS = 15         # タンク保持日数(テクノマリンの保持15日が原型)

# ---------------- 判定: ルール層 ----------------
SPAM_PHRASES = [
    ("当選", 18), ("無料で受け取", 14), ("口座が停止", 22), ("口座確認", 16),
    ("本人確認を完了", 16), ("緊急のお知らせ", 10), ("今すぐクリック", 16),
    ("パスワードを入力", 20), ("クレジットカード番号", 18), ("未払い料金", 16),
    ("当選金", 20), ("高収入", 12), ("副業で月", 12), ("ビットコイン", 8),
    ("winner", 14), ("lottery", 16), ("verify your account", 18),
    ("password", 8), ("urgent action", 14), ("crypto", 8),
]
HAM_HINTS = [
    ("請求書", -6), ("納品", -6), ("会議", -5), ("打ち合わせ", -6),
    ("お世話になっております", -10), ("よろしくお願い", -6),
]

URL_RE = re.compile(r"https?://[^\s<>\"']+")
IP_URL_RE = re.compile(r"https?://\d{1,3}(?:\.\d{1,3}){3}")
DANGEROUS_EXT = (".exe", ".scr", ".bat", ".cmd", ".js", ".vbs", ".zip", ".iso")

# ---------------- 判定: 文字n-gram 簡易ベイズ層 ----------------
_TRAIN_SPAM = [
    "おめでとうございます当選しました当選金を受け取るには口座確認が必要です今すぐクリックして本人確認を完了してください",
    "緊急のお知らせ口座が停止されますパスワードを入力して本人確認を行ってください未払い料金が発生しています",
    "無料で高収入副業で月100万円ビットコイン投資で確実に稼げます今だけ限定登録はこちら",
    "winner lottery verify your account urgent action required click now password confirmation",
]
_TRAIN_HAM = [
    "お世話になっております来週の打ち合わせの日程についてご連絡します請求書を添付しましたのでご確認ください",
    "納品書と請求書をお送りします今月もよろしくお願いいたします会議の議事録を共有します",
    "meeting schedule invoice delivery note thank you for your business please find attached",
]

def _ngrams(text, n=3):
    t = re.sub(r"\s+", "", text.lower())
    return [t[i:i+n] for i in range(max(0, len(t)-n+1))]

class NGramBayes:
    def __init__(self):
        self.spam_counts, self.ham_counts = {}, {}
        self.spam_total = self.ham_total = 0
        for s in _TRAIN_SPAM:
            for g in _ngrams(s):
                self.spam_counts[g] = self.spam_counts.get(g, 0) + 1
                self.spam_total += 1
        for s in _TRAIN_HAM:
            for g in _ngrams(s):
                self.ham_counts[g] = self.ham_counts.get(g, 0) + 1
                self.ham_total += 1
        self.vocab = set(self.spam_counts) | set(self.ham_counts)

    def spam_probability(self, text):
        """0..1 を返す。学習が薄いのでルール層の補助として使う。"""
        grams = [g for g in _ngrams(text) if g in self.vocab]
        if not grams:
            return 0.5
        v = max(1, len(self.vocab))
        ls = lh = 0.0
        for g in grams:
            ls += math.log((self.spam_counts.get(g, 0) + 1) / (self.spam_total + v))
            lh += math.log((self.ham_counts.get(g, 0) + 1) / (self.ham_total + v))
        # ログ尤度差をシグモイドで確率風に変換
        diff = (ls - lh) / max(1, len(grams)) * 10
        return 1 / (1 + math.exp(-diff))

_BAYES = NGramBayes()

# ---------------- 判定本体 ----------------
@dataclass
class Verdict:
    score: int                 # 0..100 高いほど迷惑らしい
    to_tank: bool
    reasons: list = field(default_factory=list)

def judge(raw_bytes: bytes) -> Verdict:
    msg = BytesParser(policy=policy.default).parsebytes(raw_bytes)
    subject = str(msg.get("Subject", ""))
    from_name, from_addr = parseaddr(str(msg.get("From", "")))
    body = ""
    try:
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain":
                    body += part.get_content() if hasattr(part, "get_content") else ""
        else:
            body = msg.get_content() if hasattr(msg, "get_content") else ""
    except Exception:
        body = ""
    text = subject + "\n" + body
    score = 0
    reasons = []

    # 認証層: ヘッダに fail が明記されている場合は強く効かせる
    auth = (str(msg.get("Authentication-Results", "")) + str(msg.get("Received-SPF", ""))).lower()
    if "spf=fail" in auth or "dkim=fail" in auth or "dmarc=fail" in auth:
        score += 25; reasons.append("認証失敗(SPF/DKIM/DMARC fail)")
    # 表示名とアドレスの不整合っぽさ(有名ブランド名を名乗り別ドメイン)
    if from_name and "@" in from_name:
        score += 10; reasons.append("表示名にアドレス様文字列")

    # ルール層
    for phrase, w in SPAM_PHRASES:
        if phrase.lower() in text.lower():
            score += w; reasons.append(f"迷惑フレーズ:{phrase}")
    for phrase, w in HAM_HINTS:
        if phrase in text:
            score += w; reasons.append(f"通常ヒント:{phrase}")

    urls = URL_RE.findall(text)
    if len(urls) >= 3:
        score += 10; reasons.append(f"URL多数({len(urls)})")
    if any(IP_URL_RE.search(u) for u in urls):
        score += 18; reasons.append("IPアドレス直書きURL")
    for part in msg.walk():
        fn = (part.get_filename() or "").lower()
        if fn.endswith(DANGEROUS_EXT):
            score += 15; reasons.append(f"添付:{fn}")

    # ベイズ層(補助): 確率を最大±15点に丸めて加算
    p = _BAYES.spam_probability(text)
    adj = int((p - 0.5) * 30)
    if adj:
        score += adj; reasons.append(f"n-gramベイズ寄与:{adj:+d}(p={p:.2f})")

    score = max(0, min(100, score))
    return Verdict(score=score, to_tank=score >= 35, reasons=reasons)

# ---------------- タンク保存層 ----------------
class Tank:
    def __init__(self, db_path="spam_tank.db"):
        self.db_path = db_path
        with closing(sqlite3.connect(db_path)) as con, con:
            con.execute("""CREATE TABLE IF NOT EXISTS tank(
                id INTEGER PRIMARY KEY, uidl TEXT, subject TEXT, sender TEXT,
                score INTEGER, reasons TEXT, raw BLOB, status TEXT DEFAULT 'in_tank',
                created_at REAL)""")
            con.execute("CREATE TABLE IF NOT EXISTS seen(uidl TEXT PRIMARY KEY)")

    def add(self, uidl, raw_bytes, verdict):
        msg = BytesParser(policy=policy.default).parsebytes(raw_bytes)
        with closing(sqlite3.connect(self.db_path)) as con, con:
            cur = con.execute(
                "INSERT INTO tank(uidl,subject,sender,score,reasons,raw,created_at) VALUES(?,?,?,?,?,?,?)",
                (uidl, str(msg.get("Subject", "")), str(msg.get("From", "")),
                 verdict.score, " / ".join(verdict.reasons), raw_bytes, time.time()))
            return cur.lastrowid

    def list_tank(self):
        with closing(sqlite3.connect(self.db_path)) as con, con:
            return con.execute(
                "SELECT id,subject,sender,score,reasons,created_at FROM tank WHERE status='in_tank' ORDER BY id DESC").fetchall()

    def rescue(self, tank_id):
        with closing(sqlite3.connect(self.db_path)) as con, con:
            con.execute("UPDATE tank SET status='rescued' WHERE id=?", (tank_id,))

    def search(self, query):
        """メール検索画面用: 件名・差出人・理由・本文(raw)から部分一致で探す。"""
        q = (query or "").lower()
        with closing(sqlite3.connect(self.db_path)) as con, con:
            rows = con.execute(
                "SELECT id,subject,sender,score,reasons,created_at,raw FROM tank WHERE status='in_tank' ORDER BY id DESC").fetchall()
        out = []
        for r in rows:
            hay = (str(r[1]) + " " + str(r[2]) + " " + str(r[4]) + " " + r[6].decode("utf-8", errors="ignore")).lower()
            if not q or q in hay:
                out.append(r[:6])
        return out

    def get_raw(self, tank_id):
        with closing(sqlite3.connect(self.db_path)) as con, con:
            row = con.execute("SELECT raw FROM tank WHERE id=?", (tank_id,)).fetchone()
            return row[0] if row else None

    def detail(self, tank_id):
        """プレビュー用: 1件分の表示情報(件名・差出人・日時・理由・本文テキスト)を返す。"""
        raw = self.get_raw(tank_id)
        if raw is None:
            return None
        with closing(sqlite3.connect(self.db_path)) as con, con:
            row = con.execute(
                "SELECT subject,sender,score,reasons,created_at FROM tank WHERE id=?",
                (tank_id,)).fetchone()
        msg = BytesParser(policy=policy.default).parsebytes(raw)
        body = ""
        try:
            part = msg.get_body(preferencelist=("plain", "html")) if msg.is_multipart() or True else None
            if part is not None:
                body = part.get_content()
                if not isinstance(body, str):
                    body = str(body)
        except Exception:
            body = ""
        if not body:
            body = raw.decode("utf-8", errors="ignore")
        import datetime as _dt
        return {"subject": row[0], "sender": row[1], "score": row[2], "reasons": row[3],
                "date": str(msg.get("Date", "")),
                "created": _dt.datetime.fromtimestamp(row[4]).strftime("%Y-%m-%d %H:%M"),
                "body": body}

    def discard(self, tank_id):
        """迷惑メールとして確定し、タンクから完全に削除する。"""
        with closing(sqlite3.connect(self.db_path)) as con, con:
            cur = con.execute("DELETE FROM tank WHERE id=? AND status='in_tank'", (tank_id,))
            return cur.rowcount

    def count(self):
        with closing(sqlite3.connect(self.db_path)) as con, con:
            return con.execute("SELECT COUNT(*) FROM tank WHERE status='in_tank'").fetchone()[0]

    def restore_to_eml(self, tank_id, out_dir="restored"):
        """戻せる方式: POPはサーバへ再アップロードできないため、
        タンクに保持した原文を .eml で書き出してメールソフトへ取り込める形で戻す。
        あわせて status を rescued にし、二重に戻さない。"""
        raw = self.get_raw(tank_id)
        if raw is None:
            return None
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, f"tank_{tank_id}.eml")
        with open(path, "wb") as f:
            f.write(raw)
        self.rescue(tank_id)
        return path

    def purge_expired(self, keep_days=DEFAULT_KEEP_DAYS):
        cutoff = time.time() - keep_days * 86400
        with closing(sqlite3.connect(self.db_path)) as con, con:
            cur = con.execute("DELETE FROM tank WHERE status='in_tank' AND created_at<?", (cutoff,))
            return cur.rowcount

    def mark_seen(self, uidl):
        with closing(sqlite3.connect(self.db_path)) as con, con:
            con.execute("INSERT OR IGNORE INTO seen VALUES(?)", (uidl,))

    def is_seen(self, uidl):
        with closing(sqlite3.connect(self.db_path)) as con, con:
            return con.execute("SELECT 1 FROM seen WHERE uidl=?", (uidl,)).fetchone() is not None

# ---------------- POP3層 ----------------
@dataclass
class PopConfig:
    host: str
    port: int = 995
    use_ssl: bool = True
    username: str = ""
    password: str = ""
    delete_from_server: bool = False   # 既定OFF。タンク行きでもサーバからは消さない
    interval_sec: int = 300
    max_cycles: int = 100              # 上限を超えたら自動停止

def check_once(cfg: PopConfig, tank: Tank, log=lambda s: None):
    """1回だけチェックする。戻り値: (処理数, タンク行き数)"""
    if cfg.interval_sec < MIN_INTERVAL_SEC:
        raise ValueError(f"ポーリング間隔は{MIN_INTERVAL_SEC}秒以上にしてください")
    conn = poplib.POP3_SSL(cfg.host, cfg.port, timeout=30) if cfg.use_ssl else poplib.POP3(cfg.host, cfg.port, timeout=30)
    try:
        conn.user(cfg.username); conn.pass_(cfg.password)
        _, uidl_lines, _ = conn.uidl()
        processed = tanked = 0
        for line in uidl_lines:
            parts = line.decode(errors="ignore").split()
            if len(parts) < 2:
                continue
            num, uidl = int(parts[0]), parts[1]
            if tank.is_seen(uidl):
                continue
            # まずヘッダだけ(TOP 0)で一次判定し、怪しい時だけ本文を取得
            _, top_lines, _ = conn.top(num, 0)
            head_raw = b"\r\n".join(top_lines) + b"\r\n\r\n"
            head_verdict = judge(head_raw)
            if head_verdict.to_tank:
                _, msg_lines, _ = conn.retr(num)
                raw = b"\r\n".join(msg_lines)
                v = judge(raw)
                tank.add(uidl, raw, v); tanked += 1
                log(f"タンクへ: score={v.score} {v.reasons}")
                if cfg.delete_from_server:
                    conn.dele(num); log("サーバから削除(設定ON)")
            tank.mark_seen(uidl); processed += 1
        return processed, tanked
    finally:
        try: conn.quit()
        except Exception: pass

def run_polling(cfg: PopConfig, tank: Tank, log=lambda s: None, should_stop=lambda: False):
    """安全装置付きポーリング: STOPファイル / 最大サイクル / 連続エラー自動停止。"""
    errors = 0
    for cycle in range(1, cfg.max_cycles + 1):
        if should_stop() or os.path.exists(STOP_FILE):
            log("停止信号で終了"); return
        try:
            p, t = check_once(cfg, tank, log)
            errors = 0
            log(f"[{cycle}/{cfg.max_cycles}] 処理{p}件 タンク{t}件")
        except Exception as e:
            errors += 1
            log(f"エラー({errors}/{MAX_CONSECUTIVE_ERRORS}): {e}")
            if errors >= MAX_CONSECUTIVE_ERRORS:
                log("連続エラーのため自動停止"); return
        # 割り込み可能な待機
        waited = 0
        while waited < cfg.interval_sec:
            if should_stop() or os.path.exists(STOP_FILE):
                log("停止信号で終了"); return
            time.sleep(1); waited += 1
    log("最大サイクル到達のため自動停止")
