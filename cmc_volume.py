"""میانگین حجم معاملات روزانه (حجم ۳۰ روزه تقسیم بر ۳۰) برای ارزهای برتر کوین‌مارکت‌کپ.

خروجی‌ها در پوشه site ساخته می‌شوند: index.html و volume.csv
اگر TELEGRAM_BOT_TOKEN و TELEGRAM_CHAT_ID تنظیم شده باشند، خلاصه و فایل CSV هم به تلگرام می‌رود.
"""
import csv
import html
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

# ---------- تنظیمات ----------
TOP_N = 1600
SORT_BY = "market_cap"   # ۱۶۰۰ ارز اول بر اساس مارکت‌کپ. برای رتبه حجم ماهانه: "volume_30d"
MIN_AVG_FOR_ALERT = 1_000_000   # در پیام تلگرام فقط ارزهایی با میانگین بالای این عدد (دلار)

API_URL = "https://pro-api.coinmarketcap.com/v3/cryptocurrency/listings/latest"
OUT = Path("site")
TEHRAN = timezone(timedelta(hours=3, minutes=30))


def usd_quote(coin):
    """بخش دلاری قیمت را برمی‌گرداند (API آن را به شکل لیست یا دیکشنری می‌دهد)."""
    quote = coin["quote"]
    if isinstance(quote, dict):
        return quote["USD"]
    for item in quote:
        if item.get("symbol") == "USD":
            return item
    return quote[0]


def fetch(api_key):
    params = {"start": 1, "limit": TOP_N, "convert": "USD",
              "sort": SORT_BY, "aux": "cmc_rank,date_added,volume_30d"}
    headers = {"X-CMC_PRO_API_KEY": api_key, "Accept": "application/json"}
    for attempt in range(3):
        r = requests.get(API_URL, params=params, headers=headers, timeout=60)
        if r.status_code == 200:
            return r.json()["data"]
        if r.status_code != 429 and r.status_code < 500:
            break
        time.sleep(20 * (attempt + 1))
    sys.exit(f"خطای API: {r.status_code} {r.text[:500]}")


def build_rows(coins):
    now = datetime.now(timezone.utc)
    rows = []
    for position, coin in enumerate(coins, 1):
        q = usd_quote(coin)
        v30, v24 = q.get("volume_30d"), q.get("volume_24h")
        avg = v30 / 30 if v30 is not None else None
        ratio = v24 / avg if avg and v24 is not None else None
        added = coin.get("date_added")
        is_new = bool(added) and now - datetime.fromisoformat(added.replace("Z", "+00:00")) < timedelta(days=30)
        rows.append({
            "rank": coin.get("cmc_rank") or position,
            "symbol": coin["symbol"],
            "name": coin["name"],
            "v30": round(v30) if v30 is not None else None,
            "avg": round(avg) if avg is not None else None,
            "v24": round(v24) if v24 is not None else None,
            "ratio": round(ratio, 2) if ratio is not None else None,
            "new": is_new,
        })
    if rows and all(r["v30"] is None for r in rows):
        sys.exit("فیلد volume_30d در پاسخ API نبود. متن این خطا را برای رفع اشکال بفرستید.")
    return rows


def safe_cell(text):
    # جلوگیری از اجرای فرمول در اکسل با نام‌های مشکوک
    return "'" + text if text.startswith(("=", "+", "-", "@")) else text


def write_csv(rows, path):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["Rank", "Symbol", "Name", "Volume 30d (USD)", "Avg daily volume (USD)",
                    "Volume 24h (USD)", "24h / Avg", "Listed < 30d"])
        for r in rows:
            w.writerow([r["rank"], safe_cell(r["symbol"]), safe_cell(r["name"]), r["v30"],
                        r["avg"], r["v24"], r["ratio"], "yes" if r["new"] else ""])


