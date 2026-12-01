# -*- coding: utf-8 -*-
"""
Windowsタスクスケジューラ登録。
自動モードの実体は「EXEを --auto-once で定期起動して1回チェックして終了」。
常駐させないため、暴走リスクとPC負荷を最小化できる。
"""
import os
import subprocess
import sys

TASK_NAME = "SpamTankAutoCheck"

def auto_command():
    """タスクから起動するコマンド文字列を作る。"""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --auto-once'
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "spam_tank.py")
    return f'"{sys.executable}" "{script}" --auto-once'

def build_schtasks_args(schedule="HOURLY1", task_name=TASK_NAME):
    if schedule == "HOURLY1":
        sc = ["/SC", "HOURLY", "/MO", "1"]
    elif schedule == "HOURLY3":
        sc = ["/SC", "HOURLY", "/MO", "3"]
    elif schedule == "DAILY9":
        sc = ["/SC", "DAILY", "/ST", "09:00"]
    else:
        raise ValueError(f"未知のスケジュール: {schedule}")
    return ["schtasks", "/Create", "/TN", task_name, "/TR", auto_command(), *sc, "/F"]

def register_task(schedule="HOURLY1", task_name=TASK_NAME):
    if sys.platform != "win32":
        raise RuntimeError("タスク登録はWindows専用です")
    args = build_schtasks_args(schedule, task_name)
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError((r.stdout + r.stderr).strip() or "schtasks登録に失敗しました")
    return args

def unregister_task(task_name=TASK_NAME):
    if sys.platform != "win32":
        raise RuntimeError("タスク登録はWindows専用です")
    r = subprocess.run(["schtasks", "/Delete", "/TN", task_name, "/F"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError((r.stdout + r.stderr).strip() or "schtasks削除に失敗しました")

def task_exists(task_name=TASK_NAME):
    if sys.platform != "win32":
        return False
    r = subprocess.run(["schtasks", "/Query", "/TN", task_name],
                       capture_output=True, text=True)
    return r.returncode == 0
