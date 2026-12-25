"""هر ساعت: اگر حجم ۲۴ ساعته ارزی از پایین به میانگین روزانه ۳۰ روزه برسد، سیگنال می‌فرستد.

کنار cmc_volume.py قرار می‌گیرد و از همان توابع استفاده می‌کند.
"""
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import requests

import cmc_volume as cmc

# ---------- تنظیمات ----------
TRIGGER = 1.0            # حجم ۲۴ ساعته ÷ میانگین: از این عدد سیگنال بده
REARM = 0.8              # سیگنال بعدی همان ارز فقط بعد از اینکه زیر این عدد برگشت
MIN_AVG = 1_000_000      # ارزهای با میانگین روزانه کمتر از این (دلار) نادیده گرفته می‌شوند
STATE = Path("state.json")


def is_stable(q):
    price, week = q.get("price"), q.get("percent_change_7d")
    return price is not None and week is not None and abs(price - 1) < 0.02 and abs(week) < 1


def find_signals(coins, state):
    """state: شناسه ارز -> True یعنی آماده سیگنال (قبلاً زیر میانگین بوده)."""
    signals, new_state = [], dict(state)
    for coin, row in zip(coins, cmc.build_rows(coins)):
        q = cmc.usd_quote(coin)
        if not row["avg"] or row["v24"] is None or row["new"] or is_stable(q):
            continue
        key, ratio = str(coin["id"]), row["v24"] / row["avg"]
        if ratio >= TRIGGER:
            if state.get(key) and row["avg"] >= MIN_AVG:
                signals.append({**row, "ratio": ratio, "price": q.get("price"),
                                "change": q.get("percent_change_24h")})
            new_state[key] = False
        elif ratio < REARM or key not in state:
            new_state[key] = True
    signals.sort(key=lambda s: s["ratio"], reverse=True)
    return signals, new_state


def format_signal(s):
    price = f"{s['price']:.8g}$" if s["price"] is not None else "—"
    change = f"{s['change']:+.1f}%" if s["change"] is not None else "—"
    return (f"🔔 {s['symbol']} ({s['name']}) رتبه {s['rank']}\n"
            f"حجم ۲۴ساعت: {s['v24'] / 1e6:,.1f}M$ | میانگین: {s['avg'] / 1e6:,.1f}M$ | {s['ratio']:.2f} برابر\n"
            f"قیمت: {price} | تغییر ۲۴ساعت: {change}")


def send(token, chat_id, text):
    try:
        requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                      data={"chat_id": chat_id, "text": text}, timeout=60).raise_for_status()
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
    for i in range(0, len(signals), 15):   # هر پیام حداکثر ۱۵ ارز
        send(token, chat_id, now + "\n\n" + "\n\n".join(map(format_signal, signals[i:i + 15])))

    STATE.write_text(json.dumps(new_state, sort_keys=True))
    print(f"{len(signals)} سیگنال")


if __name__ == "__main__":
    main()
