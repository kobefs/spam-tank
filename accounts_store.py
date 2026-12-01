# -*- coding: utf-8 -*-
"""
複数メールアカウントの保存。
秘密情報はここに書かない: 保存するのは名前・ホスト・ポート・SSL・ユーザー名・削除可否だけ。
パスワードは credential_store がアカウント別ファイル(credentials_<id>.json)でDPAPI暗号化する。
"""
import json
import os
import uuid

_FILE = "accounts.json"
_FIELDS = ("id", "name", "host", "port", "use_ssl", "username", "delete_from_server")

def credential_file(account_id):
    return "credentials.dpapi.json" if account_id == "default" else f"credentials_{account_id}.json"

def load_accounts(folder="."):
    path = os.path.join(folder, _FILE)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    # 旧形式(単一アカウント設定)からの移行
    legacy = os.path.join(folder, "spam_tank_config.json")
    if os.path.exists(legacy):
        with open(legacy, encoding="utf-8") as f:
            s = json.load(f)
        if s.get("host") or s.get("username"):
            return [{"id": "default", "name": "メイン", "host": s.get("host", ""),
                     "port": int(s.get("port") or 995), "use_ssl": bool(s.get("use_ssl", True)),
                     "username": s.get("username", ""),
                     "delete_from_server": bool(s.get("delete_from_server"))}]
    return []

def save_accounts(accounts, folder="."):
    safe = [{k: a.get(k) for k in _FIELDS} for a in accounts]
    with open(os.path.join(folder, _FILE), "w", encoding="utf-8") as f:
        json.dump(safe, f, ensure_ascii=False, indent=2)

def new_id():
    return uuid.uuid4().hex[:8]
