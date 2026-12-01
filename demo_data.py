# -*- coding: utf-8 -*-
"""Demo sample messages (no real account needed)."""

def _mail(subject, sender, body, extra=""):
    head = "From: " + sender + "\r\nSubject: " + subject + "\r\n" + extra
    head += "Content-Type: text/plain; charset=utf-8\r\n\r\n"
    return (head + body).encode("utf-8")

DEMO_MESSAGES = []
DEMO_MESSAGES.append(_mail(
    "緊急のお知らせ 口座が停止されます",
    "Amazon Security <alert@203.0.113.9.example>",
    "本人確認を完了しないと口座が停止されます。今すぐクリックしてパスワードを入力してください。 http://203.0.113.9/login http://203.0.113.9/verify http://203.0.113.9/auth",
    "Authentication-Results: spf=fail dkim=fail\r\n"))
DEMO_MESSAGES.append(_mail(
    "当選しました 当選金1000万円",
    "Lucky <winner@prize.example>",
    "おめでとうございます、あなたが当選しました。当選金を受け取るには口座確認が必要です。無料で受け取れます。"))
DEMO_MESSAGES.append(_mail(
    "請求書をお送りします 12月分",
    "取引先 経理 <keiri@partner.example.co.jp>",
    "お世話になっております。12月分の請求書と納品書をお送りします。ご確認のほど、よろしくお願いいたします。来週の打ち合わせでもご説明します。"))
DEMO_MESSAGES.append(_mail(
    "副業で月100万円",
    "Info <info@rich.example>",
    "高収入の副業です。ビットコイン投資で誰でも稼げます。登録はこちら http://rich.example/a http://rich.example/b http://rich.example/c"))
DEMO_MESSAGES.append(_mail(
    "会議の日程について",
    "同僚 <colleague@partner.example.co.jp>",
    "お世話になっております。会議の日程を来週に変更できますか。議事録も共有します。よろしくお願いいたします。"))
