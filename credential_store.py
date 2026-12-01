# -*- coding: utf-8 -*-
"""
パスワード保存は平文禁止。保存する場合のみ、Windows DPAPI で暗号化する。
- 既定は保存しない(このモジュールを使わない)
- DPAPIは同一Windowsユーザーのみ復号できるため、ファイルをコピーしても読めない
- Windows以外では保存機能自体を無効にする
"""
import base64
import json
import os
import sys

_FILE = "credentials.dpapi.json"

def _dpapi(data: bytes, protect: bool) -> bytes:
    if sys.platform != "win32":
        raise RuntimeError("パスワード保存(DPAPI)はWindows専用です")
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = DATA_BLOB()
    fn = (ctypes.windll.crypt32.CryptProtectData if protect
          else ctypes.windll.crypt32.CryptUnprotectData)
    if not fn(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)):
        raise RuntimeError("DPAPI処理に失敗しました")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)

def save_password(password: str, folder=".", file_name=None):
    blob = _dpapi(password.encode("utf-8"), protect=True)
    with open(os.path.join(folder, file_name or _FILE), "w", encoding="utf-8") as f:
        json.dump({"dpapi": base64.b64encode(blob).decode()}, f)

def load_password(folder=".", file_name=None):
    path = os.path.join(folder, file_name or _FILE)
    if not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8") as f:
        blob = base64.b64decode(json.load(f)["dpapi"])
    return _dpapi(blob, protect=False).decode("utf-8")

def forget_password(folder=".", file_name=None):
    path = os.path.join(folder, file_name or _FILE)
    if os.path.exists(path):
        os.remove(path)

def saved_exists(folder=".", file_name=None):
    return os.path.exists(os.path.join(folder, file_name or _FILE))
