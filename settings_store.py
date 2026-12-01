# -*- coding: utf-8 -*-
"""非秘密の設定だけをJSONに保存する。パスワードは絶対にここへ書かない。
パスワード保存は credential_store(DPAPI) の担当。"""
import json
import os

_FILE = "spam_tank_config.json"

def save_settings(data: dict, folder="."):
    safe = {k: data.get(k) for k in ("host", "port", "use_ssl", "username", "delete_from_server", "interval_min", "ui_mode", "last_check", "recv_stats")}
    with open(os.path.join(folder, _FILE), "w", encoding="utf-8") as f:
        json.dump(safe, f, ensure_ascii=False, indent=2)

def load_settings(folder="."):
    path = os.path.join(folder, _FILE)
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)
