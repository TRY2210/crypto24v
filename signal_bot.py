"""هر ساعت: سیگنال رسیدن حجم ۲۴ ساعته به میانگین روزانه ۳۰ روزه، تکرار با رشد حجم و اعلام دو برابر شدن.

کنار cmc_volume.py قرار می‌گیرد و از همان توابع استفاده می‌کند.
"""
import html
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import requests

import cmc_volume as cmc

# ---------- تنظیمات ----------
TRIGGER = 1.0            # حجم ۲۴ ساعته ÷ میانگین: از این عدد سیگنال بده
REARM = 0.8              # زیر این عدد همه چیز صفر می‌شود و چرخه از اول شروع می‌شود
STEP2 = 1.3              # سیگنال دوم: حجم ۳۰٪ بالاتر از سیگنال اول
STEP3 = 1.2              # سیگنال سوم: حجم ۲۰٪ بالاتر از سیگنال دوم
DOUBLE = 2.0             # یک بار اعلام جدا وقتی حجم دو برابر میانگین شد
MIN_AVG = 1_000_000      # ارزهای با میانگین روزانه کمتر از این (دلار) نادیده گرفته می‌شوند
STATE = Path("state.json")


def is_stable(q):
    price, week = q.get("price"), q.get("percent_change_7d")
    return price is not None and week is not None and abs(price - 1) < 0.02 and abs(week) < 1


def reached(value, target):
    return value >= target * (1 - 1e-9)


def find_signals(coins, state):
    """state برای هر ارز:
    True  = آماده سیگنال اول
    False = بالای میانگین است ولی حجم مبنا هنوز ثبت نشده
    dict  = count تعداد پیام‌ها، level مرحله (۱ تا ۳)، base حجم مبنا، x2 دو برابر اعلام شده
    """
    signals, new_state = [], dict(state)
    for coin, row in zip(coins, cmc.build_rows(coins)):
        q = cmc.usd_quote(coin)
        if not row["avg"] or row["v24"] is None or row["new"] or is_stable(q):
            continue
        key, v24 = str(coin["id"]), row["v24"]
        ratio = v24 / row["avg"]
        old = state.get(key)
        if ratio < REARM:                       # صفر شدن همه شمارنده‌ها
            new_state[key] = True
            continue
        double = reached(ratio, DOUBLE)
        send_it = fire = False
        if isinstance(old, dict):
            rec = dict(old)
            if rec["level"] == 1 and reached(v24, rec["base"] * STEP2):
                rec["level"] = 3 if reached(v24, rec["base"] * STEP2 * STEP3) else 2
                rec["base"], send_it = v24, True
            elif rec["level"] == 2 and reached(v24, rec["base"] * STEP3):
                rec["level"], rec["base"], send_it = 3, v24, True
            if double and not rec["x2"]:
                rec["x2"] = fire = send_it = True
            send_it = send_it and row["avg"] >= MIN_AVG
            rec["count"] += send_it
        elif reached(ratio, TRIGGER):
            rec = {"count": int(old is False), "level": 1, "base": v24, "x2": double}
            if old is True and row["avg"] >= MIN_AVG:
                rec["count"], send_it, fire = 1, True, double
        else:
            if old is None:
                new_state[key] = True
            continue
        new_state[key] = rec
        if send_it:
            signals.append({**row, "ratio": ratio, "count": rec["count"], "fire": fire,
                            "change": q.get("percent_change_24h")})
    # تکراری‌ها و دو برابرها بالای لیست
    signals.sort(key=lambda s: (s["fire"], s["count"], s["ratio"]), reverse=True)
    return signals, new_state


def is_important(s):
    return s["fire"] or s["count"] > 1


def format_signal(s):
    change = f"{s['change']:+.1f}%" if s["change"] is not None else "—"
    line = f"{html.escape(s['symbol'])} | {s['ratio']:.2f}x | {change} | {s['v24'] / 1e6:,.1f}M$"
    if not is_important(s):
        return line
    n = s["count"]
    tag = ("🔥 " if s["fire"] else "📈 ") + ({2: "2nd ", 3: "3rd "}.get(n, f"{n}th ") if n > 1 else "")
    return f"<b>{tag}{line}</b>"


def build_messages(signals, now, size=40):
    messages = []
    for i in range(0, len(signals), size):
        part = signals[i:i + size]
        top = [format_signal(s) for s in part if is_important(s)]
        first = [format_signal(s) for s in part if not is_important(s)]
        blocks = [now]
        if top:
            blocks.append("⭐ تکرار و دو برابر\n" + "\n".join(top))
        if first:
            blocks.append("🔔 سیگنال اول\n" + "\n".join(first))
        messages.append("\n\n".join(blocks))
    return messages


def send(token, chat_id, text):
    try:
        requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                      data={"chat_id": chat_id, "text": text, "parse_mode": "HTML"}, timeout=60).raise_for_status()
    except requests.RequestException as e:
        # خطا بدون آدرس چاپ می‌شود تا توکن لو نرود
        sys.exit(f"ارسال تلگرام ناموفق بود: {type(e).__name__}")


def main():
    missing = [n for n in ("CMC_API_KEY", "SIGNAL_BOT_TOKEN", "SIGNAL_CHAT_ID") if not os.environ.get(n)]
    if missing:
        sys.exit("این متغیرها تنظیم نشده‌اند: " + ", ".join(missing))
    token, chat_id = os.environ["SIGNAL_BOT_TOKEN"], os.environ["SIGNAL_CHAT_ID"]

    first_run = not STATE.exists()
    state = {} if first_run else json.loads(STATE.read_text())
    signals, new_state = find_signals(cmc.fetch(os.environ["CMC_API_KEY"]), state)
    now = datetime.now(cmc.TEHRAN).strftime("%Y-%m-%d %H:%M")

    if first_run:
        send(token, chat_id, f"✅ ربات سیگنال فعال شد ({now}). از اجرای بعدی، عبور از میانگین اعلام می‌شود.")
    for message in build_messages(signals, now):
        send(token, chat_id, message)

    STATE.write_text(json.dumps(new_state, sort_keys=True))
    print(f"{len(signals)} سیگنال")


if __name__ == "__main__":
    main()