PAGE = """<!doctype html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>میانگین حجم روزانه ارزها</title>
<style>
 body{font-family:Tahoma,sans-serif;margin:16px;background:#fff;color:#111}
 input,a.btn{padding:8px;font-size:14px;border:1px solid #bbb;border-radius:6px}
 a.btn{text-decoration:none;color:#111;display:inline-block}
 .wrap{overflow-x:auto;margin-top:12px}
 table{border-collapse:collapse;width:100%;font-size:13px}
 th,td{border-bottom:1px solid #ddd;padding:6px 8px;text-align:right;white-space:nowrap}
 th{cursor:pointer;background:#f3f3f3;position:sticky;top:0}
 td.n{direction:ltr}
</style>
</head>
<body>
<h2>میانگین حجم معاملات روزانه (۳۰ روزه)</h2>
<p>آخرین به‌روزرسانی: __UPDATED__ (تهران) · منبع داده: CoinMarketCap<br>
ستاره (*) یعنی کمتر از ۳۰ روز از ثبت ارز گذشته و میانگین آن کمتر از واقع است.</p>
<input id="q" placeholder="جست‌وجوی نماد یا نام">
<a class="btn" href="volume.csv" download>دانلود CSV (اکسل)</a>
<div class="wrap"><table><thead><tr id="head"></tr></thead><tbody id="body"></tbody></table></div>
<script>
const data = __DATA__;
const cols = [["rank","رتبه"],["symbol","نماد"],["name","نام"],["avg","میانگین روزانه $"],
              ["v24","حجم ۲۴ ساعت $"],["ratio","۲۴ساعت ÷ میانگین"],["v30","حجم ۳۰ روزه $"]];
let key = "rank", dir = 1;
const fmt = (k, v) => v === null ? "—" : (k === "avg" || k === "v24" || k === "v30") ? v.toLocaleString("en-US") : v;
function draw(){
  const q = document.getElementById("q").value.trim().toLowerCase();
  const list = data.filter(r => !q || (r.symbol + " " + r.name).toLowerCase().includes(q));
  list.sort((a, b) => {
    if (a[key] === null) return 1;
    if (b[key] === null) return -1;
    return (a[key] > b[key] ? 1 : a[key] < b[key] ? -1 : 0) * dir;
  });
  const body = document.getElementById("body");
  body.textContent = "";
  for (const r of list) {
    const tr = body.insertRow();
    for (const [k] of cols) {
      const td = tr.insertCell();
      td.className = "n";
      td.textContent = fmt(k, r[k]) + (k === "symbol" && r.new ? " *" : "");
    }
  }
}
for (const [k, label] of cols) {
  const th = document.createElement("th");
  th.textContent = label;
  th.onclick = () => { dir = key === k ? -dir : (k === "rank" || k === "symbol" || k === "name" ? 1 : -1); key = k; draw(); };
  document.getElementById("head").appendChild(th);
}
document.getElementById("q").oninput = draw;
draw();
</script>
</body>
</html>
"""


def write_html(rows, path, updated):
    data = json.dumps(rows, ensure_ascii=False).replace("<", "\\u003c")
    path.write_text(PAGE.replace("__UPDATED__", html.escape(updated)).replace("__DATA__", data),
                    encoding="utf-8")


def telegram_message(rows, updated):
    hot = [r for r in rows if r["ratio"] is not None and r["avg"] >= MIN_AVG_FOR_ALERT and not r["new"]]
    hot.sort(key=lambda r: r["ratio"], reverse=True)
    lines = [f"📊 حجم ۲۴ ساعته نسبت به میانگین ۳۰ روزه\n{updated}\n"]
    lines += [f"{r['symbol']}: {r['ratio']} برابر | میانگین {r['avg'] / 1e6:,.1f}M$" for r in hot[:20]]
    return "\n".join(lines)


def send_telegram(token, chat_id, message, csv_path):
    base = f"https://api.telegram.org/bot{token}"
    try:
        r = requests.post(f"{base}/sendMessage", data={"chat_id": chat_id, "text": message}, timeout=60)
        r.raise_for_status()
        with csv_path.open("rb") as f:
            r = requests.post(f"{base}/sendDocument", data={"chat_id": chat_id},
                              files={"document": ("volume.csv", f)}, timeout=120)
            r.raise_for_status()
    except requests.RequestException as e:
        # متن خطا چاپ نمی‌شود چون توکن ربات داخل آدرس است
        print("ارسال تلگرام ناموفق بود:", type(e).__name__)


def main():
    api_key = os.environ.get("CMC_API_KEY")
    if not api_key:
        sys.exit("متغیر CMC_API_KEY تنظیم نشده است.")
    rows = build_rows(fetch(api_key))
    updated = datetime.now(TEHRAN).strftime("%Y-%m-%d %H:%M")
    OUT.mkdir(exist_ok=True)
    write_csv(rows, OUT / "volume.csv")
    write_html(rows, OUT / "index.html", updated)
    print(f"{len(rows)} ارز ذخیره شد.")

    token, chat_id = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if token and chat_id:
        send_telegram(token, chat_id, telegram_message(rows, updated), OUT / "volume.csv")


if __name__ == "__main__":
    main()
