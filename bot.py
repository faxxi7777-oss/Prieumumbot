import html
import json
import os
import random
import ssl
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import threading
import secrets
from datetime import datetime, timedelta

import telebot
from telebot.types import InlineKeyboardButton, InlineKeyboardMarkup

try:
    from flask import Flask, request, jsonify
    FLASK_AVAILABLE = True
except ImportError:
    FLASK_AVAILABLE = False

# ==================================================
# 👇 YAHAN APNA BOT TOKEN, ADMIN ID, CHANNEL DALO 👇
# ==================================================
BOT_TOKEN = "9146104384:AAFR3QmZtvXtHC9VuylyYG_dhSICGUZBMBk"
ADMIN_IDS = [7894641839]  # Multiple admins: [123, 456]

PROOF_CHANNEL_ID = "-1004427754848"
PROOF_BUY_URL = "https://t.me/YourBotUsername"
PROOF_CHANNEL_IMAGE = ""
API_PROVIDER_NAME = "JITU API"

RESELLER_API_URL = "https://adminpanels.to/api/reseller_v1.php"
RESELLER_API_KEY = "191c2a49a3ce01cd2b922d631b0f7502"
RESELLER_MASTER_KEY = "a7f3e8b2c9d1f4a6b8c2d5e9f1a3b6c8"
RESELLER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

USE_COLOR_STYLE = True
SUPPORT_USERNAME = "@jituconfigyt"
PROOF_URL = "https://t.me/jituconfigyt"
TUTORIAL_URL = "https://t.me/jituconfigyt"

TOP3_TARGET = 1500
TOP10_TARGET = 500

RESELLER_PLAN_PRICE = 149
RESELLER_DEFAULT_DISCOUNT = 20

# ==================================================
# INIT STATE
# ==================================================
bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")

admin_state = {}
pending_reset = {}
reset_wait_key = set()
reset_providers_cache = None
deposit_state = {}

# ==================================================
# RESELLER API CLIENT
# ==================================================
def reseller_api_post(action: str, extra: dict = None, timeout: int = 40):
    data = {"api_key": get_setting("reseller_panel_api_key"), "action": action}
    if extra:
        for k, v in extra.items():
            data[k] = str(v)
    payload = urllib.parse.urlencode(data).encode()
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "x-master-key": RESELLER_MASTER_KEY,
        "User-Agent": RESELLER_USER_AGENT,
    }
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(RESELLER_API_URL, data=payload, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            raw = resp.read().decode("utf-8", errors="ignore").strip()
        try:
            j = json.loads(raw)
        except Exception:
            j = None
        return {"ok": True, "http": 200, "raw": raw, "json": j, "error": None}
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", errors="ignore").strip()
        except Exception:
            body = ""
        try:
            j = json.loads(body)
        except Exception:
            j = None
        return {"ok": False, "http": e.code, "raw": body, "json": j, "error": f"HTTP {e.code}"}
    except Exception as e:
        return {"ok": False, "http": 0, "raw": "", "json": None, "error": str(e)}


def fetch_reset_providers(force: bool = False):
    global reset_providers_cache
    if reset_providers_cache is not None and not force:
        return reset_providers_cache
    res = reseller_api_post("reset_providers", timeout=25)
    providers = []
    j = res.get("json")

    def extract_list(obj):
        out = []
        if isinstance(obj, dict):
            for key in ("providers", "hacks", "data", "list", "result"):
                if key in obj:
                    out = extract_list(obj[key])
                    if out:
                        return out
            if obj and all(isinstance(v, (str, int)) for v in obj.values()):
                for k, v in obj.items():
                    if str(k).isdigit():
                        out.append({"id": str(k), "name": str(v)})
                return out
        elif isinstance(obj, list):
            for item in obj:
                if isinstance(item, dict):
                    pid = item.get("id") or item.get("provider_id") or item.get("hack_id") or item.get("value")
                    nm = item.get("name") or item.get("hack") or item.get("title") or item.get("label")
                    if pid is not None:
                        out.append({"id": str(pid), "name": str(nm or pid)})
                elif isinstance(item, (list, tuple)) and len(item) >= 2:
                    out.append({"id": str(item[0]), "name": str(item[1])})
        return out

    providers = extract_list(j)
    reset_providers_cache = providers
    return providers


def call_reseller_buy(product_pid: str, duration: str, quantity: int = 1):
    res = reseller_api_post(
        "buy",
        {"product_id": str(product_pid), "duration": str(duration), "quantity": int(quantity)},
        timeout=25,
    )
    if not res["ok"]:
        return False, res.get("error") or "API request failed"
    raw = res.get("raw") or ""
    j = res.get("json")
    if isinstance(j, dict):
        status = str(j.get("status", j.get("success", ""))).strip().lower()
        if status in ("success", "true", "1", "ok"):
            key = j.get("key") or j.get("keys") or j.get("data") or j.get("response")
            if isinstance(key, list):
                key = "\n".join(str(x) for x in key)
            if key:
                return True, str(key).strip()
        err = j.get("msg") or j.get("message") or j.get("error") or raw
        return False, str(err)
    low = raw.lower()
    bad = ("error", "failed", "invalid", "insufficient", "no stock", "out of stock", "unauthorized", "not found", "denied")
    if any(w in low for w in bad):
        return False, raw
    if raw:
        return True, raw
    return False, "Empty response"


def api_duration(dval: int, dunit: str) -> str:
    unit = (dunit or "days").lower()
    v = int(dval)
    if unit.startswith("h"):
        return f"{v} Hours"
    return f"{v} Day" if v == 1 else f"{v} Days"


def short_duration(dval: int, dunit: str) -> str:
    unit = (dunit or "days").lower()
    v = int(dval)
    if unit.startswith("h"):
        return f"{v} Hours"
    return f"{v} Day" if v == 1 else f"{v} Days"


def format_duration(val: int, unit: str) -> str:
    unit = (unit or "days").lower()
    if unit.startswith("h"):
        return f"{val} Hours"
    return f"{val} Days ({val * 24} Hours)"


def format_seconds(sec):
    try:
        sec = int(sec)
    except Exception:
        return str(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m}m"
    if m:
        return f"{m}m {s}s"
    return f"{s}s"


# ==================================================
# DATABASE
# ==================================================
conn = sqlite3.connect("jitu_store.db", check_same_thread=False)
cur = conn.cursor()

cur.executescript(
    """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    name TEXT,
    phone TEXT DEFAULT 'N/A',
    balance REAL DEFAULT 0,
    is_vip INTEGER DEFAULT 0,
    orders INTEGER DEFAULT 0,
    spent REAL DEFAULT 0,
    referrals INTEGER DEFAULT 0,
    ref_earnings REAL DEFAULT 0,
    joined TEXT,
    last_spin TEXT,
    discount INTEGER DEFAULT 0,
    discount_until TEXT,
    referred_by INTEGER DEFAULT NULL,
    is_banned INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE,
    price REAL DEFAULT 50,
    in_stock INTEGER DEFAULT 1,
    active INTEGER DEFAULT 1,
    reseller_pid TEXT DEFAULT '',
    reset_provider_id TEXT DEFAULT '',
    status_line TEXT DEFAULT 'Available | 🟢 Root Only',
    features TEXT DEFAULT '',
    demo_video TEXT DEFAULT '',
    api_name TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER,
    plan_name TEXT,
    duration_value INTEGER DEFAULT 1,
    duration_unit TEXT DEFAULT 'days',
    price REAL DEFAULT 50,
    active INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS keys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER,
    key_value TEXT UNIQUE,
    is_sold INTEGER DEFAULT 0,
    sold_to INTEGER DEFAULT NULL,
    sold_at TEXT DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    product_name TEXT,
    plan_name TEXT DEFAULT '',
    duration_text TEXT DEFAULT '',
    price REAL,
    key_code TEXT,
    created_at TEXT,
    order_code TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS deposits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    name TEXT,
    method TEXT,
    amount REAL,
    bonus REAL DEFAULT 0,
    utr TEXT DEFAULT '',
    photo TEXT DEFAULT '',
    status TEXT DEFAULT 'pending',
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS monthly_payouts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    month_key TEXT,
    user_id INTEGER,
    rank INTEGER,
    prize REAL,
    paid_at TEXT,
    UNIQUE(month_key, user_id)
);

CREATE TABLE IF NOT EXISTS reseller_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER UNIQUE,
    api_key TEXT UNIQUE,
    status TEXT DEFAULT 'active',
    discount_percent REAL DEFAULT 20,
    created_at TEXT,
    total_api_orders INTEGER DEFAULT 0,
    total_api_spent REAL DEFAULT 0,
    last_used TEXT DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS reseller_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reseller_user_id INTEGER,
    buyer_ref TEXT DEFAULT '',
    product_name TEXT,
    plan_name TEXT DEFAULT '',
    duration_text TEXT DEFAULT '',
    price REAL,
    key_code TEXT,
    order_code TEXT,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS reseller_api_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reseller_user_id INTEGER,
    endpoint TEXT,
    request_data TEXT,
    response_status TEXT,
    created_at TEXT
);
"""
)
conn.commit()


def ensure_column(table: str, column: str, definition: str):
    cur.execute(f"PRAGMA table_info({table})")
    cols = [r[1] for r in cur.fetchall()]
    if column not in cols:
        cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        conn.commit()


ensure_column("users", "referred_by", "INTEGER DEFAULT NULL")
ensure_column("users", "is_banned", "INTEGER DEFAULT 0")
ensure_column("products", "active", "INTEGER DEFAULT 1")
ensure_column("products", "reseller_pid", "TEXT DEFAULT ''")
ensure_column("products", "reset_provider_id", "TEXT DEFAULT ''")
ensure_column("products", "status_line", "TEXT DEFAULT 'Available | 🟢 Root Only'")
ensure_column("products", "features", "TEXT DEFAULT ''")
ensure_column("products", "demo_video", "TEXT DEFAULT ''")
ensure_column("products", "api_name", "TEXT DEFAULT ''")
ensure_column("orders", "plan_name", "TEXT DEFAULT ''")
ensure_column("orders", "duration_text", "TEXT DEFAULT ''")
ensure_column("orders", "order_code", "TEXT DEFAULT ''")
ensure_column("deposits", "order_id", "TEXT DEFAULT ''")
ensure_column("deposits", "msg_id", "INTEGER DEFAULT 0")

DEFAULT_SETTINGS = {
    "bot_name": "JITU CONFIG STORE",
    "support_username": SUPPORT_USERNAME,
    "proof_url": PROOF_URL,
    "updates_url": PROOF_URL,
    "howto_text": "",
    "support_text": "",
    "tutorial_url": TUTORIAL_URL,
    "upi_id": "jitu@upi",
    "referral_bonus": "10",
    "spin_enabled": "1",
    "proof_channel_id": PROOF_CHANNEL_ID,
    "proof_buy_url": PROOF_BUY_URL,
    "proof_channel_image": PROOF_CHANNEL_IMAGE,
    "api_provider_name": API_PROVIDER_NAME,
    "reseller_plan_price": "149",
    "reseller_discount_percent": "20",
    "reseller_api_port": "8080",
    "reseller_api_enabled": "1",
    "reseller_api_base_url": "http://localhost:8080",
    "famgateway_api_key": "",
    "reseller_panel_api_key": RESELLER_API_KEY,
}
for k, v in DEFAULT_SETTINGS.items():
    cur.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))
conn.commit()

# ==================================================
# HELPERS
# ==================================================
def esc(t):
    return html.escape(str(t or ""))


def get_setting(key: str) -> str:
    cur.execute("SELECT value FROM settings WHERE key=?", (key,))
    r = cur.fetchone()
    return r[0] if r else DEFAULT_SETTINGS.get(key, "")


def set_setting(key: str, value):
    cur.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)),
    )
    conn.commit()


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def get_user(user_id: int, name: str = "User"):
    cur.execute("SELECT * FROM users WHERE user_id=?", (user_id,))
    row = cur.fetchone()
    if not row:
        today = datetime.now().strftime("%Y-%m-%d")
        cur.execute("INSERT INTO users (user_id, name, joined) VALUES (?, ?, ?)", (user_id, name, today))
        conn.commit()
    elif name and name != row[1]:
        cur.execute("UPDATE users SET name=? WHERE user_id=?", (name, user_id))
        conn.commit()
    cur.execute("SELECT * FROM users WHERE user_id=?", (user_id,))
    return cur.fetchone()


def active_discount(u):
    disc = int(u[11] or 0)
    until = u[12]
    if disc and until:
        try:
            if datetime.now() < datetime.fromisoformat(until):
                return disc
        except Exception:
            pass
    return 0


def product_has_stock(pid: int) -> bool:
    cur.execute("SELECT reseller_pid FROM products WHERE id=?", (pid,))
    row = cur.fetchone()
    if row and (row[0] or "").strip():
        return True
    cur.execute(
        "SELECT COUNT(*) FROM keys k JOIN plans p ON k.plan_id=p.id WHERE p.product_id=? AND p.active=1 AND k.is_sold=0",
        (pid,),
    )
    return cur.fetchone()[0] > 0


def plan_available(plan_id: int):
    cur.execute("SELECT p.reseller_pid FROM plans pl JOIN products p ON pl.product_id=p.id WHERE pl.id=?", (plan_id,))
    row = cur.fetchone()
    if row and (row[0] or "").strip():
        return True, "API"
    cur.execute("SELECT COUNT(*) FROM keys WHERE plan_id=? AND is_sold=0", (plan_id,))
    cnt = cur.fetchone()[0]
    return cnt > 0, str(cnt)


def generate_order_id() -> str:
    return f"ORD-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:8].upper()}"


def mask_customer_name(name: str) -> str:
    name = (name or "User").strip()
    if len(name) <= 1:
        return "*"
    return name[0].upper() + "***"


def calc_deposit_bonus(amount: float) -> float:
    if amount >= 5000:
        return 250
    if amount >= 3000:
        return 120
    if amount >= 1000:
        return 30
    if amount >= 500:
        return 10
    return 0


def get_rank_prize(rank: int) -> int:
    if rank == 1:
        return 500
    if rank == 2:
        return 300
    if rank == 3:
        return 150
    if rank == 4:
        return 50
    if rank == 5:
        return 40
    if 6 <= rank <= 10:
        return 10
    return 0


def get_user_monthly_spend(user_id: int, month_key: str) -> int:
    cur.execute(
        "SELECT COALESCE(SUM(price),0) FROM orders WHERE user_id=? AND strftime('%Y-%m', created_at)=?",
        (user_id, month_key),
    )
    return int(cur.fetchone()[0] or 0)


def get_last_month_key():
    first_this_month = datetime.now().replace(day=1)
    last_month = first_this_month - timedelta(days=1)
    return last_month.strftime("%Y-%m")


def get_current_month_key():
    return datetime.now().strftime("%Y-%m")


# ==================================================
# COLORED BUTTONS
# ==================================================
class StyledButton(InlineKeyboardButton):
    def __init__(self, text, callback_data=None, url=None, style=None, **kwargs):
        super().__init__(text=text, callback_data=callback_data, url=url, **kwargs)
        self._style = style

    def to_dict(self):
        d = super().to_dict()
        if USE_COLOR_STYLE and self._style in ("success", "primary", "danger"):
            d["style"] = self._style
        return d

    def to_json(self):
        return json.dumps(self.to_dict())


def btn(text, data=None, url=None, style=None):
    return StyledButton(text=text, callback_data=data, url=url, style=style)


def kb(rows):
    markup = InlineKeyboardMarkup()
    for row in rows:
        markup.add(*row)
    return markup


def back_row(target="back_main"):
    return [btn("🔙 Back", target, style="primary")]


# ==================================================
# NOTIFICATIONS
# ==================================================
def notify_admins_purchase(user_id, name, order_code, product_name, plan_name, duration_text, amount, method, api_name, key_val, new_bal):
    caption = (
        "🛒 <b>NEW PURCHASE ALERT</b>\n"
        "─────────────────────\n"
        f"🧾 Order ID: <code>{esc(order_code)}</code>\n"
        f"👤 User: <b>{esc(name)}</b> (<code>{user_id}</code>)\n"
        f"📦 Product: {esc(product_name)}\n"
        f"⏳ Plan: {esc(plan_name)} ({esc(duration_text)})\n"
        f"🔄 Method: {esc(method)}\n"
        f"🌐 API: {esc(api_name)}\n"
        f"💵 Amount: ₹{int(amount)}\n"
        f"🔑 Key: <code>{esc(key_val)}</code>\n"
        f"💼 User Balance: ₹{int(new_bal)}\n"
        f"🕒 {datetime.now().strftime('%d %b %Y, %I:%M %p')}"
    )
    for aid in ADMIN_IDS:
        try:
            bot.send_message(aid, caption)
        except Exception:
            pass


def post_order_proof(user_id, customer_name, product_name, plan_name, duration_text, amount, method, api_name, order_code):
    channel_id = get_setting("proof_channel_id") or PROOF_CHANNEL_ID
    buy_url = get_setting("proof_buy_url") or PROOF_BUY_URL
    channel_img = get_setting("proof_channel_image") or PROOF_CHANNEL_IMAGE
    if not channel_id or not bot:
        return

    now_str = datetime.now().strftime("%d %b %Y, %I:%M %p IST")
    masked = mask_customer_name(customer_name)

    caption = (
        "🎉 <b>NEW ORDER COMPLETED</b>\n"
        "_____________________\n"
        "—\n"
        f"🧾 Order ID:\n<code>{esc(order_code)}</code>\n"
        f"👤 Customer: <b>{esc(masked)}</b>\n"
        f"📦 Product: {esc(product_name)}\n"
        f"⏳ Plan: {esc(plan_name)} ({esc(duration_text)})\n"
        f"🔄 Method: {esc(method)}\n"
        f"🌐 API: {esc(api_name)}\n"
        f"💵 Amount: ₹{int(amount)}\n"
        "📌 Status: Successful\n"
        f"🕒 Date: {now_str}\n"
        "_____________________\n"
        "—"
    )
    markup = kb([[btn("Buy Now", url=buy_url, style="success")]])
    try:
        if channel_img:
            bot.send_photo(channel_id, channel_img, caption=caption, parse_mode="HTML", reply_markup=markup)
        else:
            bot.send_message(channel_id, caption, parse_mode="HTML", reply_markup=markup, disable_web_page_preview=True)
    except Exception as e:
        print(f"⚠️ Proof channel post failed: {e}")


# ==================================================
# STORE SCREENS
# ==================================================
def screen_main(user_id: int, name: str):
    u = get_user(user_id, name)
    store_name = get_setting("bot_name")
    balance = int(u[3])
    text = (
        f"🛒 — <b>{esc(store_name)}</b> — 🛒\n\n"
        f"👋 Welcome, <b>{esc(u[1])}</b>! 🎩\n\n"
        "📈 — <b>STORE HIGHLIGHTS</b> — 📈\n\n"
        "<blockquote>🔑 Premium Game Keys\n⚡ Instant Delivery 24/7\n🔒 100% Secure Payment\n"
        "💸 Best Prices Guaranteed\n🎁 Referral Rewards\n💬 Professional Support</blockquote>\n\n"
        "_____________________\n"
        f"👤 User ID: <code>{user_id}</code>\n"
        f"💰 Wallet Balance: ₹{balance}\n"
        "_____________________\n\n"
        "🚀 Tap Shop Now to Start!"
    )
    markup = kb([
        [btn("🛒 Shop Key", "shop", style="success"), btn("💰 Add Balance", "add_balance", style="success")],
        [btn("👤 My Profile", "profile", style="primary"), btn("📋 All History", "history", style="primary")],
        [btn("📺 How To Use", "how_to_use", style="primary"), btn("📈 Selling Proof", url=get_setting("proof_url"), style="primary")],
        [btn("🎰 Lucky Spin", "lucky_spin", style="danger"), btn("🎉 Referral", "referral", style="danger")],
        [btn("💎 VIP Reseller", "vip_reseller", style="success"), btn("💬 Support", "support", style="success")],
        [btn("🏆 Leaderboard", "leaderboard", style="primary"), btn("📝 Updates", url=get_setting("updates_url"), style="primary")],
        [btn("🔄 Reset Key", "reset_key", style="success")],
    ])
    return text, markup


cur.execute("CREATE TABLE IF NOT EXISTS product_notify (user_id INTEGER, product_id INTEGER, UNIQUE(user_id, product_id))")
conn.commit()


def product_has_plans(pid: int) -> bool:
    cur.execute("SELECT 1 FROM plans WHERE product_id=? AND active=1 LIMIT 1", (pid,))
    return cur.fetchone() is not None


def screen_maintenance(pid: int, pname: str):
    text = (
        f"<b>{esc(pname)}</b>\n\n_____________________\n"
        "🛠 Yeh product abhi maintenance mein hai.\n"
        "📢 Jab bhi available hoga, notify karenge.\n"
        "_____________________\n\n"
        "👇 Notify button dabao — available hote hi alert milega!"
    )
    return text, kb([[btn("🔙 Back to Shop", "shop", style="primary"), btn("🔔 Notify Me", f"notify:{pid}", style="success")]])


def notify_waiting_users(pid: int):
    cur.execute("SELECT name FROM products WHERE id=?", (pid,))
    row = cur.fetchone()
    cur.execute("SELECT user_id FROM product_notify WHERE product_id=?", (pid,))
    users = [r[0] for r in cur.fetchall()]
    cur.execute("DELETE FROM product_notify WHERE product_id=?", (pid,))
    conn.commit()
    if not row or not users:
        return

    def send():
        for uid in users:
            try:
                bot.send_message(uid, f"🔔 <b>{esc(row[0])}</b> ab available hai!", reply_markup=kb([[btn("🛒 Buy Now", f"prod:{pid}", style="success")]]))
            except Exception:
                pass
            time.sleep(0.05)

    threading.Thread(target=send, daemon=True).start()


def screen_shop():
    cur.execute("SELECT id, name FROM products WHERE active=1")
    prods = cur.fetchall()
    if not prods:
        return "🛒 Abhi koi product available nahi hai!\nAdmin jald hi products add karega.", kb([back_row()])
    markup = InlineKeyboardMarkup()
    for pid, pname in prods:
        if product_has_plans(pid):
            markup.add(btn(pname, f"prod:{pid}", style="success"))
        else:
            label = pname if "🛠" in pname else f"{pname} 🛠"
            markup.add(btn(label, f"prod:{pid}", style="danger"))
    markup.add(btn("🔙 Back", "back_main", style="primary"))
    return "🛒 Apna Product Chunlo! 👇", markup


def screen_product_plans(pid: int):
    cur.execute("SELECT name, features, status_line, demo_video, reseller_pid FROM products WHERE id=? AND active=1", (pid,))
    prow = cur.fetchone()
    if not prow:
        return "❌ Product nahi mila!", kb([back_row("shop")])
    pname, features, status_line, demo_video, rpid = prow
    if not product_has_plans(pid):
        return screen_maintenance(pid, pname)
    features = features or "⬇️ Aimbot\n⬇️ ESP\n⬇️ Fast Reload"
    status_line = status_line or "Available | 🟢 Root Only"

    cur.execute(
        "SELECT id, plan_name, duration_value, duration_unit, price FROM plans WHERE product_id=? AND active=1 ORDER BY duration_value ASC, price ASC",
        (pid,),
    )
    plans = cur.fetchall()

    text = (
        "_____________________\n"
        f"{esc(pname)}\n"
        f"{esc(status_line)}\n"
        "_____________________\n\n"
        f"<blockquote>{esc(features)}</blockquote>\n\n"
        "Select Duration:"
    )
    markup = InlineKeyboardMarkup()
    for plan_id, plname, dval, dunit, price in plans:
        label = f"🔑 {short_duration(dval, dunit)} | ₹{int(price)}"
        markup.add(btn(label, f"plan:{plan_id}", style="success"))
    if (demo_video or "").strip():
        markup.add(btn("🖼 Demo Video", f"demo:{pid}", style="danger"))
    markup.add(btn("🔙 Back", "shop", style="primary"))
    return text, markup


def screen_demo_video_data(pid: int):
    cur.execute("SELECT name, features, status_line, demo_video FROM products WHERE id=? AND active=1", (pid,))
    row = cur.fetchone()
    if not row:
        return None, None, None
    pname, features, status_line, demo_video = row
    features = features or "⬇️ Aimbot\n⬇️ ESP\n⬇️ Fast Reload"
    caption = (
        f"{esc(pname)}\n"
        "_____________________\n"
        "🔴 Preview Video\n"
        f"<blockquote>{esc(features)}</blockquote>\n"
        "🔥 Dekho aur phir purchase karo!"
    )
    markup = kb([
        [
            btn("🛒 Shop Now", f"shop_now:{pid}", style="success"),
            btn("🔙 Back", f"prod:{pid}", style="primary"),
        ]
    ])
    video = (demo_video or "").strip()
    return video, caption, markup


def screen_plan_detail(plan_id: int, user_id: int, name: str):
    cur.execute(
        "SELECT p.id, p.name, p.reseller_pid, pl.plan_name, pl.duration_value, pl.duration_unit, pl.price "
        "FROM plans pl JOIN products p ON pl.product_id=p.id WHERE pl.id=? AND pl.active=1 AND p.active=1",
        (plan_id,),
    )
    row = cur.fetchone()
    if not row:
        return "❌ Plan nahi mila!", kb([back_row("shop")])
    pid, pname, rpid, plname, dval, dunit, price = row
    dur = format_duration(dval, dunit)
    avail, src = plan_available(plan_id)
    if not avail:
        return f"🛠 <b>{esc(pname)}</b>\n📋 {esc(plname)} ({dur})\n\n⚠️ Stock khatam hai!", kb([back_row(f"prod:{pid}")])
    u = get_user(user_id, name)
    disc = active_discount(u)
    final_price = max(0, int(price) - disc)
    avail_txt = "✅ API Instant Delivery" if src == "API" else f"{src} Keys"
    text = (
        f"🛒 <b>{esc(pname)}</b>\n─────────────────────\n"
        f"📋 Plan: <b>{esc(plname)}</b>\n⏳ Duration: <b>{dur}</b>\n"
        f"💰 Price: ₹{int(price)}\n"
        + (f"🎁 Spin Discount: -₹{disc}\n" if disc else "")
        + f"💵 Final Price: <b>₹{final_price}</b>\n🔑 Stock: {avail_txt}\n\nConfirm karke Buy karo:"
    )
    markup = kb([[btn(f"✅ Buy Now (₹{final_price})", f"buy:{plan_id}", style="success")], back_row(f"prod:{pid}")])
    return text, markup


def process_buy(plan_id: int, user_id: int, name: str):
    u = get_user(user_id, name)
    if u[14] == 1:
        return "🚫 Account banned hai.", kb([back_row("shop")])
    cur.execute(
        "SELECT p.id, p.name, p.reseller_pid, p.api_name, pl.plan_name, pl.duration_value, pl.duration_unit, pl.price "
        "FROM plans pl JOIN products p ON pl.product_id=p.id WHERE pl.id=? AND pl.active=1 AND p.active=1",
        (plan_id,),
    )
    row = cur.fetchone()
    if not row:
        return "❌ Plan available nahi hai!", kb([back_row("shop")])
    pid, pname, rpid, p_api_name, plname, dval, dunit, price = row
    dur = format_duration(dval, dunit)
    disc = active_discount(u)
    final_price = max(0, int(price) - disc)
    balance = int(u[3])
    if balance < final_price:
        return (
            f"❌ <b>Insufficient Balance!</b>\n\nRequired: ₹{final_price}\nYour Balance: ₹{balance}",
            kb([[btn("💰 Add Balance", "add_balance", style="success")], back_row("shop")]),
        )

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    rpid = (rpid or "").strip()
    if rpid:
        ok, result = call_reseller_buy(rpid, api_duration(dval, dunit), 1)
        if not ok:
            return (
                f"❌ <b>Purchase Failed (API Error)</b>\n\nReason: {esc(result)}\n\nBalance deduct nahi hua.",
                kb([[btn("🔄 Try Again", f"buy:{plan_id}", style="success")], [btn("💬 Support", "support", style="success")], back_row("shop")]),
            )
        key_val = result
        method_txt = "API Purchase"
        api_txt = (p_api_name or "").strip() or get_setting("api_provider_name") or "JITU API"
    else:
        cur.execute("SELECT id, key_value FROM keys WHERE plan_id=? AND is_sold=0 LIMIT 1", (plan_id,))
        krow = cur.fetchone()
        if not krow:
            return "❌ Stock khatam ho gaya!", kb([back_row("shop")])
        cur.execute("UPDATE keys SET is_sold=1, sold_to=?, sold_at=? WHERE id=?", (user_id, now_str, krow[0]))
        key_val = krow[1]
        method_txt = "Wallet Balance"
        api_txt = "Local Stock"

    order_code = generate_order_id()
    new_bal = balance - final_price
    cur.execute(
        "UPDATE users SET balance=?, orders=orders+1, spent=spent+?, discount=0, discount_until=NULL WHERE user_id=?",
        (new_bal, final_price, user_id),
    )
    cur.execute(
        "INSERT INTO orders (user_id, product_name, plan_name, duration_text, price, key_code, created_at, order_code) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (user_id, pname, plname, dur, final_price, key_val, now_str, order_code),
    )
    conn.commit()

    notify_admins_purchase(user_id, name, order_code, pname, plname, dur, final_price, method_txt, api_txt, key_val, new_bal)
    post_order_proof(user_id, name, pname, plname, dur, final_price, method_txt, api_txt, order_code)

    text = (
        "✅ <b>Purchase Successful!</b>\n\n"
        f"🧾 Order ID: <code>{order_code}</code>\n"
        f"📦 Product: <b>{esc(pname)}</b>\n📋 Plan: {esc(plname)}\n⏳ Duration: <b>{dur}</b>\n"
        f"💰 Paid: ₹{final_price}\n🔑 Your Key: <code>{esc(key_val)}</code>\n\n💼 New Balance: ₹{new_bal}"
    )
    return text, kb([[btn("🛒 Shop More", "shop", style="success")], back_row("back_main")])


# ==================================================
# ADD BALANCE FLOW (FamPay auto-verify only)
# ==================================================
FAMGATEWAY_BASE = "https://famgateway.in"
MIN_DEPOSIT = 10
MAX_DEPOSIT = 5000


def screen_add_balance():
    text = (
        "💰 <b>ADD BALANCE</b>\n"
        "_____________________\n"
        "💰 Fam Pay → Auto Verify\n"
        "_____________________\n"
        "🎁 Jitna zyada deposit, utna zyada Bonus!\n"
        "Bonus: ₹500→+₹10 | ₹1000→+₹30 | ₹3000→+₹120 | ₹5000→+₹250"
    )
    return text, kb([[btn("💰 Fam Pay", "pay_fampay", style="success")], back_row()])


def screen_amount_prompt():
    text = (
        "💳 <b>FAM PAY — ADD BALANCE</b>\n"
        "_____________________\n"
        f"💸 Min: ₹{MIN_DEPOSIT} | Max: ₹{MAX_DEPOSIT}\n"
        "_____________________\n"
        "👇 Amount select karo ya type karo:"
    )
    return text, kb([
        [btn("₹100", "dqa:100", style="success"), btn("₹500", "dqa:500", style="success")],
        [btn("₹1000", "dqa:1000", style="success"), btn("₹3000", "dqa:3000", style="success")],
        [btn("₹5000", "dqa:5000", style="success")],
        [btn("❌ Cancel", "add_balance", style="danger")],
    ])


def _http_json(url, payload=None, headers=None, timeout=20):
    h = {"User-Agent": "JITU-BOT/1.0"}
    h.update(headers or {})
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", errors="ignore"))
    except Exception as e:
        print(f"[FG] HTTP error: {e}")
        return None


def fg_create_order(amount, customer_name):
    key = get_setting("famgateway_api_key").strip()
    if not key:
        return None
    res = _http_json(
        f"{FAMGATEWAY_BASE}/api/create-order",
        payload={"api_key": key, "amount": float(amount), "customer_name": customer_name or "Customer"},
        headers={"X-Api-Key": key},
    )
    if isinstance(res, dict) and str(res.get("status", "")).lower() == "success":
        d = res.get("data")
        if isinstance(d, dict) and d.get("order_id"):
            return d
    print(f"[FG] create-order failed: {res}")
    return None


def fg_check_status(order_id):
    res = _http_json(
        f"{FAMGATEWAY_BASE}/api/checkout-status.php?order_id={urllib.parse.quote(order_id)}",
        timeout=15,
    )
    if not isinstance(res, dict):
        return None
    if isinstance(res.get("data"), dict):
        d = dict(res["data"])
        # outer "success" sirf API call ka ho sakta hai, payment ka proof nahi
        outer = str(res.get("status", "")).lower()
        if outer not in ("success", "paid", "completed"):
            d.setdefault("status", outer)
        return d
    return res


def _parse_expiry_seconds(expires_at):
    try:
        dt = datetime.strptime(expires_at.strip(), "%d-%m-%Y %H:%M:%S")
        now_ist = datetime.utcnow() + timedelta(hours=5, minutes=30)
        return min(1800, max(60, int((dt - now_ist).total_seconds()) + 30))
    except Exception:
        return 330


def _db():
    # pollers apna alag connection use karte hain (thread-safe)
    return sqlite3.connect("jitu_store.db", timeout=30)


def _credit_order(order_id, utr):
    db = _db()
    try:
        with db:
            # sirf ek hi thread 'auto_wait' ko 'approved' kar sakta hai = double credit nahi
            c = db.execute(
                "UPDATE deposits SET status='approved', utr=? WHERE order_id=? AND status='auto_wait'",
                (utr, order_id),
            )
            if c.rowcount != 1:
                return None
            uid, amount, bonus = db.execute(
                "SELECT user_id, amount, bonus FROM deposits WHERE order_id=?", (order_id,)
            ).fetchone()
            db.execute("UPDATE users SET balance = balance + ? WHERE user_id=?", (amount + bonus, uid))
            new_bal = db.execute("SELECT balance FROM users WHERE user_id=?", (uid,)).fetchone()[0]
        return uid, amount, bonus, int(new_bal)
    finally:
        db.close()


def _set_caption(uid, msg_id, caption, markup):
    try:
        bot.edit_message_caption(chat_id=uid, message_id=msg_id, caption=caption, reply_markup=markup)
    except Exception:
        pass


def _poll_order(uid, order_id, msg_id, poll_secs):
    deadline = time.time() + poll_secs
    while True:
        time.sleep(3)
        st = fg_check_status(order_id)
        status = str((st or {}).get("status", "")).lower()

        if st and (status in ("success", "paid", "completed") or st.get("is_paid") is True):
            utr = str(st.get("utr") or st.get("transaction_id") or order_id)
            done = _credit_order(order_id, utr)
            if not done:
                return
            uid, amount, bonus, new_bal = done
            text = (
                "✅ <b>Payment Successful!</b>\n\n"
                f"🧾 Order: <code>{esc(order_id)}</code>\n"
                f"🔢 UTR: <code>{esc(utr)}</code>\n"
                f"💵 Amount: ₹{int(amount)}\n"
                f"🎁 Bonus: ₹{int(bonus)}\n"
                f"💼 New Balance: <b>₹{new_bal}</b>"
            )
            shop = kb([[btn("🛒 Shop Now", "shop", style="success")]])
            _set_caption(uid, msg_id, text, shop)
            try:
                bot.send_message(uid, text, reply_markup=shop)
            except Exception as e:
                print(f"[FG] user notify fail: {e}")
            for aid in ADMIN_IDS:
                try:
                    bot.send_message(aid, f"⚡ <b>AUTO PAYMENT RECEIVED</b>\n👤 User: <code>{uid}</code>\n" + text)
                except Exception:
                    pass
            return

        dead = status in ("expired", "failed", "cancelled")
        timed_out = time.time() >= deadline
        if dead or (timed_out and st):
            db = _db()
            with db:
                db.execute("UPDATE deposits SET status='expired' WHERE order_id=? AND status='auto_wait'", (order_id,))
            db.close()
            _set_caption(
                uid, msg_id,
                f"⌛ <b>Order Expired!</b>\n\n🧾 Order: <code>{esc(order_id)}</code>\n"
                "Payment kat gaya ho to support se baat karo.",
                kb([[btn("🔄 Try Again", "add_balance", style="success")]]),
            )
            return
        if timed_out:
            return  # gateway reachable nahi; restart par dobara check hoga


def _start_poller(uid, order_id, msg_id, secs):
    threading.Thread(target=_poll_order, args=(uid, order_id, msg_id, secs), daemon=True).start()


def resume_pending_orders():
    db = _db()
    rows = db.execute("SELECT user_id, order_id, msg_id FROM deposits WHERE status='auto_wait'").fetchall()
    db.close()
    for uid, order_id, msg_id in rows:
        _start_poller(uid, order_id, msg_id, 330)


def send_payment_qr(uid, name, amount):
    fg = fg_create_order(amount, name)
    if not fg:
        bot.send_message(
            uid,
            "⚠️ <b>Payment gateway abhi unavailable hai.</b>\nThodi der baad try karo ya support se baat karo.",
            reply_markup=kb([[btn("🔄 Retry", "add_balance", style="success")]]),
        )
        return False

    order_id = str(fg["order_id"])
    qr_url = fg.get("qr_url")
    checkout_url = fg.get("checkout_url") or ""
    upi_intent = fg.get("upi_intent") or ""
    upi_id = fg.get("upi_id") or get_setting("upi_id")
    payable = fg.get("payable_amount") or amount
    expires = fg.get("expires_at_ist") or ""

    caption = (
        "💳 <b>FAM PAY</b>\n"
        "_____________________\n"
        f"💰 Pay exactly: <b>₹{esc(payable)}</b>\n"
        f"🔗 UPI: <code>{esc(upi_id)}</code>\n"
        f"🧾 Order: <code>{esc(order_id)}</code>\n"
        f"⏱ Expires: <b>{esc(expires or '5 min')}</b>\n"
        "_____________________\n"
        "📥 QR scan karke pay karo\n"
        "✅ Payment aate hi auto-verify ho jayega"
    )
    rows = []
    # Telegram buttons upi:// link allow nahi karte, sirf http/https
    if upi_intent.startswith("http"):
        rows.append([btn("💳 Pay via UPI App", url=upi_intent, style="success")])
    if checkout_url.startswith("http"):
        rows.append([btn("🌐 Web Checkout", url=checkout_url, style="primary")])
    rows.append([btn("❌ Cancel", "add_balance", style="danger")])

    try:
        req = urllib.request.Request(qr_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            photo = r.read()
        sent = bot.send_photo(uid, photo, caption=caption, reply_markup=kb(rows))
    except Exception as e:
        print(f"[FG] QR send fail: {e}")
        sent = None
        if checkout_url.startswith("http"):
            sent = bot.send_message(uid, caption + "\n\n⚠️ QR load nahi hua, Web Checkout use karo.", reply_markup=kb(rows))
    if not sent:
        bot.send_message(uid, "⚠️ QR bhejne me error. Phir try karo.")
        return False

    db = _db()
    with db:
        db.execute(
            "INSERT INTO deposits (user_id, name, method, amount, bonus, utr, photo, status, created_at, order_id, msg_id) "
            "VALUES (?, ?, 'Fam Pay', ?, ?, '', '', 'auto_wait', ?, ?, ?)",
            (uid, name, float(amount), calc_deposit_bonus(amount),
             datetime.now().strftime("%Y-%m-%d %H:%M"), order_id, sent.message_id),
        )
    db.close()
    _start_poller(uid, order_id, sent.message_id, _parse_expiry_seconds(expires))
    return True


def handle_deposit_input(message):
    uid = message.from_user.id
    name = message.from_user.first_name or "User"
    if not deposit_state.get(uid):
        return False
    txt = (message.text or "").strip()
    if not txt.isdigit() or not (MIN_DEPOSIT <= int(txt) <= MAX_DEPOSIT):
        bot.send_message(
            message.chat.id,
            f"❌ ₹{MIN_DEPOSIT} se ₹{MAX_DEPOSIT} ke beech number bhejo:",
            reply_markup=kb([[btn("❌ Cancel", "add_balance", style="danger")]]),
        )
        return True
    deposit_state.pop(uid, None)
    get_user(uid, name)
    send_payment_qr(uid, name, int(txt))
    return True


def admin_api_screen():
    def mask(k):
        k = (k or "").strip()
        return f"{k[:4]}••••{k[-4:]}" if len(k) > 8 else ("Set ✅" if k else "Not set ❌")
    text = (
        "🔑 <b>API KEY CONTROL</b>\n─────────────────────\n"
        f"💳 FamGateway: <code>{esc(mask(get_setting('famgateway_api_key')))}</code>\n"
        f"🌐 Reseller Panel: <code>{esc(mask(get_setting('reseller_panel_api_key')))}</code>"
    )
    return text, kb([
        [btn("✏️ Set FamGateway Key", "a:key_fam", style="success")],
        [btn("✏️ Set Reseller Panel Key", "a:key_panel", style="primary")],
        [btn("🗑 Remove FamGateway Key", "a:key_famdel", style="danger")],
        [btn("🔙 Admin Home", "a:main", style="primary")],
    ])


# ==================================================
# OTHER USER SCREENS
# ==================================================
def screen_profile(user_id: int, name: str):
    u = get_user(user_id, name)
    acc = "💎 Reseller" if u[4] else "👤 Regular"
    status = "Banned" if u[14] else "Active"
    text = (
        "👤 — <b>YOUR PROFILE</b> — 👤\n\n"
        f"▶️ User ID: <code>{u[0]}</code>\n▶️ Name: {esc(u[1])}\n🤖 Phone: {u[2]}\n"
        f"🔑 Account: {acc} | {status}\n"
        "💰 — <b>Balance</b> —\n"
        f"📕 Current: ₹{int(u[3])}\n\n"
        "📊 — <b>Statistics</b> —\n"
        f"🛒 Orders: {u[5]}\n💸 Spent: ₹{int(u[6])}\n💖 Referrals: {u[7]}\n"
        f"🎁 Referral Earnings: ₹{int(u[8])}\n\n🕒 Joined: {u[9]}"
    )
    return text, kb([[btn("VIP Upgrade To Reseller", "vip_reseller", style="success")], back_row()])


def screen_orders(user_id: int):
    cur.execute(
        "SELECT product_name, COALESCE(plan_name,''), COALESCE(duration_text,''), price, key_code, created_at, COALESCE(order_code,'') "
        "FROM orders WHERE user_id=? ORDER BY id DESC",
        (user_id,),
    )
    orders = cur.fetchall()
    if not orders:
        text = (
            "🛒 — <b>MY ORDERS</b> — 🛒\n_____________________\n🚫 No orders yet!\n\n"
            "🛒 Start shopping to see your orders here!\n✈️ All your keys will be saved here\n_____________________"
        )
    else:
        lines = ["🛒 — <b>MY ORDERS</b> — 🛒", "_____________________"]
        for pname, plname, dur, price, key, dt, ocode in orders:
            head = f"📦 <b>{esc(pname)}</b>"
            if ocode:
                head += f"\n🧾 <code>{esc(ocode)}</code>"
            if plname:
                head += f"\n📋 {esc(plname)}" + (f" | ⏳ {dur}" if dur else "")
            lines.append(f"{head}\n💰 Price: ₹{int(price)}\n🔑 Key: <code>{esc(key)}</code>\n🕒 {dt}\n")
        lines.append("_____________________")
        text = "\n".join(lines)
    return text, kb([back_row()])


def screen_how_to_use():
    text = (
        "🎬 <b>HOW TO USE BOT</b> 🎬\n\n_____________________\n"
        "📌 Step 1 → /start karke menu kholo\n🛒 Step 2 → Shop mein jaake product chuno\n"
        "📕 Step 3 → Add Balance karke fund badao\n🔑 Step 4 → Product kharido, key milegi\n"
        "🔴 Step 5 → Video Tutorial dekho 👇\n_____________________\n\n"
        f"⚠️ Koi problem?\n👤 {get_setting('support_username')}\n💖 Fast Reply • 24x7"
    )
    text = get_setting("howto_text") or text
    return text, kb([[btn("📺 Watch Tutorial Video", url=get_setting("tutorial_url"), style="success")], back_row()])


def screen_cash_spin(user_id: int, name: str):
    get_user(user_id, name)
    text = (
        "🎁 — <b>CASH SPIN</b> —\n\n🎁 Daily Free Spin!\n💰 Jeeto toh seedha wallet mein Cash!\n"
        "🍀 Har roz ek free spin milega!\n_____________________\n🕒 Spin available hai!\n\n👇 Spin karo aur luck try karo!"
    )
    return text, kb([[btn("🎰 Spin Karo! (FREE)", "do_spin", style="success")], [btn("🎉 Referral", "referral", style="success")], back_row()])


def spin_result(user_id: int, name: str):
    u = get_user(user_id, name)
    if get_setting("spin_enabled") != "1":
        return "🚫 Cash Spin disabled hai.", kb([back_row("lucky_spin")])
    if u[10]:
        try:
            last = datetime.fromisoformat(u[10])
            if datetime.now() < last + timedelta(hours=24):
                rem = (last + timedelta(hours=24)) - datetime.now()
                hrs, sec = divmod(int(rem.total_seconds()), 3600)
                return f"🕒 <b>Agla spin {hrs} ghante {sec // 60} minute baad!</b>", kb([back_row("lucky_spin")])
        except Exception:
            pass
    reward = random.choice([2, 4, 6, 8, 10])
    now = datetime.now()
    until = now + timedelta(hours=1)
    cur.execute(
        "UPDATE users SET discount=?, discount_until=?, last_spin=? WHERE user_id=?",
        (reward, until.isoformat(), now.isoformat(), user_id),
    )
    conn.commit()
    text = (
        "🎁 <b>CASH SPIN</b>\n[ ✈️• | ✈️• | ✈️• ]\n\n"
        f"👑 <b>₹{reward} OFF jeeta!</b>\n🕒 {until.strftime('%I:%M %p')} tak purchase karo — discount auto lag jayega.\n\n"
        "🕒 Agla spin 24 ghante baad."
    )
    return text, kb([[btn("🛍️ Shop Now — Use Reward!", "shop", style="success")], back_row("lucky_spin")])


def screen_referral(user_id: int, name: str):
    u = get_user(user_id, name)
    try:
        bot_username = bot.get_me().username
    except Exception:
        bot_username = "YourBot"
    link = f"https://t.me/{bot_username}?start={user_id}"
    bonus = get_setting("referral_bonus")
    text = (
        "🎉 — <b>REFERRAL SYSTEM</b> — 🎉\n\n"
        f"Invite friends and earn ₹{bonus} per referral!\n\n🔗 Your Link:\n<code>{link}</code>\n\n"
        f"👥 Total Referrals: {u[7]}\n💰 Earnings: ₹{int(u[8])}"
    )
    return text, kb([[btn("📤 Share Link", url=f"https://t.me/share/url?url={link}", style="success")], back_row()])


def screen_support():
    sup = (get_setting("support_username") or "").lstrip("@")
    url = f"https://t.me/{sup}" if sup else get_setting("proof_url")
    text = (
        "💬 <b>PROFESSIONAL SUPPORT</b>\n_____________________\n"
        f"👤 {get_setting('support_username')}\n💖 Fast Reply • 24x7"
    )
    text = get_setting("support_text") or text
    return text, kb([[btn("💬 Message Support", url=url, style="success")], back_row()])


# ==================================================
# LEADERBOARD
# ==================================================
def screen_leaderboard(user_id: int = None, name: str = None):
    now = datetime.now()
    month_key = now.strftime("%Y-%m")
    month_year = now.strftime("%B %Y")

    if now.month == 12:
        next_month = now.replace(year=now.year + 1, month=1, day=1)
    else:
        next_month = now.replace(month=now.month + 1, day=1)
    last_day = next_month - timedelta(days=1)
    days_left = (last_day - now).days + 1
    next_season_month = f"{next_month.day} {next_month.strftime('%B')}"

    cur.execute(
        """
        SELECT o.user_id, COALESCE(u.name, 'User'), SUM(o.price) AS m_spent
        FROM orders o LEFT JOIN users u ON u.user_id = o.user_id
        WHERE strftime('%Y-%m', o.created_at) = ?
        GROUP BY o.user_id HAVING m_spent > 0 ORDER BY m_spent DESC LIMIT 10
        """,
        (month_key,),
    )
    rows = cur.fetchall()

    medals_top3 = ["🥇", "🥈", "🥉"]
    extra_badges = {4: "🛡️", 5: "🛡️", 6: "🔰", 7: "⚜️", 8: "⚔️", 9: "🔥", 10: "⚡"}

    lines = ["🏆 <b>MONTHLY TOP BUYERS</b> 🏆", f"🕒 {month_year}", "_____________________"]
    if not rows:
        lines.append("🚫 Abhi koi purchase nahi hui!")
        lines.append(f"🎯 Target ₹{TOP3_TARGET:,} to achieve 1st Prize!")
    else:
        for i, (uid_, uname, m_spent) in enumerate(rows, 1):
            spent_int = int(m_spent or 0)
            prize = get_rank_prize(i)
            safe_name = esc(uname or "User")
            if i <= 3:
                medal = medals_top3[i - 1]
                if spent_int >= TOP3_TARGET:
                    lines.append(f"{medal} {safe_name} ₹{spent_int:,} 🎁₹{prize}")
                else:
                    need = TOP3_TARGET - spent_int
                    lines.append(f"{medal} {safe_name} ₹{spent_int:,} 🔒🎁₹{prize}\n   🎯 Target ₹{TOP3_TARGET:,} (₹{need:,} aur chahiye)")
                if i == 3:
                    lines.append("_____________________")
            else:
                badge = extra_badges.get(i, "🎖️")
                if spent_int >= TOP10_TARGET:
                    lines.append(f"{badge} {i}. {safe_name} ₹{spent_int:,} 🎁₹{prize}")
                else:
                    need = TOP10_TARGET - spent_int
                    lines.append(f"{badge} {i}. {safe_name} ₹{spent_int:,} 🔒🎁₹{prize}\n   🎯 Target ₹{TOP10_TARGET:,} (₹{need:,} aur chahiye)")

    my_spent = get_user_monthly_spend(user_id, month_key) if user_id else 0
    lines.append("_____________________")
    if my_spent == 0:
        lines.append(f"👇 Abhi ₹0 — sirf {days_left} din baaki!")
        lines.append("🔥 Pehla purchase karein aur race mein aayein")
    elif my_spent < TOP3_TARGET:
        need = TOP3_TARGET - my_spent
        lines.append(f"👤 Aapka Spend: ₹{my_spent:,}")
        lines.append(f"🎯 1st Prize ke liye ₹{need:,} aur kharido!")
    else:
        lines.append(f"🔥 Aapka Spend: ₹{my_spent:,} — Top 3 Eligible ✅")

    lines.extend([
        "",
        f"🕒 {days_left} din baaki — phir inaam milega",
        f"🔥 {next_season_month} ko naya season",
        "",
        "🎁 <b>Is mahine ke inaam:</b>",
        "🥇 1st ₹500", "🥈 2nd ₹300", "🥉 3rd ₹150",
        "4. 4th ₹50", "5. 5th ₹40", "6. 6th–10th ₹10 har ek",
        "",
        "💰 <b>Inaam seedha wallet mein</b>",
        f"   Top 1-3: ₹{TOP3_TARGET:,}+ kharid par milega",
        f"   Top 4-10: ₹{TOP10_TARGET:,}+ kharid par milega",
    ])
    return "\n".join(lines), kb([back_row()])


def calculate_monthly_winners(month_key: str):
    cur.execute(
        """
        SELECT o.user_id, COALESCE(u.name, 'User'), SUM(o.price) AS m_spent
        FROM orders o LEFT JOIN users u ON u.user_id = o.user_id
        WHERE strftime('%Y-%m', o.created_at) = ?
        GROUP BY o.user_id HAVING m_spent > 0 ORDER BY m_spent DESC LIMIT 10
        """,
        (month_key,),
    )
    rows = cur.fetchall()
    winners = []
    for rank, (uid_, uname, m_spent) in enumerate(rows, 1):
        spent_int = int(m_spent or 0)
        eligible = spent_int >= (TOP3_TARGET if rank <= 3 else TOP10_TARGET)
        if not eligible:
            continue
        prize = get_rank_prize(rank)
        cur.execute("SELECT 1 FROM monthly_payouts WHERE month_key=? AND user_id=?", (month_key, uid_))
        if cur.fetchone():
            continue
        winners.append({"user_id": uid_, "name": uname or "User", "rank": rank, "spent": spent_int, "prize": prize})
    return winners


def process_monthly_payout(month_key: str):
    winners = calculate_monthly_winners(month_key)
    if not winners:
        return 0, 0, []
    total_prize = 0
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    for w in winners:
        cur.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (w["prize"], w["user_id"]))
        cur.execute(
            "INSERT OR IGNORE INTO monthly_payouts (month_key, user_id, rank, prize, paid_at) VALUES (?, ?, ?, ?, ?)",
            (month_key, w["user_id"], w["rank"], w["prize"], now_str),
        )
        total_prize += w["prize"]
    conn.commit()
    for w in winners:
        try:
            bot.send_message(
                w["user_id"],
                f"🎉 <b>Congratulations {esc(w['name'])}!</b>\n\n"
                f"🏆 <b>{month_key} Monthly Top Buyers</b>\n"
                f"🥇 Rank: <b>#{w['rank']}</b>\n"
                f"💸 Spent: <b>₹{w['spent']:,}</b>\n"
                f"🎁 Prize Won: <b>₹{w['prize']:,}</b>\n\n"
                f"💰 Aapke wallet me <b>₹{w['prize']:,}</b> add ho gaye hain!",
            )
        except Exception:
            pass
    return len(winners), total_prize, winners


# ==================================================
# RESET KEY FLOW
# ==================================================
def screen_reset_key(user_id: int, name: str):
    get_user(user_id, name)
    cur.execute(
        "SELECT id, product_name, COALESCE(plan_name,''), key_code FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 10",
        (user_id,),
    )
    orders = cur.fetchall()
    lines = ["🔄 — <b>RESET KEY</b> — 🔄", "_____________________", "Apni key select karo (ya manually enter karo):", ""]
    markup = InlineKeyboardMarkup()
    if orders:
        for oid, pname, plname, key in orders:
            short = key if len(key) <= 22 else key[:22] + "..."
            markup.add(btn(f"🔑 {pname[:14]} | {short}", f"rko:{oid}", style="success"))
        lines.append(f"🗂 Aapke {len(orders)} recent keys 👇")
    else:
        lines.append("🚫 Abhi koi purchased key nahi mili.")
    markup.add(btn("⌨️ Enter Key Manually", "rk_manual", style="primary"))
    markup.add(btn("📊 Reset Status", "rk_status", style="primary"))
    markup.add(btn("🔙 Back", "back_main", style="primary"))
    return "\n".join(lines), markup


def screen_reset_pick_provider(user_id: int, key: str):
    pending_reset[user_id] = {"key": key}
    providers = fetch_reset_providers()
    if not providers:
        return (
            f"🔄 — <b>RESET KEY</b> —\n\n🔑 Key: <code>{esc(key)}</code>\n\n⚠️ Provider list API se nahi mili.",
            kb([[btn("🔄 Retry", "rk_refresh", style="success")], back_row("reset_key")]),
        )
    lines = ["🔄 — <b>RESET KEY</b> —", "_____________________", f"🔑 Key: <code>{esc(key)}</code>", "", "👇 Hack/Provider select karo:"]
    markup = InlineKeyboardMarkup()
    for p in providers[:20]:
        markup.add(btn(f"🛠 {p['name']} (ID {p['id']})", f"rkp:{p['id']}", style="success"))
    markup.add(btn("🔄 Refresh Providers", "rk_refresh", style="primary"))
    markup.add(btn("🔙 Back", "reset_key", style="primary"))
    return "\n".join(lines), markup


def do_reset_key(user_id: int, provider_id: str, key: str):
    pending_reset[user_id] = {"key": key, "provider_id": str(provider_id)}
    res = reseller_api_post("reset_key", {"provider_id": str(provider_id), "key": key}, timeout=40)
    j = res.get("json")
    raw = res.get("raw") or ""
    if isinstance(j, dict) and str(j.get("status", "")).lower() == "success":
        msg = j.get("msg", "Device reset successfully")
        key_out = j.get("key", key)
        limit = j.get("daily_limit", "-")
        used = j.get("used_today", "-")
        left = j.get("left_today", "-")
        refill = j.get("refills_in_seconds", "")
        refill_txt = format_seconds(refill) if refill != "" else "-"
        text = (
            "✅ <b>RESET SUCCESSFUL</b>\n─────────────────────\n"
            f"💬 {esc(msg)}\n🔑 Key: <code>{esc(key_out)}</code>\n🛠 Provider ID: <code>{esc(provider_id)}</code>\n\n"
            "📊 <b>Daily Limit</b>\n"
            f"• Limit: <b>{esc(limit)}</b>\n• Used Today: <b>{esc(used)}</b>\n"
            f"• Left Today: <b>{esc(left)}</b>\n• Refill In: <b>{esc(refill_txt)}</b>"
        )
        return text, kb([
            [btn("🔍 Check Key", "rk_check", style="primary")],
            [btn("🔁 Reset Another", "reset_key", style="success")],
            back_row("back_main"),
        ])
    err = (j or {}).get("msg") if isinstance(j, dict) else None
    err = err or res.get("error") or raw or "Unknown error"
    text = (
        "❌ <b>RESET FAILED</b>\n─────────────────────\n"
        f"💬 {esc(err)}\n🔑 Key: <code>{esc(key)}</code>\n🛠 Provider ID: <code>{esc(provider_id)}</code>"
    )
    return text, kb([
        [btn("🔄 Try Again", f"rkp:{provider_id}", style="success")],
        [btn("🔍 Check Key", "rk_check", style="primary")],
        back_row("reset_key"),
    ])


def do_check_key(user_id: int):
    state = pending_reset.get(user_id)
    if not state or not state.get("key") or not state.get("provider_id"):
        return "❌ Pehle key & provider select karo.", kb([back_row("reset_key")])
    key, provider_id = state["key"], state["provider_id"]
    res = reseller_api_post("check_key", {"provider_id": str(provider_id), "key": key}, timeout=30)
    j = res.get("json")
    raw = res.get("raw") or ""
    if isinstance(j, dict) and str(j.get("status", "")).lower() == "success":
        hack = j.get("hack", "-")
        details = j.get("details") or {}
        panel = j.get("panel_info") or {}
        resets_today = j.get("key_resets_today", "-")
        lines = [
            "🔍 <b>KEY CHECK</b>", "─────────────────────",
            f"🔑 Key: <code>{esc(key)}</code>", f"🛠 Hack: <b>{esc(hack)}</b>",
            f"🔄 Resets Today: <b>{esc(resets_today)}</b>",
        ]
        if details:
            lines.append("\n📋 <b>Details</b>")
            for k, v in details.items():
                lines.append(f"• {esc(k)}: <b>{esc(v)}</b>")
        if panel:
            lines.append("\n📦 <b>Panel Info</b>")
            for k, v in panel.items():
                lines.append(f"• {esc(k)}: <b>{esc(v)}</b>")
        text = "\n".join(lines)
    else:
        err = (j or {}).get("msg") if isinstance(j, dict) else None
        err = err or res.get("error") or raw or "Check failed"
        text = f"❌ <b>CHECK FAILED</b>\n─────────────────────\n💬 {esc(err)}\n🔑 <code>{esc(key)}</code>"
    return text, kb([[btn("🔁 Reset Key Now", f"rkp:{provider_id}", style="success")], [btn("🔄 Reset Another", "reset_key", style="primary")], back_row("back_main")])


def do_reset_status():
    res = reseller_api_post("reset_status", timeout=25)
    j = res.get("json")
    raw = res.get("raw") or ""
    if isinstance(j, dict):
        lines = ["📊 <b>RESET STATUS</b>", "─────────────────────"]
        for k, v in j.items():
            lines.append(f"• {esc(k)}: <b>{esc(v)}</b>")
        text = "\n".join(lines)
    else:
        text = "📊 <b>RESET STATUS</b>\n─────────────────────\n" + esc(res.get("error") or raw or "No data")
    return text, kb([back_row("reset_key")])


# ==================================================
# 💎 RESELLER PREMIUM SYSTEM
# ==================================================
def generate_reseller_api_key():
    return "jitu_" + secrets.token_urlsafe(32)


def get_reseller_account(user_id):
    cur.execute("SELECT * FROM reseller_accounts WHERE user_id=?", (user_id,))
    row = cur.fetchone()
    if not row:
        return None
    return {
        "id": row[0], "user_id": row[1], "api_key": row[2], "status": row[3],
        "discount_percent": row[4], "created_at": row[5],
        "total_api_orders": row[6], "total_api_spent": row[7], "last_used": row[8],
    }


def is_reseller(user_id):
    acc = get_reseller_account(user_id)
    return bool(acc and acc["status"] == "active")


def _do_single_purchase(plan_id, user_id, discount_override=None):
    u = get_user(user_id)
    if u[14] == 1:
        return False, None, "Account banned"
    cur.execute(
        "SELECT p.id, p.name, p.reseller_pid, p.api_name, pl.plan_name, pl.duration_value, pl.duration_unit, pl.price "
        "FROM plans pl JOIN products p ON pl.product_id=p.id WHERE pl.id=? AND pl.active=1 AND p.active=1",
        (plan_id,),
    )
    row = cur.fetchone()
    if not row:
        return False, None, "Plan not available"
    pid, pname, rpid, p_api_name, plname, dval, dunit, price = row
    dur = format_duration(dval, dunit)
    if discount_override is not None:
        final_price = int(price * (100 - discount_override) / 100)
    else:
        disc = active_discount(u)
        final_price = max(0, int(price) - disc)
    final_price = max(0, final_price)
    balance = int(u[3])
    if balance < final_price:
        return False, None, f"Insufficient balance (need ₹{final_price}, have ₹{balance})"

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    rpid = (rpid or "").strip()
    if rpid:
        ok, result = call_reseller_buy(rpid, api_duration(dval, dunit), 1)
        if not ok:
            return False, None, f"API Error: {result}"
        key_val = result
        method_txt = "API Purchase"
        api_txt = (p_api_name or "").strip() or get_setting("api_provider_name") or "JITU API"
    else:
        cur.execute("SELECT id, key_value FROM keys WHERE plan_id=? AND is_sold=0 LIMIT 1", (plan_id,))
        krow = cur.fetchone()
        if not krow:
            return False, None, "Out of stock"
        cur.execute("UPDATE keys SET is_sold=1, sold_to=?, sold_at=? WHERE id=?", (user_id, now_str, krow[0]))
        key_val = krow[1]
        method_txt = "Wallet Balance"
        api_txt = "Local Stock"

    order_code = generate_order_id()
    new_bal = balance - final_price
    cur.execute(
        "UPDATE users SET balance=?, orders=orders+1, spent=spent+?, discount=0, discount_until=NULL WHERE user_id=?",
        (new_bal, final_price, user_id),
    )
    cur.execute(
        "INSERT INTO orders (user_id, product_name, plan_name, duration_text, price, key_code, created_at, order_code) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (user_id, pname, plname, dur, final_price, key_val, now_str, order_code),
    )
    conn.commit()
    return True, {
        "product_name": pname, "plan_name": plname, "duration": dur,
        "price": final_price, "key": key_val, "order_code": order_code,
        "method": method_txt, "api": api_txt, "new_balance": new_bal,
    }, None


def process_reseller_purchase(user_id, name):
    existing = get_reseller_account(user_id)
    if existing:
        text, markup = screen_reseller_dashboard(user_id, name)
        return "ℹ️ Aap pehle se reseller ho!\n\n" + text, markup

    u = get_user(user_id, name)
    price = int(float(get_setting("reseller_plan_price") or RESELLER_PLAN_PRICE))
    balance = int(u[3])
    if balance < price:
        return (
            f"❌ <b>Insufficient Balance</b>\n\n"
            f"💎 Reseller Plan: ₹{price}\n"
            f"💼 Your Balance: ₹{balance}\n"
            f"📊 Need: <b>₹{price - balance}</b> more\n\n"
            "Add balance and try again.",
            kb([[btn("💰 Add Balance", "add_balance", style="success")], back_row("vip_reseller")]),
        )

    api_key = generate_reseller_api_key()
    discount = float(get_setting("reseller_discount_percent") or RESELLER_DEFAULT_DISCOUNT)
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    cur.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (price, user_id))
    cur.execute(
        "INSERT INTO reseller_accounts (user_id, api_key, status, discount_percent, created_at) "
        "VALUES (?, ?, 'active', ?, ?)",
        (user_id, api_key, discount, now),
    )
    conn.commit()

    for aid in ADMIN_IDS:
        try:
            bot.send_message(
                aid,
                f"💎 <b>NEW RESELLER ACTIVATED</b>\n─────────────────────\n"
                f"👤 User: <b>{esc(name)}</b> (<code>{user_id}</code>)\n"
                f"💰 Paid: ₹{price}\n"
                f"🔑 API Key: <code>{api_key}</code>\n"
                f"🎁 Discount: {int(discount)}%\n"
                f"🕒 {now}",
            )
        except Exception:
            pass

    text = (
        "🎉 <b>YOU ARE NOW A RESELLER!</b>\n"
        "─────────────────────\n"
        f"🔑 <b>Your API Key:</b>\n<code>{api_key}</code>\n\n"
        f"💰 Paid: ₹{price}\n"
        f"🎁 Discount: <b>{int(discount)}%</b>\n"
        f"💼 New Balance: ₹{balance - price}\n"
        "─────────────────────\n\n"
        "📖 <b>Next Steps:</b>\n"
        "1️⃣ Save your API key safely\n"
        "2️⃣ Read documentation\n"
        "3️⃣ Top up your wallet\n"
        "4️⃣ Start selling!\n\n"
        "⚠️ Never share your API key!"
    )
    markup = kb([
        [btn("📊 Dashboard", "reseller_dashboard", style="success")],
        [btn("📖 API Documentation", "reseller_docs", style="primary")],
        [btn("💰 Add Balance", "add_balance", style="success")],
        back_row(),
    ])
    return text, markup


def process_reseller_regen_key(user_id, name):
    acc = get_reseller_account(user_id)
    if not acc:
        return screen_vip(user_id, name)
    new_key = generate_reseller_api_key()
    cur.execute("UPDATE reseller_accounts SET api_key=? WHERE user_id=?", (new_key, user_id))
    conn.commit()
    return (
        f"✅ <b>API Key Regenerated!</b>\n\n"
        f"🔑 New Key:\n<code>{new_key}</code>\n\n"
        "⚠️ Purani key ab kaam nahi karegi. Apne code me update karo!",
        kb([[btn("📊 Back to Dashboard", "reseller_dashboard", style="success")]]),
    )


def screen_vip(user_id=None, name=None):
    if user_id is None:
        return "💎 VIP Reseller", kb([back_row()])
    acc = get_reseller_account(user_id)
    if acc:
        return screen_reseller_dashboard(user_id, name or "User")

    u = get_user(user_id, name or "User")
    price = int(float(get_setting("reseller_plan_price") or RESELLER_PLAN_PRICE))
    discount = int(float(get_setting("reseller_discount_percent") or RESELLER_DEFAULT_DISCOUNT))
    text = (
        "💎 — <b>VIP RESELLER PREMIUM</b> — 💎\n\n"
        f"🔓 <b>One-Time Setup: ₹{price}</b>\n\n"
        "✨ <b>What you get:</b>\n"
        "✅ Personal API Key (unique)\n"
        "✅ Full API Documentation\n"
        f"✅ {discount}% Discount on all products\n"
        "✅ Unlimited API calls\n"
        "✅ Own shop setup\n"
        "✅ Track orders dashboard\n\n"
        "🛠 <b>How it works:</b>\n"
        "1️⃣ Pay ₹149 one-time\n"
        "2️⃣ Get your API key instantly\n"
        "3️⃣ Integrate into your own bot/site\n"
        "4️⃣ Buy at discount, sell at retail\n"
        "5️⃣ Profit! 💰\n\n"
        f"💼 Your Balance: <b>₹{int(u[3])}</b>"
    )
    markup = kb([
        [btn(f"🛒 Buy Reseller Plan — ₹{price}", "reseller_buy", style="success")],
        [btn("📖 View Documentation", "reseller_docs", style="primary")],
        [btn("💬 Contact Support", "support", style="success")],
        back_row(),
    ])
    return text, markup


def screen_reseller_dashboard(user_id, name):
    acc = get_reseller_account(user_id)
    if not acc:
        return screen_vip(user_id, name)
    u = get_user(user_id, name)
    base_url = get_setting("reseller_api_base_url") or f"http://localhost:{get_setting('reseller_api_port') or 8080}"
    status_emoji = "✅" if acc["status"] == "active" else "⛔"
    text = (
        "📊 — <b>RESELLER DASHBOARD</b> — 📊\n"
        "─────────────────────\n"
        f"🔑 <b>API Key:</b>\n<code>{acc['api_key']}</code>\n\n"
        f"🌐 <b>Base URL:</b>\n<code>{esc(base_url)}/api/v1/</code>\n\n"
        f"💰 Wallet Balance: <b>₹{int(u[3])}</b>\n"
        f"🎁 Your Discount: <b>{int(acc['discount_percent'])}%</b>\n"
        f"📦 Total API Orders: <b>{acc['total_api_orders']}</b>\n"
        f"💸 Total API Spent: <b>₹{int(acc['total_api_spent'])}</b>\n"
        f"🕒 Last Used: {acc['last_used'] or 'Never'}\n"
        f"📅 Joined: {acc['created_at']}\n"
        "─────────────────────\n"
        f"{status_emoji} Status: <b>{acc['status'].upper()}</b>"
    )
    markup = kb([
        [btn("📖 API Documentation", "reseller_docs", style="success")],
        [btn("📋 Recent API Orders", "reseller_api_orders", style="primary")],
        [btn("💰 Add Balance", "add_balance", style="success")],
        [btn("🔑 Regenerate API Key", "reseller_regen_key", style="danger")],
        [btn("🛒 Shop Now", "shop", style="primary")],
        back_row(),
    ])
    return text, markup


def screen_reseller_docs_telegram():
    base_url = get_setting("reseller_api_base_url") or f"http://localhost:{get_setting('reseller_api_port') or 8080}"
    text = (
        "📖 — <b>API DOCUMENTATION</b> — 📖\n"
        "─────────────────────\n\n"
        f"🌐 <b>Base URL:</b>\n<code>{esc(base_url)}/api/v1/</code>\n\n"
        "🔐 <b>Authentication</b>\n"
        "Send API key in header:\n"
        "<code>X-API-Key: jitu_xxxxx</code>\n\n"
        "📡 <b>Endpoints</b>\n\n"
        "<b>1. GET /health</b>\nCheck API status\n\n"
        "<b>2. GET /balance</b>\nYour balance & stats\n\n"
        "<b>3. GET /products</b>\nProducts with your discounted prices\n\n"
        "<b>4. POST /buy</b>\nBuy a key\n"
        'Body: <code>{"plan_id": 5, "quantity": 1, "reference": "my-ref"}</code>\n\n'
        "<b>5. GET /orders</b>\nRecent API orders\n\n"
        "<b>6. GET /docs</b>\nFull HTML docs (browser me kholo)\n\n"
        "─────────────────────\n"
        "📝 <b>Sample (Python):</b>\n"
        "<code>import requests\n"
        "r = requests.post(\n"
        "  BASE + '/buy',\n"
        "  headers={'X-API-Key': 'YOUR_KEY'},\n"
        "  json={'plan_id': 5, 'quantity': 1}\n"
        ")\n"
        "print(r.json())</code>\n\n"
        "🔗 Full docs browser me: <code>/api/v1/docs</code>"
    )
    return text, kb([
        [btn("📊 Back to Dashboard", "reseller_dashboard", style="success")],
        back_row(),
    ])


def screen_reseller_api_orders(user_id):
    cur.execute(
        "SELECT order_code, buyer_ref, product_name, plan_name, duration_text, price, key_code, created_at "
        "FROM reseller_orders WHERE reseller_user_id=? ORDER BY id DESC LIMIT 15",
        (user_id,),
    )
    rows = cur.fetchall()
    lines = ["📋 — <b>YOUR API ORDERS</b> — 📋", "─────────────────────"]
    if not rows:
        lines.append("🚫 Abhi tak koi API order nahi hai.")
    else:
        for ocode, ref, pname, plname, dur, price, key, dt in rows:
            lines.append(
                f"🧾 <code>{esc(ocode)}</code>\n"
                f"📦 {esc(pname)} — {esc(plname)} ({esc(dur)})\n"
                f"💰 ₹{int(price)} | 🔑 <code>{esc(key)}</code>\n"
                f"📝 Ref: {esc(ref or '-')}\n"
                f"🕒 {dt}\n"
            )
    lines.append("─────────────────────")
    return "\n".join(lines), kb([btn("📊 Dashboard", "reseller_dashboard", style="success")])


def reseller_api_buy(user_id, plan_id, quantity, reference):
    acc = get_reseller_account(user_id)
    if not acc:
        return {"success": False, "error": "Not a reseller"}
    if acc["status"] != "active":
        return {"success": False, "error": f"Account {acc['status']}"}

    discount = float(acc["discount_percent"])
    orders = []
    total_paid = 0
    failed_at = None

    for i in range(quantity):
        ok, data, err = _do_single_purchase(plan_id, user_id, discount_override=discount)
        if ok:
            orders.append(data)
            total_paid += data["price"]
        else:
            failed_at = i
            if not orders:
                return {"success": False, "error": err}
            break

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    for o in orders:
        cur.execute(
            "INSERT INTO reseller_orders (reseller_user_id, buyer_ref, product_name, plan_name, duration_text, price, key_code, order_code, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, reference, o["product_name"], o["plan_name"], o["duration"], o["price"], o["key"], o["order_code"], now),
        )
    conn.commit()
    cur.execute(
        "UPDATE reseller_accounts SET total_api_orders = total_api_orders + ?, total_api_spent = total_api_spent + ?, last_used = ? WHERE user_id = ?",
        (len(orders), total_paid, now, user_id),
    )
    conn.commit()

    u = get_user(user_id)
    result_data = {
        "orders": [
            {"order_code": o["order_code"], "key": o["key"], "product": o["product_name"],
             "plan": o["plan_name"], "duration": o["duration"], "price": o["price"]}
            for o in orders
        ],
        "quantity_delivered": len(orders),
        "quantity_requested": quantity,
        "total_paid": total_paid,
        "balance_after": int(u[3]),
        "reference": reference,
    }
    if failed_at is not None:
        result_data["partial_failure"] = f"Delivered {len(orders)}/{quantity}, error at #{failed_at + 1}"

    for aid in ADMIN_IDS:
        try:
            bot.send_message(
                aid,
                f"💎 <b>RESELLER API ORDER</b>\n\n"
                f"👤 Reseller: <code>{user_id}</code>\n"
                f"📦 Qty: {len(orders)}/{quantity}\n"
                f"💰 Total: ₹{total_paid}\n"
                f"📝 Ref: <code>{esc(reference)}</code>\n"
                f"🕒 {now}",
            )
        except Exception:
            pass
    return {"success": True, "data": result_data}


# ==================================================
# 💎 RESELLER ADMIN - DEEP VIEW (Multi-Admin Sync)
# ==================================================
def admin_reseller_main():
    cur.execute("SELECT COUNT(*), COALESCE(SUM(total_api_orders),0), COALESCE(SUM(total_api_spent),0) FROM reseller_accounts")
    total_resellers, total_orders, total_spent = cur.fetchone()
    cur.execute("SELECT COUNT(*) FROM reseller_accounts WHERE status='active'")
    active_resellers = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*), COALESCE(SUM(price),0) FROM reseller_orders")
    all_orders_cnt, all_orders_amt = cur.fetchone()

    month_key = datetime.now().strftime("%Y-%m")
    cur.execute("""
        SELECT reseller_user_id, COUNT(*), COALESCE(SUM(price),0)
        FROM reseller_orders WHERE strftime('%Y-%m', created_at) = ?
        GROUP BY reseller_user_id ORDER BY SUM(price) DESC LIMIT 5
    """, (month_key,))
    top = cur.fetchall()

    lines = [
        "💎 <b>RESELLER MANAGEMENT</b>",
        "─────────────────────",
        f"👥 Total Resellers: <b>{total_resellers}</b>",
        f"✅ Active: <b>{active_resellers}</b>",
        f"📦 Total Keys Sold: <b>{all_orders_cnt}</b>",
        f"💰 Total Revenue: <b>₹{int(all_orders_amt)}</b>",
        "─────────────────────",
    ]
    if top:
        lines.append(f"🔥 <b>Top 5 ({month_key})</b>")
        for i, (uid_, cnt, amt) in enumerate(top, 1):
            u = get_user(uid_)
            lines.append(f"  {i}. {esc(u[1])} → {cnt} keys | ₹{int(amt)}")
        lines.append("─────────────────────")
    lines.append("👇 Reseller select karo (spent ↓):")

    cur.execute("SELECT user_id, status, discount_percent, total_api_orders, total_api_spent FROM reseller_accounts ORDER BY total_api_spent DESC")
    rows = cur.fetchall()
    markup = InlineKeyboardMarkup()
    for uid_, st, disc, ords, spent in rows[:25]:
        u = get_user(uid_)
        icon = "✅" if st == "active" else "⛔"
        markup.add(btn(
            f"{icon} {u[1][:18]} | {ords}k | ₹{int(spent)}",
            f"a:reseller_view:{uid_}",
            style="primary" if st == "active" else "danger"
        ))
    markup.add(btn("📋 All Reseller Orders", "a:reseller_orders_all:0", style="success"))
    markup.add(btn("🏆 Top Resellers", "a:reseller_top", style="success"))
    markup.add(btn("🔙 Admin Home", "a:main", style="primary"))
    return "\n".join(lines), markup


def admin_reseller_view_enhanced(target):
    acc = get_reseller_account(target)
    if not acc:
        return "❌ Reseller not found", kb([btn("🔙 Back", "a:reseller", style="primary")])
    u = get_user(target)

    cur.execute("SELECT COUNT(*), COALESCE(SUM(price),0) FROM reseller_orders WHERE reseller_user_id=?", (target,))
    ord_cnt, ord_amt = cur.fetchone()

    month_key = datetime.now().strftime("%Y-%m")
    cur.execute(
        "SELECT COUNT(*), COALESCE(SUM(price),0) FROM reseller_orders WHERE reseller_user_id=? AND strftime('%Y-%m', created_at)=?",
        (target, month_key),
    )
    m_cnt, m_amt = cur.fetchone()

    cur.execute(
        "SELECT COALESCE(product_name,'?'), COUNT(*) FROM reseller_orders WHERE reseller_user_id=? GROUP BY product_name ORDER BY COUNT(*) DESC LIMIT 3",
        (target,),
    )
    top_prods = cur.fetchall()

    text = (
        "💎 <b>RESELLER DETAILS</b>\n"
        "─────────────────────\n"
        f"👤 <b>{esc(u[1])}</b> (<code>{target}</code>)\n"
        f"💰 Balance: ₹{int(u[3])}\n"
        f"🔑 API Key: <code>{acc['api_key']}</code>\n"
        f"🎁 Discount: <b>{int(acc['discount_percent'])}%</b>\n"
        f"🔄 Status: <b>{acc['status'].upper()}</b>\n"
        "─────────────────────\n"
        f"📦 Total Keys Sold: <b>{ord_cnt}</b>\n"
        f"💸 Total Earned: <b>₹{int(ord_amt)}</b>\n"
        f"📅 This Month ({month_key}): <b>{m_cnt}</b> keys | <b>₹{int(m_amt)}</b>\n"
    )
    if top_prods:
        text += "─────────────────────\n🔥 <b>Top Products</b>\n"
        for pn, cnt in top_prods:
            text += f"  • {esc(pn)}: {cnt} keys\n"
    text += (
        "─────────────────────\n"
        f"🕒 Joined: {acc['created_at']}\n"
        f"📅 Last Used: {acc['last_used'] or 'Never'}"
    )

    toggle_label = "⛔ Suspend" if acc["status"] == "active" else "✅ Activate"
    markup = kb([
        [btn(f"📋 View All Orders ({ord_cnt})", f"a:reseller_orders:{target}:0", style="success")],
        [btn(toggle_label, f"a:reseller_toggle:{target}", style="danger" if acc["status"] == "active" else "success"),
         btn("🎁 Set Discount", f"a:reseller_setdisc:{target}", style="primary")],
        [btn("🔑 Regen API Key", f"a:reseller_regen:{target}", style="danger")],
        [btn("🔙 Back to List", "a:reseller", style="primary")],
    ])
    return text, markup


def admin_reseller_orders_page(target, page=0, page_size=8):
    cur.execute(
        "SELECT order_code, buyer_ref, product_name, plan_name, duration_text, price, key_code, created_at "
        "FROM reseller_orders WHERE reseller_user_id=? ORDER BY id DESC LIMIT ? OFFSET ?",
        (target, page_size, page * page_size),
    )
    rows = cur.fetchall()
    cur.execute("SELECT COUNT(*), COALESCE(SUM(price),0) FROM reseller_orders WHERE reseller_user_id=?", (target,))
    total, total_amt = cur.fetchone()

    u = get_user(target)
    total_pages = max(1, (total + page_size - 1) // page_size)
    lines = [
        f"📋 <b>API ORDERS — {esc(u[1])}</b>",
        "─────────────────────",
        f"👤 <code>{target}</code>",
        f"📦 Total: <b>{total}</b> keys | 💰 <b>₹{int(total_amt)}</b>",
        f"📄 Page {page + 1}/{total_pages}",
        "─────────────────────",
    ]
    if not rows:
        lines.append("🚫 No orders")
    for ocode, ref, pname, plname, dur, price, key, dt in rows:
        lines.append(
            f"🧾 <code>{esc(ocode)}</code> | ₹{int(price)}\n"
            f"📦 {esc(pname)} — {esc(plname)}\n"
            f"⏳ {esc(dur)} | 🔑 <code>{esc(key)}</code>\n"
            f"📝 Ref: {esc(ref or '-')}\n"
            f"🕒 {dt}\n"
        )
    lines.append("─────────────────────")

    markup = InlineKeyboardMarkup()
    nav = []
    if page > 0:
        nav.append(btn("◀️ Prev", f"a:reseller_orders_p:{target}:{page - 1}", style="primary"))
    if page < total_pages - 1:
        nav.append(btn("Next ▶️", f"a:reseller_orders_p:{target}:{page + 1}", style="primary"))
    if nav:
        markup.add(*nav)
    markup.add(btn("🔙 Back", f"a:reseller_view:{target}", style="primary"))
    return "\n".join(lines), markup


def admin_all_reseller_orders_page(page=0, page_size=8):
    cur.execute(
        "SELECT order_code, reseller_user_id, buyer_ref, product_name, plan_name, duration_text, price, key_code, created_at "
        "FROM reseller_orders ORDER BY id DESC LIMIT ? OFFSET ?",
        (page_size, page * page_size),
    )
    rows = cur.fetchall()
    cur.execute("SELECT COUNT(*), COALESCE(SUM(price),0) FROM reseller_orders")
    total, total_amt = cur.fetchone()

    total_pages = max(1, (total + page_size - 1) // page_size)
    lines = [
        "📋 <b>ALL RESELLER ORDERS</b>",
        "─────────────────────",
        f"📦 Total: <b>{total}</b> keys | 💰 <b>₹{int(total_amt)}</b>",
        f"📄 Page {page + 1}/{total_pages}",
        "─────────────────────",
    ]
    if not rows:
        lines.append("🚫 No orders")
    for ocode, ruid, ref, pname, plname, dur, price, key, dt in rows:
        u = get_user(ruid)
        lines.append(
            f"👤 {esc(u[1])} (<code>{ruid}</code>) | ₹{int(price)}\n"
            f"🧾 <code>{esc(ocode)}</code>\n"
            f"📦 {esc(pname)} — {esc(plname)} | ⏳ {esc(dur)}\n"
            f"🔑 <code>{esc(key)}</code>\n"
            f"🕒 {dt}\n"
        )
    lines.append("─────────────────────")

    markup = InlineKeyboardMarkup()
    nav = []
    if page > 0:
        nav.append(btn("◀️ Prev", f"a:reseller_orders_all:{page - 1}", style="primary"))
    if page < total_pages - 1:
        nav.append(btn("Next ▶️", f"a:reseller_orders_all:{page + 1}", style="primary"))
    if nav:
        markup.add(*nav)
    markup.add(btn("🔙 Back", "a:reseller", style="primary"))
    return "\n".join(lines), markup


def admin_reseller_top():
    month_key = datetime.now().strftime("%Y-%m")
    cur.execute("""
        SELECT reseller_user_id, COUNT(*), COALESCE(SUM(price),0)
        FROM reseller_orders WHERE strftime('%Y-%m', created_at) = ?
        GROUP BY reseller_user_id ORDER BY SUM(price) DESC LIMIT 10
    """, (month_key,))
    month_rows = cur.fetchall()

    cur.execute("""
        SELECT reseller_user_id, COUNT(*), COALESCE(SUM(price),0)
        FROM reseller_orders GROUP BY reseller_user_id ORDER BY SUM(price) DESC LIMIT 10
    """)
    all_time = cur.fetchall()

    lines = [
        "🏆 <b>TOP RESELLERS</b>",
        "─────────────────────",
        f"📅 <b>{month_key} (This Month)</b>",
    ]
    if not month_rows:
        lines.append("   No orders this month")
    else:
        for i, (uid_, cnt, amt) in enumerate(month_rows, 1):
            u = get_user(uid_)
            medal = "🥇" if i == 1 else "🥈" if i == 2 else "🥉" if i == 3 else f"#{i}"
            lines.append(f"{medal} {esc(u[1])} → {cnt} keys | ₹{int(amt)}")

    lines.append("─────────────────────")
    lines.append("🌟 <b>All Time Top 10</b>")
    if not all_time:
        lines.append("   No orders")
    else:
        for i, (uid_, cnt, amt) in enumerate(all_time, 1):
            u = get_user(uid_)
            lines.append(f"{i}. {esc(u[1])} → {cnt} keys | ₹{int(amt)}")
    lines.append("─────────────────────")
    return "\n".join(lines), kb([btn("🔙 Back", "a:reseller", style="primary")])


def handle_admin_reseller_callback(user_id, data):
    if data == "a:reseller":
        return admin_reseller_main()

    if data.startswith("a:reseller_view:"):
        target = int(data.split(":")[2])
        return admin_reseller_view_enhanced(target)

    if data.startswith("a:reseller_orders_all:"):
        page = int(data.split(":")[2])
        return admin_all_reseller_orders_page(page)

    if data.startswith("a:reseller_orders_p:"):
        parts = data.split(":")
        return admin_reseller_orders_page(int(parts[2]), int(parts[3]))

    if data.startswith("a:reseller_orders:"):
        parts = data.split(":")
        return admin_reseller_orders_page(int(parts[2]), int(parts[3]))

    if data == "a:reseller_top":
        return admin_reseller_top()

    if data.startswith("a:reseller_toggle:"):
        target = int(data.split(":")[2])
        acc = get_reseller_account(target)
        if not acc:
            return "❌ Not found", kb([btn("🔙 Back", "a:reseller", style="primary")])
        new_status = "suspended" if acc["status"] == "active" else "active"
        cur.execute("UPDATE reseller_accounts SET status=? WHERE user_id=?", (new_status, target))
        conn.commit()
        text, markup = admin_reseller_view_enhanced(target)
        return f"✅ Status: <b>{new_status.upper()}</b>\n\n" + text, markup

    if data.startswith("a:reseller_setdisc:"):
        target = int(data.split(":")[2])
        admin_state[user_id] = {"action": "a_reseller_discount", "data": {"target": target}}
        return f"🎁 Reseller <code>{target}</code> ka naya <b>discount %</b> bhejo (0-90):", kb([btn("❌ Cancel", "a:cancel", style="danger")])

    if data.startswith("a:reseller_regen:"):
        target = int(data.split(":")[2])
        new_key = generate_reseller_api_key()
        cur.execute("UPDATE reseller_accounts SET api_key=? WHERE user_id=?", (new_key, target))
        conn.commit()
        text, markup = admin_reseller_view_enhanced(target)
        return f"✅ New API Key:\n<code>{new_key}</code>\n\n" + text, markup

    return "❓ Unknown reseller action", kb([btn("🔙 Back", "a:reseller", style="primary")])


# ==================================================
# ADMIN PANEL
# ==================================================
def admin_main_screen():
    cur.execute("SELECT COUNT(*) FROM users")
    total_users = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM orders")
    total_orders = cur.fetchone()[0]
    cur.execute("SELECT COALESCE(SUM(price),0) FROM orders")
    revenue = int(cur.fetchone()[0])
    cur.execute("SELECT COUNT(*) FROM products WHERE active=1")
    total_prods = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM plans WHERE active=1")
    total_plans = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM products WHERE active=1 AND reseller_pid != ''")
    api_products = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM deposits WHERE status='auto_wait'")
    pending_deps = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM reseller_accounts WHERE status='active'")
    active_resellers = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*), COALESCE(SUM(price),0) FROM reseller_orders")
    reseller_keys, reseller_rev = cur.fetchone()

    text = (
        "🛡️ <b>ADMIN CONTROL PANEL</b>\n─────────────────────\n"
        f"🏪 Bot Name: <b>{esc(get_setting('bot_name'))}</b>\n"
        f"👥 Total Users: <b>{total_users}</b>\n🧾 Total Orders: <b>{total_orders}</b>\n"
        f"💰 Total Revenue: <b>₹{revenue}</b>\n📦 Products: <b>{total_prods}</b> | Plans: <b>{total_plans}</b>\n"
        f"🔌 API Linked Products: <b>{api_products}</b>\n"
        f"💎 Resellers: <b>{active_resellers}</b> | 📦 Keys: <b>{reseller_keys}</b> | 💰 Rev: <b>₹{int(reseller_rev)}</b>\n"
        f"⏳ Pending Deposits: <b>{pending_deps}</b>\n"
        "─────────────────────"
    )
    markup = kb([
        [btn("📦 Products", "a:prod", style="primary"), btn("📋 Plans", "a:plan", style="primary")],
        [btn("🔑 Keys", "a:key", style="success"), btn("👥 Users Control", "a:users", style="primary")],
        [btn("📢 Broadcast", "a:bcast", style="danger"), btn("🧾 All Orders", "a:orders", style="primary")],
        [btn("🏆 Monthly Prize Payout", "a:prize_menu", style="success")],
        [btn("💎 Reseller Management", "a:reseller", style="success")],
        [btn("📊 API Reset Status", "a:reset_status", style="primary")],
        [btn("⚙️ Settings & Bot Name", "a:set", style="success")],
        [btn("🔑 API Keys", "a:api", style="primary")],
        [btn("📝 Edit Content & Links", "a:content", style="success")],
        [btn("❌ Close Admin", "a:close", style="danger")],
    ])
    return text, markup


def admin_products_screen():
    cur.execute("SELECT id, name, reseller_pid, reset_provider_id, active FROM products ORDER BY id DESC")
    rows = cur.fetchall()
    text = "📦 <b>PRODUCT MANAGEMENT</b>\n─────────────────────\n"
    for pid, pname, rpid, rpr, act in rows[:25]:
        rpid_txt = f" | PID: <code>{esc(rpid)}</code>" if rpid else ""
        rpr_txt = f" | ResetProv: <code>{esc(rpr)}</code>" if rpr else ""
        text += f"• <code>{pid}</code> {esc(pname)}{rpid_txt}{rpr_txt} {'✅' if act else '❌'}\n"
    if not rows:
        text += "Abhi koi product nahi hai. ➕ Add Product dabao."
    markup = kb([
        [btn("➕ Add Product", "a:prod_add", style="success"), btn("🗑 Remove Product", "a:prod_del_menu", style="danger")],
        [btn("🔧 Set API PID", "a:prod_set_pid_menu", style="primary"), btn("🔁 Set Reset Provider", "a:prod_set_rpid_menu", style="primary")],
        [btn("📝 Edit Features / Status", "a:prod_edit_menu", style="primary"), btn("🎬 Set Demo Video", "a:prod_video_menu", style="danger")],
        [btn("📋 View Providers", "a:view_providers", style="success")],
        [btn("🔙 Admin Home", "a:main", style="primary")],
    ])
    return text, markup


def admin_plans_screen():
    cur.execute(
        "SELECT pl.id, p.name, pl.plan_name, pl.duration_value, pl.duration_unit, pl.price, pl.active "
        "FROM plans pl JOIN products p ON pl.product_id=p.id ORDER BY pl.id DESC"
    )
    rows = cur.fetchall()
    text = "📋 <b>PLAN MANAGEMENT (Hours / Days)</b>\n─────────────────────\n"
    for plid, pname, plname, dval, dunit, price, act in rows[:25]:
        text += (
            f"• <code>{plid}</code> [{esc(pname)}] {esc(plname)} — "
            f"{format_duration(dval, dunit)} — ₹{int(price)} | API: <code>{api_duration(dval, dunit)}</code> {'✅' if act else '❌'}\n"
        )
    if not rows:
        text += "Koi plan nahi hai."
    markup = kb([
        [btn("➕ Add Plan", "a:plan_add_menu", style="success"), btn("🗑 Remove Plan", "a:plan_del_menu", style="danger")],
        [btn("🔙 Admin Home", "a:main", style="primary")],
    ])
    return text, markup


def admin_keys_screen():
    cur.execute(
        "SELECT pl.id, p.name, pl.plan_name, pl.duration_value, pl.duration_unit, p.reseller_pid "
        "FROM plans pl JOIN products p ON pl.product_id=p.id WHERE pl.active=1 AND p.active=1 ORDER BY pl.id DESC"
    )
    plans = cur.fetchall()
    text = "🔑 <b>KEY INVENTORY CONTROL</b>\n─────────────────────\n"
    if not plans:
        text += "Pehle Product aur Plan add karo."
    markup = InlineKeyboardMarkup()
    for plid, pname, plname, dval, dunit, rpid in plans[:20]:
        dur = format_duration(dval, dunit)
        if (rpid or "").strip():
            markup.add(btn(f"🔌 API Product | {pname} | {plname} ({dur})", f"a:key_api_info:{plid}", style="primary"))
        else:
            cur.execute("SELECT COUNT(*) FROM keys WHERE plan_id=? AND is_sold=0", (plid,))
            avail = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM keys WHERE plan_id=?", (plid,))
            total = cur.fetchone()[0]
            markup.add(btn(f"➕ {pname} | {plname} ({dur}) [{avail}/{total}]", f"a:key_add_pick:{plid}", style="success"))
            if total > 0:
                markup.add(btn(f"🗑 Remove/View: {plname} ({dur})", f"a:key_del_list:{plid}", style="danger"))
    markup.add(btn("🔙 Admin Home", "a:main", style="primary"))
    return text, markup


def admin_users_screen():
    cur.execute("SELECT COUNT(*) FROM users")
    total = cur.fetchone()[0]
    cur.execute("SELECT user_id, name, balance, is_vip, is_banned FROM users ORDER BY spent DESC, user_id DESC LIMIT 15")
    rows = cur.fetchall()
    lines = [f"👥 <b>TOTAL USERS: {total}</b>", "─────────────────────"]
    for uid_, uname, bal, vip, ban in rows:
        lines.append(f"• <code>{uid_}</code> | {esc(uname)} | ₹{int(bal)} | {'💎VIP' if vip else 'USER'}{' 🚫BAN' if ban else ''}")
    if not rows:
        lines.append("Abhi koi user nahi hai.")
    markup = kb([
        [btn("💰 Add/Deduct Balance", "a:user_bal_prompt", style="success")],
        [btn("🚫 Ban/Unban User", "a:user_ban_prompt", style="danger"), btn("💎 Toggle VIP", "a:user_vip_prompt", style="primary")],
        [btn("🔙 Admin Home", "a:main", style="primary")],
    ])
    return "\n".join(lines), markup


def admin_settings_screen():
    text = (
        "⚙️ <b>BOT SETTINGS & CONTROL</b>\n─────────────────────\n"
        f"🏪 Bot Name: <b>{esc(get_setting('bot_name'))}</b>\n"
        f"💬 Support ID: <b>{esc(get_setting('support_username'))}</b>\n"
        f"💳 UPI ID: <code>{esc(get_setting('upi_id'))}</code>\n"
        f"📈 Proof URL: {esc(get_setting('proof_url'))}\n"
        f"📺 Tutorial URL: {esc(get_setting('tutorial_url'))}\n"
        f"📢 Proof Channel ID: <code>{esc(get_setting('proof_channel_id'))}</code>\n"
        f"🔗 Buy Now URL: {esc(get_setting('proof_buy_url'))}\n"
        f"🌐 Default API Name: <b>{esc(get_setting('api_provider_name'))}</b>\n"
        f"🎁 Referral Bonus: ₹{esc(get_setting('referral_bonus'))}\n"
        f"🎰 Cash Spin: {'Enabled' if get_setting('spin_enabled') == '1' else 'Disabled'}\n"
        "─────────────────────"
    )
    markup = kb([
        [btn("✏️ Change Bot Name", "a:set_name", style="success"), btn("💬 Change Support ID", "a:set_sup", style="primary")],
        [btn("💳 Change UPI ID", "a:set_upi", style="primary"), btn("🎁 Referral Bonus", "a:set_ref", style="primary")],
        [btn("📈 Change Proof URL", "a:set_proof", style="primary"), btn("📺 Change Tutorial URL", "a:set_tut", style="primary")],
        [btn("📢 Set Proof Channel ID", "a:set_pchan", style="primary"), btn("🖼 Set Channel Logo", "a:set_pimg", style="primary")],
        [btn("🔗 Set Buy Now URL", "a:set_purl", style="primary"), btn("🌐 Set API Name", "a:set_apiname", style="primary")],
        [btn("🎰 Toggle Cash Spin", "a:set_spin", style="danger")],
        [btn("🔙 Admin Home", "a:main", style="primary")],
    ])
    return text, markup


CONTENT_FIELDS = {
    "howto_text": "📺 How To Use Text",
    "tutorial_url": "🎬 Tutorial Video Link",
    "support_username": "👤 Support Username",
    "support_text": "💬 Support Message",
    "proof_url": "📈 Selling Proof Link",
    "updates_url": "📝 Updates Link",
}


def admin_content_screen():
    rows = [[btn(f"✏️ {label}", f"a:ed:{key}", style="primary")] for key, label in CONTENT_FIELDS.items()]
    rows.append([btn("♻️ Reset How To Use", "a:rs:howto_text", style="danger"), btn("♻️ Reset Support Msg", "a:rs:support_text", style="danger")])
    rows.append([btn("🔙 Admin Home", "a:main", style="primary")])
    text = (
        "📝 <b>EDIT BOT CONTENT</b>\n─────────────────────\n"
        f"👤 Support: {esc(get_setting('support_username'))}\n"
        f"🎬 Tutorial: {esc(get_setting('tutorial_url'))}\n"
        f"📈 Proof: {esc(get_setting('proof_url'))}\n"
        f"📝 Updates: {esc(get_setting('updates_url'))}\n\n"
        "Jo badalna hai uska button dabao 👇"
    )
    return text, kb(rows)


# ==================================================
# ADMIN TEXT/VIDEO INPUT HANDLER
# ==================================================
def handle_admin_input(message):
    uid = message.from_user.id
    state = admin_state.get(uid)
    if not state:
        return False
    action = state.get("action")
    data = state.get("data", {})
    txt = (message.text or "").strip()

    if txt == "/cancel":
        admin_state.pop(uid, None)
        text, markup = admin_main_screen()
        bot.send_message(message.chat.id, "❌ Cancelled.\n\n" + text, reply_markup=markup)
        return True

    if action == "a_reseller_discount":
        try:
            disc = float(txt)
            if disc < 0 or disc > 90:
                raise ValueError
        except ValueError:
            bot.send_message(message.chat.id, "❌ 0-90 ke beech discount bhejo:")
            return True
        target = data["target"]
        cur.execute("UPDATE reseller_accounts SET discount_percent=? WHERE user_id=?", (disc, target))
        conn.commit()
        admin_state.pop(uid, None)
        text, markup = admin_reseller_view_enhanced(target)
        bot.send_message(message.chat.id, f"✅ Discount set: <b>{int(disc)}%</b>\n\n" + text, reply_markup=markup)
        return True

    if action == "add_product":
        if not txt:
            bot.send_message(message.chat.id, "❌ Product ka naam text me bhejo:")
            return True
        data["name"] = txt
        state["data"] = data
        state["action"] = "add_product_pid"
        admin_state[uid] = state
        bot.send_message(
            message.chat.id,
            f"✅ Naam: <b>{esc(txt)}</b>\n\nAb is product ka <b>Reseller API Product PID</b> bhejo:\n"
            "(Local keys use karna ho to <code>-</code> bhejo)",
            reply_markup=kb([[btn("⏭ Skip PID (Local Keys)", "a:prod_pid_skip", style="primary")], [btn("❌ Cancel", "a:cancel", style="danger")]]),
        )
        return True

    if action == "add_product_pid":
        rpid = "" if txt == "-" else txt
        name = data.get("name", "")
        cur.execute(
            "INSERT INTO products (name, price, in_stock, active, reseller_pid) VALUES (?, 50, 1, 1, ?) "
            "ON CONFLICT(name) DO UPDATE SET active=1, reseller_pid=excluded.reseller_pid",
            (name, rpid),
        )
        conn.commit()
        cur.execute("SELECT id FROM products WHERE name=?", (name,))
        pid = cur.fetchone()[0]
        admin_state.pop(uid, None)
        bot.send_message(
            message.chat.id,
            f"✅ Product added: <b>{esc(name)}</b> (ID: <code>{pid}</code>)\n"
            f"🔌 API PID: <code>{esc(rpid or '-')}</code>\n\n"
            "Ab iske liye Plan (Hours/Days) add karo:",
            reply_markup=kb([
                [btn("📋 Add Plan Now", "a:plan_add_menu", style="success")],
                [btn("📝 Edit Features/Status", f"a:prod_edit:{pid}", style="primary")],
                [btn("🔙 Admin Home", "a:main", style="primary")],
            ]),
        )
        return True

    if action == "set_product_pid":
        pid = data["product_id"]
        rpid = "" if txt == "-" else txt
        cur.execute("UPDATE products SET reseller_pid=? WHERE id=?", (rpid, pid))
        conn.commit()
        admin_state.pop(uid, None)
        bot.send_message(message.chat.id, f"✅ Product <code>{pid}</code> ka API PID set: <code>{esc(rpid or '-')}</code>", reply_markup=kb([[btn("🔙 Admin Home", "a:main", style="primary")]]))
        return True

    if action == "set_reset_provider":
        pid = data["product_id"]
        prov = "" if txt == "-" else txt
        cur.execute("UPDATE products SET reset_provider_id=? WHERE id=?", (prov, pid))
        conn.commit()
        admin_state.pop(uid, None)
        bot.send_message(message.chat.id, f"✅ Product <code>{pid}</code> ka Reset Provider set: <code>{esc(prov or '-')}</code>", reply_markup=kb([[btn("🔙 Admin Home", "a:main", style="primary")]]))
        return True

    if action == "set_product_features":
        pid = data["product_id"]
        cur.execute("UPDATE products SET features=? WHERE id=?", (txt, pid))
        conn.commit()
        admin_state.pop(uid, None)
        bot.send_message(message.chat.id, f"✅ Product <code>{pid}</code> ki Features update ho gayi.", reply_markup=kb([[btn("🔙 Admin Home", "a:main", style="primary")]]))
        return True

    if action == "set_product_status":
        pid = data["product_id"]
        cur.execute("UPDATE products SET status_line=? WHERE id=?", (txt, pid))
        conn.commit()
        admin_state.pop(uid, None)
        bot.send_message(message.chat.id, f"✅ Product <code>{pid}</code> ka Status set: <code>{esc(txt)}</code>", reply_markup=kb([[btn("🔙 Admin Home", "a:main", style="primary")]]))
        return True

    if action == "set_product_video":
        pid = data["product_id"]
        video_val = ""
        if message.video:
            video_val = message.video.file_id
        elif txt and not txt.startswith("/"):
            video_val = txt
        else:
            bot.send_message(message.chat.id, "❌ Video forward/send karo ya MP4 URL/file_id text me bhejo:")
            return True
        cur.execute("UPDATE products SET demo_video=? WHERE id=?", (video_val, pid))
        conn.commit()
        admin_state.pop(uid, None)
        bot.send_message(message.chat.id, f"✅ Product <code>{pid}</code> ka Demo Video set ho gaya.", reply_markup=kb([[btn("🔙 Admin Home", "a:main", style="primary")]]))
        return True

    if action == "add_plan_name":
        data["plan_name"] = txt
        state["action"] = "add_plan_val"
        admin_state[uid] = state
        bot.send_message(message.chat.id, "⏳ Duration value bhejo (number only, e.g. <code>12</code> ya <code>7</code>):", reply_markup=kb([[btn("❌ Cancel", "a:cancel", style="danger")]]))
        return True

    if action == "add_plan_val":
        if not txt.isdigit() or int(txt) <= 0:
            bot.send_message(message.chat.id, "❌ Sirf positive number bhejo:")
            return True
        data["duration_value"] = int(txt)
        state["action"] = "add_plan_unit"
        admin_state[uid] = state
        bot.send_message(
            message.chat.id,
            "⏱ Unit select karo — <b>Hours</b> ya <b>Days</b>:",
            reply_markup=kb([[btn("🕒 Hours", "a:unit:hours", style="primary"), btn("📅 Days", "a:unit:days", style="primary")], [btn("❌ Cancel", "a:cancel", style="danger")]]),
        )
        return True

    if action == "add_plan_price":
        try:
            price = float(txt)
        except ValueError:
            bot.send_message(message.chat.id, "❌ Valid price bhejo (e.g. 50):")
            return True
        cur.execute(
            "INSERT INTO plans (product_id, plan_name, duration_value, duration_unit, price) VALUES (?, ?, ?, ?, ?)",
            (data["product_id"], data["plan_name"], data["duration_value"], data["duration_unit"], price),
        )
        conn.commit()
        notify_waiting_users(data["product_id"])
        admin_state.pop(uid, None)
        bot.send_message(
            message.chat.id,
            f"✅ Plan added: <b>{esc(data['plan_name'])}</b>\n⏳ Local: {format_duration(data['duration_value'], data['duration_unit'])}\n"
            f"🔌 API: <code>{api_duration(data['duration_value'], data['duration_unit'])}</code> — ₹{int(price)}",
            reply_markup=kb([[btn("➕ Add Another Plan", "a:plan_add_menu", style="success")], [btn("🔑 Add Local Keys", "a:key", style="success")], [btn("🔙 Admin Home", "a:main", style="primary")]]),
        )
        return True

    if action == "add_keys":
        plan_id = data["plan_id"]
        keys = [k.strip() for k in txt.replace(",", "\n").splitlines() if k.strip()]
        added = 0
        for k in keys:
            try:
                cur.execute("INSERT INTO keys (plan_id, key_value) VALUES (?, ?)", (plan_id, k))
                added += 1
            except sqlite3.IntegrityError:
                pass
        conn.commit()
        admin_state.pop(uid, None)
        bot.send_message(message.chat.id, f"✅ <b>{added}</b> keys added to Plan ID <code>{plan_id}</code>.", reply_markup=kb([[btn("🔑 Key Inventory", "a:key", style="success")], [btn("🔙 Admin Home", "a:main", style="primary")]]))
        return True

    if action == "user_balance":
        parts = txt.split()
        if len(parts) != 2 or not parts[0].isdigit():
            bot.send_message(message.chat.id, "❌ Format: <code>USER_ID AMOUNT</code>")
            return True
        try:
            amount = float(parts[1])
        except ValueError:
            bot.send_message(message.chat.id, "❌ Valid amount bhejo.")
            return True
        target_id = int(parts[0])
        get_user(target_id, "User")
        cur.execute("UPDATE users SET balance = MAX(0, balance + ?) WHERE user_id=?", (amount, target_id))
        conn.commit()
        cur.execute("SELECT balance FROM users WHERE user_id=?", (target_id,))
        new_bal = int(cur.fetchone()[0])
        admin_state.pop(uid, None)
        bot.send_message(message.chat.id, f"✅ User <code>{target_id}</code> balance updated.\nNew Balance: ₹{new_bal}", reply_markup=kb([[btn("🔙 Admin Home", "a:main", style="primary")]]))
        return True

    if action == "user_ban":
        if not txt.isdigit():
            bot.send_message(message.chat.id, "❌ Valid User ID bhejo:")
            return True
        target_id = int(txt)
        u = get_user(target_id, "User")
        new_val = 0 if u[14] == 1 else 1
        cur.execute("UPDATE users SET is_banned=? WHERE user_id=?", (new_val, target_id))
        conn.commit()
        admin_state.pop(uid, None)
        bot.send_message(message.chat.id, f"✅ User <code>{target_id}</code> ab {'BANNED 🚫' if new_val else 'UNBANNED ✅'} hai.", reply_markup=kb([[btn("🔙 Admin Home", "a:main", style="primary")]]))
        return True

    if action == "user_vip":
        if not txt.isdigit():
            bot.send_message(message.chat.id, "❌ Valid User ID bhejo:")
            return True
        target_id = int(txt)
        u = get_user(target_id, "User")
        new_val = 0 if u[4] == 1 else 1
        cur.execute("UPDATE users SET is_vip=? WHERE user_id=?", (new_val, target_id))
        conn.commit()
        admin_state.pop(uid, None)
        bot.send_message(message.chat.id, f"✅ User <code>{target_id}</code> ab {'VIP Reseller 💎' if new_val else 'Regular 👤'} hai.", reply_markup=kb([[btn("🔙 Admin Home", "a:main", style="primary")]]))
        return True

    if action == "broadcast":
        admin_state.pop(uid, None)
        cur.execute("SELECT user_id FROM users")
        all_users = [r[0] for r in cur.fetchall()]
        total = len(all_users)
        sent = 0
        failed = 0
        status_msg = bot.send_message(message.chat.id, f"📢 <b>Broadcast Started...</b>\nTotal Users: <b>{total}</b>")
        for idx, target in enumerate(all_users, 1):
            try:
                bot.copy_message(chat_id=target, from_chat_id=message.chat.id, message_id=message.message_id)
                sent += 1
            except Exception:
                failed += 1
            time.sleep(0.05)
            if idx % 25 == 0:
                try:
                    bot.edit_message_text(f"📢 Broadcasting...\n✅ Sent: {sent} | ❌ Failed: {failed}\n📊 {idx}/{total}", chat_id=message.chat.id, message_id=status_msg.message_id)
                except Exception:
                    pass
        try:
            bot.edit_message_text(
                f"✅ <b>Broadcast Complete!</b>\n\nTotal: {total}\n✅ Sent: {sent}\n❌ Failed: {failed}",
                chat_id=message.chat.id,
                message_id=status_msg.message_id,
                reply_markup=kb([[btn("🔙 Admin Home", "a:main", style="primary")]]),
            )
        except Exception:
            pass
        return True

    if action in ("key_fam", "key_panel"):
        if not txt or " " in txt or (action == "key_fam" and not txt.startswith("fam_")):
            bot.send_message(message.chat.id, "❌ Invalid key. FamGateway key <code>fam_</code> se start hoti hai.")
            return True
        set_setting("famgateway_api_key" if action == "key_fam" else "reseller_panel_api_key", txt)
        admin_state.pop(uid, None)
        try:
            bot.delete_message(message.chat.id, message.message_id)  # key chat me na rahe
        except Exception:
            pass
        text, markup = admin_api_screen()
        bot.send_message(message.chat.id, "✅ API key save ho gayi.\n\n" + text, reply_markup=markup)
        return True

    if action.startswith("edit:"):
        key = action[5:]
        value = txt
        if not value:
            bot.send_message(message.chat.id, "❌ Sirf text message bhejo.")
            return True
        if key.endswith("_url") and (not value.startswith(("https://", "http://")) or " " in value):
            bot.send_message(message.chat.id, "❌ Poora link bhejo, jaise https://t.me/yourchannel")
            return True
        if key == "support_username":
            value = "@" + value.replace("https://t.me/", "").lstrip("@")
        if key.endswith("_text"):
            value = message.html_text  # bold/italic/link formatting safe rahe
        set_setting(key, value)
        admin_state.pop(uid, None)
        text, markup = admin_content_screen()
        bot.send_message(message.chat.id, "✅ Update ho gaya.\n\n" + text, reply_markup=markup)
        return True

    setting_map = {
        "set_name": "bot_name",
        "set_sup": "support_username",
        "set_upi": "upi_id",
        "set_ref": "referral_bonus",
        "set_proof": "proof_url",
        "set_tut": "tutorial_url",
        "set_proof_channel_id": "proof_channel_id",
        "set_proof_channel_image": "proof_channel_image",
        "set_proof_buy_url": "proof_buy_url",
        "set_api_provider_name": "api_provider_name",
    }
    if action in setting_map:
        key = setting_map[action]
        set_setting(key, txt)
        admin_state.pop(uid, None)
        text, markup = admin_settings_screen()
        bot.send_message(message.chat.id, f"✅ <b>{key}</b> updated to <code>{esc(txt)}</code>\n\n" + text, reply_markup=markup)
        return True

    return False


# ==================================================
# DISPATCHERS
# ==================================================
def dispatch_start(user_id: int, name: str, payload=None):
    user = get_user(user_id, name)
    if payload and str(payload).isdigit():
        ref_id = int(payload)
        if ref_id != user_id and user[13] is None:
            get_user(ref_id, "Referrer")
            bonus = int(float(get_setting("referral_bonus") or 10))
            cur.execute(
                "UPDATE users SET referrals=referrals+1, ref_earnings=ref_earnings+?, balance=balance+? WHERE user_id=?",
                (bonus, bonus, ref_id),
            )
            cur.execute("UPDATE users SET referred_by=? WHERE user_id=?", (ref_id, user_id))
            conn.commit()
    return screen_main(user_id, name)


def dispatch_admin(user_id: int):
    if not is_admin(user_id):
        return "🚫 Aap admin nahi ho.", kb()
    admin_state.pop(user_id, None)
    return admin_main_screen()


def dispatch_callback(user_id: int, name: str, data: str):
    global reset_providers_cache

    if data == "reset_key":
        reset_wait_key.discard(user_id)
        return screen_reset_key(user_id, name)
    if data == "rk_manual":
        reset_wait_key.add(user_id)
        pending_reset.pop(user_id, None)
        return "⌨️ <b>Enter Key Manually</b>\n─────────────────────\nApni key paste karke bhejo:", kb([[btn("❌ Cancel", "rk_cancel", style="danger")]])
    if data == "rk_cancel":
        reset_wait_key.discard(user_id)
        pending_reset.pop(user_id, None)
        return screen_reset_key(user_id, name)
    if data.startswith("rko:"):
        oid = int(data.split(":")[1])
        cur.execute("SELECT product_name, key_code FROM orders WHERE id=? AND user_id=?", (oid, user_id))
        row = cur.fetchone()
        if not row:
            return "❌ Order nahi mila.", kb([back_row("reset_key")])
        pname, key = row
        cur.execute("SELECT id FROM products WHERE name=?", (pname,))
        prow = cur.fetchone()
        if prow:
            cur.execute("SELECT reset_provider_id FROM products WHERE id=?", (prow[0],))
            rpr = cur.fetchone()
            if rpr and (rpr[0] or "").strip():
                return do_reset_key(user_id, rpr[0], key)
        return screen_reset_pick_provider(user_id, key)
    if data.startswith("rkp:"):
        provider_id = data.split(":", 1)[1]
        st = pending_reset.get(user_id)
        if not st or not st.get("key"):
            return "❌ Pehle key select karo.", kb([back_row("reset_key")])
        return do_reset_key(user_id, provider_id, st["key"])
    if data == "rk_refresh":
        reset_providers_cache = None
        st = pending_reset.get(user_id)
        if st and st.get("key"):
            return screen_reset_pick_provider(user_id, st["key"])
        return screen_reset_key(user_id, name)
    if data == "rk_check":
        return do_check_key(user_id)
    if data == "rk_status":
        return do_reset_status()

    if data.startswith("a:"):
        if not is_admin(user_id):
            return "🚫 Access Denied!", kb()
        if data.startswith("a:reseller"):
            return handle_admin_reseller_callback(user_id, data)
        if not data.startswith("a:unit:") and data not in ("a:cancel", "a:prod_pid_skip"):
            admin_state.pop(user_id, None)
        if data == "a:main":
            return admin_main_screen()
        if data == "a:close":
            return "🛡️ Admin panel closed.", kb([[btn("🛒 Open Store", "back_main", style="success")]])
        if data == "a:cancel":
            admin_state.pop(user_id, None)
            return admin_main_screen()
        if data == "a:reset_status":
            return do_reset_status()
        if data == "a:view_providers":
            providers = fetch_reset_providers(force=True)
            lines = ["📋 <b>RESET PROVIDERS</b>", "─────────────────────"]
            if not providers:
                lines.append("⚠️ API se providers nahi mile.")
            for p in providers[:40]:
                lines.append(f"• ID <code>{p['id']}</code> — {esc(p['name'])}")
            return "\n".join(lines), kb([btn("🔙 Back", "a:prod", style="primary")])

        if data == "a:prize_menu":
            last_m = get_last_month_key()
            curr_m = get_current_month_key()
            cur.execute("SELECT COUNT(*), COALESCE(SUM(prize),0) FROM monthly_payouts WHERE month_key=?", (last_m,))
            paid_cnt, paid_amt = cur.fetchone()
            cur.execute("SELECT COUNT(*), COALESCE(SUM(prize),0) FROM monthly_payouts WHERE month_key=?", (curr_m,))
            c_paid_cnt, c_paid_amt = cur.fetchone()
            w_last = calculate_monthly_winners(last_m)
            w_curr = calculate_monthly_winners(curr_m)
            last_total = sum(x["prize"] for x in w_last)
            curr_total = sum(x["prize"] for x in w_curr)
            text = (
                "🏆 <b>MONTHLY PRIZE PAYOUT</b>\n─────────────────────\n"
                f"📅 <b>Last Month ({last_m})</b>\n"
                f"• Pending Winners: <b>{len(w_last)}</b>\n• Pending Prize: <b>₹{last_total}</b>\n"
                f"• Already Paid: <b>{paid_cnt} users (₹{int(paid_amt)})</b>\n\n"
                f"📅 <b>Current Month ({curr_m})</b>\n"
                f"• Pending Winners: <b>{len(w_curr)}</b>\n• Pending Prize: <b>₹{curr_total}</b>\n"
                f"• Already Paid: <b>{c_paid_cnt} users (₹{int(c_paid_amt)})</b>\n─────────────────────"
            )
            markup = kb([
                [btn(f"✅ Pay Last Month ({last_m}) — ₹{last_total}", f"a:prize_preview:{last_m}", style="success")],
                [btn(f"⚡ Force Pay Current ({curr_m}) — ₹{curr_total}", f"a:prize_preview:{curr_m}", style="danger")],
                [btn("📜 Payout History", "a:prize_history", style="primary")],
                [btn("🔙 Admin Home", "a:main", style="primary")],
            ])
            return text, markup
        if data == "a:prize_history":
            cur.execute("SELECT month_key, user_id, rank, prize, paid_at FROM monthly_payouts ORDER BY id DESC LIMIT 20")
            rows = cur.fetchall()
            lines = ["📜 <b>PAYOUT HISTORY</b>", "─────────────────────"]
            if not rows:
                lines.append("Abhi tak koi payout nahi hua.")
            for mkey, uid_, rnk, prz, dt in rows:
                lines.append(f"📅 {mkey} | <code>{uid_}</code> | Rank #{rnk} | ₹{int(prz)} | {dt}")
            return "\n".join(lines), kb([btn("🔙 Back", "a:prize_menu", style="primary")])
        if data.startswith("a:prize_preview:"):
            month_key = data.split(":", 2)[2]
            winners = calculate_monthly_winners(month_key)
            if not winners:
                return f"ℹ️ <b>{month_key}</b> ke liye koi pending eligible winner nahi hai.", kb([btn("🔙 Back", "a:prize_menu", style="primary")])
            lines = [f"🏆 <b>PAYOUT PREVIEW — {month_key}</b>", "─────────────────────"]
            total = 0
            for w in winners:
                total += w["prize"]
                lines.append(f"#{w['rank']} <code>{w['user_id']}</code> {esc(w['name'])}\n   Spent: ₹{w['spent']:,} | Prize: <b>₹{w['prize']}</b>")
            lines.append("─────────────────────")
            lines.append(f"💰 <b>Total Credit: ₹{total}</b>\n⚠️ Confirm karne par sabke wallet me balance add ho jayega!")
            return "\n".join(lines), kb([
                [btn(f"✅ APPROVE & CREDIT ₹{total}", f"a:prize_confirm:{month_key}", style="success")],
                [btn("❌ Cancel", "a:prize_menu", style="danger")],
            ])
        if data.startswith("a:prize_confirm:"):
            month_key = data.split(":", 2)[2]
            count, total, paid_list = process_monthly_payout(month_key)
            if count == 0:
                return f"ℹ️ <b>{month_key}</b> ke liye koi pending winner nahi mila.", kb([btn("🔙 Back", "a:prize_menu", style="primary")])
            lines = [
                f"✅ <b>PAYOUT COMPLETED — {month_key}</b>",
                "─────────────────────",
                f"👥 Winners Paid: <b>{count}</b>",
                f"💰 Total Credited: <b>₹{total}</b>",
                "─────────────────────",
            ]
            for w in paid_list:
                lines.append(f"#{w['rank']} {esc(w['name'])} (<code>{w['user_id']}</code>) → +₹{w['prize']}")
            lines.append("\n📢 Sabhi winners ko notification bhej diya gaya hai.")
            return "\n".join(lines), kb([btn("🔙 Admin Home", "a:main", style="primary")])

        if data == "a:prod":
            return admin_products_screen()
        if data == "a:prod_add":
            admin_state[user_id] = {"action": "add_product"}
            return "➕ <b>Add Product</b>\n\nProduct ka naam bhejo:", kb([[btn("❌ Cancel", "a:cancel", style="danger")]])
        if data == "a:prod_pid_skip":
            state = admin_state.get(user_id)
            if not state or state.get("action") != "add_product_pid":
                return admin_products_screen()
            name_ = state.get("data", {}).get("name", "")
            cur.execute("INSERT INTO products (name, price, in_stock, active, reseller_pid) VALUES (?, 50, 1, 1, '') ON CONFLICT(name) DO UPDATE SET active=1", (name_,))
            conn.commit()
            cur.execute("SELECT id FROM products WHERE name=?", (name_,))
            pid = cur.fetchone()[0]
            admin_state.pop(user_id, None)
            return f"✅ Product added (local keys): <b>{esc(name_)}</b> (ID: <code>{pid}</code>)", kb([[btn("📋 Add Plan Now", "a:plan_add_menu", style="success")], [btn("🔙 Admin Home", "a:main", style="primary")]])
        if data == "a:prod_del_menu":
            cur.execute("SELECT id, name, active FROM products ORDER BY id DESC")
            rows = cur.fetchall()
            markup = InlineKeyboardMarkup()
            for pid, pname, act in rows[:25]:
                if act:
                    markup.add(btn(f"🗑 {pname}", f"a:prod_del:{pid}", style="danger"))
            markup.add(btn("🔙 Back", "a:prod", style="primary"))
            return "🗑 <b>Select Product to Remove:</b>", markup
        if data.startswith("a:prod_del:"):
            pid = int(data.split(":")[2])
            cur.execute("UPDATE products SET active=0 WHERE id=?", (pid,))
            cur.execute("UPDATE plans SET active=0 WHERE product_id=?", (pid,))
            conn.commit()
            return "✅ Product removed.", admin_products_screen()
        if data == "a:prod_set_pid_menu":
            cur.execute("SELECT id, name, reseller_pid FROM products WHERE active=1 ORDER BY id DESC")
            rows = cur.fetchall()
            markup = InlineKeyboardMarkup()
            for pid, pname, rpid in rows[:25]:
                markup.add(btn(f"🔧 {pname} | PID: {rpid or '-'}", f"a:prod_set_pid:{pid}", style="primary"))
            markup.add(btn("🔙 Back", "a:prod", style="primary"))
            return "🔧 <b>Select Product to Set API PID:</b>", markup
        if data.startswith("a:prod_set_pid:"):
            pid = int(data.split(":")[2])
            admin_state[user_id] = {"action": "set_product_pid", "data": {"product_id": pid}}
            return f"🔧 Product <code>{pid}</code> ka naya <b>Reseller API PID</b> bhejo:\n(Remove ke liye <code>-</code>)", kb([[btn("❌ Cancel", "a:cancel", style="danger")]])
        if data == "a:prod_set_rpid_menu":
            cur.execute("SELECT id, name, reset_provider_id FROM products WHERE active=1 ORDER BY id DESC")
            rows = cur.fetchall()
            markup = InlineKeyboardMarkup()
            for pid, pname, rpr in rows[:25]:
                markup.add(btn(f"🔁 {pname} | Prov: {rpr or '-'}", f"a:prod_set_rpid:{pid}", style="primary"))
            markup.add(btn("🔙 Back", "a:prod", style="primary"))
            return "🔁 <b>Select Product to Set Reset Provider ID:</b>", markup
        if data.startswith("a:prod_set_rpid:"):
            pid = int(data.split(":")[2])
            admin_state[user_id] = {"action": "set_reset_provider", "data": {"product_id": pid}}
            return f"🔁 Product <code>{pid}</code> ka <b>Reset Provider ID</b> bhejo:\n(Remove ke liye <code>-</code>)", kb([[btn("❌ Cancel", "a:cancel", style="danger")]])
        if data == "a:prod_edit_menu":
            cur.execute("SELECT id, name FROM products WHERE active=1 ORDER BY id DESC")
            rows = cur.fetchall()
            markup = InlineKeyboardMarkup()
            for pid, pname in rows[:25]:
                markup.add(btn(f"📝 {pname}", f"a:prod_edit:{pid}", style="primary"))
            markup.add(btn("🔙 Back", "a:prod", style="primary"))
            return "📝 <b>Select Product to Edit Features / Status:</b>", markup
        if data.startswith("a:prod_edit:"):
            pid = int(data.split(":")[2])
            markup = kb([
                [btn("📝 Edit Features List", f"a:prod_feat:{pid}", style="success")],
                [btn("🏷 Edit Status Line", f"a:prod_stat:{pid}", style="primary")],
                [btn("🔙 Back", "a:prod_edit_menu", style="primary")],
            ])
            return f"⚙️ Product <code>{pid}</code> edit karo:", markup
        if data.startswith("a:prod_feat:"):
            pid = int(data.split(":")[2])
            admin_state[user_id] = {"action": "set_product_features", "data": {"product_id": pid}}
            return "📝 Nayi <b>Features list</b> bhejo (multiline, jaise ⬇️ Aimbot ...):", kb([[btn("❌ Cancel", "a:cancel", style="danger")]])
        if data.startswith("a:prod_stat:"):
            pid = int(data.split(":")[2])
            admin_state[user_id] = {"action": "set_product_status", "data": {"product_id": pid}}
            return "🏷 Nayi <b>Status line</b> bhejo (e.g. `Available | 🟢 Root Only`):", kb([[btn("❌ Cancel", "a:cancel", style="danger")]])
        if data == "a:prod_video_menu":
            cur.execute("SELECT id, name, demo_video FROM products WHERE active=1 ORDER BY id DESC")
            rows = cur.fetchall()
            markup = InlineKeyboardMarkup()
            for pid, pname, dv in rows[:25]:
                tag = "✅" if dv else "❌"
                markup.add(btn(f"{tag} {pname}", f"a:prod_vid:{pid}", style="danger"))
            markup.add(btn("🔙 Back", "a:prod", style="primary"))
            return "🎬 <b>Select Product to Set Demo Video:</b>", markup
        if data.startswith("a:prod_vid:"):
            pid = int(data.split(":")[2])
            admin_state[user_id] = {"action": "set_product_video", "data": {"product_id": pid}}
            return "🎬 Is product ke liye <b>Video forward/send karo</b> (ya MP4 URL / file_id text me bhejo):", kb([[btn("❌ Cancel", "a:cancel", style="danger")]])

        if data == "a:plan":
            return admin_plans_screen()
        if data == "a:plan_add_menu":
            cur.execute("SELECT id, name FROM products WHERE active=1 ORDER BY id DESC")
            rows = cur.fetchall()
            if not rows:
                return "❌ Pehle koi Product add karo!", kb([[btn("➕ Add Product", "a:prod_add", style="success")], [btn("🔙 Admin Home", "a:main", style="primary")]])
            markup = InlineKeyboardMarkup()
            for pid, pname in rows[:25]:
                markup.add(btn(f"📦 {pname}", f"a:plan_pick:{pid}", style="primary"))
            markup.add(btn("🔙 Back", "a:plan", style="primary"))
            return "📋 <b>Select Product for New Plan:</b>", markup
        if data.startswith("a:plan_pick:"):
            pid = int(data.split(":")[2])
            admin_state[user_id] = {"action": "add_plan_name", "data": {"product_id": pid}}
            return "📝 <b>Plan ka naam bhejo</b> (e.g. <code>1 Day</code>, <code>7 Days</code>, <code>12 Hours</code>):", kb([[btn("❌ Cancel", "a:cancel", style="danger")]])
        if data.startswith("a:unit:"):
            unit = data.split(":")[2]
            state = admin_state.get(user_id)
            if not state or state.get("action") != "add_plan_unit":
                return admin_plans_screen()
            state["data"]["duration_unit"] = unit
            state["action"] = "add_plan_price"
            admin_state[user_id] = state
            return "💰 <b>Plan Price bhejo</b> (₹):", kb([[btn("❌ Cancel", "a:cancel", style="danger")]])
        if data == "a:plan_del_menu":
            cur.execute("SELECT pl.id, p.name, pl.plan_name, pl.duration_value, pl.duration_unit FROM plans pl JOIN products p ON pl.product_id=p.id WHERE pl.active=1 ORDER BY pl.id DESC")
            rows = cur.fetchall()
            markup = InlineKeyboardMarkup()
            for plid, pname, plname, dval, dunit in rows[:25]:
                markup.add(btn(f"🗑 {pname} | {plname} ({format_duration(dval, dunit)})", f"a:plan_del:{plid}", style="danger"))
            markup.add(btn("🔙 Back", "a:plan", style="primary"))
            return "🗑 <b>Select Plan to Remove:</b>", markup
        if data.startswith("a:plan_del:"):
            plid = int(data.split(":")[2])
            cur.execute("UPDATE plans SET active=0 WHERE id=?", (plid,))
            conn.commit()
            return "✅ Plan removed.", admin_plans_screen()

        if data == "a:key":
            return admin_keys_screen()
        if data.startswith("a:key_api_info:"):
            return "🔌 API-linked product hai. Stock API se aata hai.", kb([btn("🔙 Back", "a:key", style="primary")])
        if data.startswith("a:key_add_pick:"):
            plid = int(data.split(":")[2])
            admin_state[user_id] = {"action": "add_keys", "data": {"plan_id": plid}}
            return f"🔑 <b>Add Keys to Plan ID {plid}</b>\n\nKeys paste karo:", kb([[btn("❌ Cancel", "a:cancel", style="danger")]])
        if data.startswith("a:key_del_list:"):
            plid = int(data.split(":")[2])
            cur.execute("SELECT id, key_value FROM keys WHERE plan_id=? AND is_sold=0 ORDER BY id DESC LIMIT 25", (plid,))
            rows = cur.fetchall()
            markup = InlineKeyboardMarkup()
            for kid, kval in rows:
                markup.add(btn(f"🗑 {kval[:24]}", f"a:key_del:{kid}", style="danger"))
            if rows:
                markup.add(btn("🗑 Delete ALL Unsold", f"a:key_del_all:{plid}", style="danger"))
            markup.add(btn("🔙 Back", "a:key", style="primary"))
            return f"🔑 <b>Unsold Keys for Plan {plid}:</b>", markup
        if data.startswith("a:key_del:"):
            kid = int(data.split(":")[2])
            cur.execute("DELETE FROM keys WHERE id=? AND is_sold=0", (kid,))
            conn.commit()
            return "✅ Key deleted.", admin_keys_screen()
        if data.startswith("a:key_del_all:"):
            plid = int(data.split(":")[2])
            cur.execute("DELETE FROM keys WHERE plan_id=? AND is_sold=0", (plid,))
            conn.commit()
            return "✅ All unsold keys deleted.", admin_keys_screen()

        if data == "a:users":
            return admin_users_screen()
        if data == "a:user_bal_prompt":
            admin_state[user_id] = {"action": "user_balance"}
            return "💰 <b>Balance Update</b>\n\nFormat: <code>USER_ID AMOUNT</code>", kb([[btn("❌ Cancel", "a:cancel", style="danger")]])
        if data == "a:user_ban_prompt":
            admin_state[user_id] = {"action": "user_ban"}
            return "🚫 <b>Ban/Unban</b>\n\nUser ID bhejo:", kb([[btn("❌ Cancel", "a:cancel", style="danger")]])
        if data == "a:user_vip_prompt":
            admin_state[user_id] = {"action": "user_vip"}
            return "💎 <b>Toggle VIP</b>\n\nUser ID bhejo:", kb([[btn("❌ Cancel", "a:cancel", style="danger")]])

        if data == "a:bcast":
            admin_state[user_id] = {"action": "broadcast"}
            return "📢 <b>Broadcast</b>\n\nMessage / Photo / Video forward karo:", kb([[btn("❌ Cancel", "a:cancel", style="danger")]])

        if data == "a:orders":
            cur.execute("SELECT user_id, product_name, COALESCE(plan_name,''), COALESCE(duration_text,''), price, key_code, created_at FROM orders ORDER BY id DESC LIMIT 20")
            rows = cur.fetchall()
            lines = ["🧾 <b>RECENT ORDERS</b>", "─────────────────────"]
            for uid_, pname, plname, dur, price, key, dt in rows:
                extra = f" | {plname} | {dur}" if plname else ""
                lines.append(f"👤 <code>{uid_}</code> | {esc(pname)}{extra} | ₹{int(price)} | <code>{esc(key)}</code>")
            if not rows:
                lines.append("Koi order nahi hai.")
            return "\n".join(lines), kb([btn("🔙 Admin Home", "a:main", style="primary")])

        if data == "a:api":
            admin_state.pop(user_id, None)
            return admin_api_screen()
        if data in ("a:key_fam", "a:key_panel"):
            deposit_state.pop(user_id, None)
            admin_state[user_id] = {"action": "key_fam" if data == "a:key_fam" else "key_panel"}
            return "🔑 Nayi API key bhejo:", kb([[btn("❌ Cancel", "a:api", style="danger")]])
        if data == "a:key_famdel":
            set_setting("famgateway_api_key", "")
            return admin_api_screen()
        if data == "a:content":
            admin_state.pop(user_id, None)
            return admin_content_screen()
        if data.startswith("a:ed:") and data[5:] in CONTENT_FIELDS:
            deposit_state.pop(user_id, None)
            admin_state[user_id] = {"action": "edit:" + data[5:]}
            return f"✏️ <b>{CONTENT_FIELDS[data[5:]]}</b>\nNayi value bhejo:", kb([[btn("❌ Cancel", "a:content", style="danger")]])
        if data in ("a:rs:howto_text", "a:rs:support_text"):
            set_setting(data[5:], "")
            return admin_content_screen()
        if data == "a:set":
            return admin_settings_screen()
        if data in ("a:set_name", "a:set_sup", "a:set_upi", "a:set_ref", "a:set_proof", "a:set_tut"):
            admin_state[user_id] = {"action": data.split(":")[1]}
            return "✏️ Nayi value bhejo:", kb([[btn("❌ Cancel", "a:cancel", style="danger")]])
        if data in ("a:set_pchan", "a:set_pimg", "a:set_purl", "a:set_apiname"):
            map_act = {
                "a:set_pchan": "set_proof_channel_id",
                "a:set_pimg": "set_proof_channel_image",
                "a:set_purl": "set_proof_buy_url",
                "a:set_apiname": "set_api_provider_name",
            }
            admin_state[user_id] = {"action": map_act[data]}
            return "✏️ Nayi value bhejo:", kb([[btn("❌ Cancel", "a:cancel", style="danger")]])
        if data == "a:set_spin":
            cur_val = get_setting("spin_enabled")
            set_setting("spin_enabled", "0" if cur_val == "1" else "1")
            return admin_settings_screen()

    # ---- USER CALLBACKS ----
    if data == "back_main":
        return screen_main(user_id, name)
    if data == "shop":
        return screen_shop()
    if data.startswith("notify:"):
        cur.execute("INSERT OR IGNORE INTO product_notify (user_id, product_id) VALUES (?, ?)", (user_id, int(data.split(":")[1])))
        conn.commit()
        return "✅ Done! Product available hote hi aapko message aayega.", kb([[btn("🔙 Back to Shop", "shop", style="primary")]])
    if data.startswith("prod:"):
        return screen_product_plans(int(data.split(":")[1]))
    if data.startswith("plan:"):
        return screen_plan_detail(int(data.split(":")[1]), user_id, name)
    if data.startswith("buy:"):
        return process_buy(int(data.split(":")[1]), user_id, name)
    if data == "add_balance":
        deposit_state.pop(user_id, None)
        return screen_add_balance()
    if data == "pay_fampay":
        deposit_state[user_id] = {"step": "amount"}
        return screen_amount_prompt()
    if data.startswith("dqa:"):
        amt = data.split(":", 1)[1]
        deposit_state.pop(user_id, None)
        if not amt.isdigit() or not (MIN_DEPOSIT <= int(amt) <= MAX_DEPOSIT):
            return screen_add_balance()
        get_user(user_id, name)
        ok = send_payment_qr(user_id, name or "User", int(amt))
        return ("👇 QR neeche bheja gaya hai." if ok else "❌ QR nahi bana."), kb([back_row("add_balance")])
    if data == "profile":
        return screen_profile(user_id, name)
    if data == "history":
        return screen_orders(user_id)
    if data == "how_to_use":
        return screen_how_to_use()
    if data == "lucky_spin":
        return screen_cash_spin(user_id, name)
    if data == "do_spin":
        return spin_result(user_id, name)
    if data == "referral":
        return screen_referral(user_id, name)
    if data == "vip_reseller":
        return screen_vip(user_id, name)
    if data == "support":
        return screen_support()
    if data == "leaderboard":
        return screen_leaderboard(user_id, name)
    if data.startswith("nostock:"):
        return "🛠 <b>Out of Stock</b>", kb([back_row("shop")])

    # ---- RESELLER CALLBACKS ----
    if data == "reseller_buy":
        return process_reseller_purchase(user_id, name)
    if data == "reseller_dashboard":
        return screen_reseller_dashboard(user_id, name)
    if data == "reseller_docs":
        return screen_reseller_docs_telegram()
    if data == "reseller_api_orders":
        return screen_reseller_api_orders(user_id)
    if data == "reseller_regen_key":
        return process_reseller_regen_key(user_id, name)

    return screen_main(user_id, name)


# ==================================================
# TELEBOT HANDLERS
# ==================================================
@bot.message_handler(commands=["start"])
def cmd_start(message):
    payload = None
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) > 1:
        payload = parts[1].strip()
    text, markup = dispatch_start(message.from_user.id, message.from_user.first_name or "User", payload)
    bot.send_message(message.chat.id, text, reply_markup=markup)


@bot.message_handler(commands=["admin"])
def cmd_admin(message):
    text, markup = dispatch_admin(message.from_user.id)
    bot.send_message(message.chat.id, text, reply_markup=markup)


@bot.message_handler(commands=["cancel"])
def cmd_cancel(message):
    uid = message.from_user.id
    if uid in deposit_state:
        deposit_state.pop(uid, None)
        text, markup = screen_main(uid, message.from_user.first_name or "User")
        bot.send_message(message.chat.id, "❌ Deposit Cancelled.\n\n" + text, reply_markup=markup)
        return
    if uid in reset_wait_key or uid in pending_reset:
        reset_wait_key.discard(uid)
        pending_reset.pop(uid, None)
        text, markup = screen_reset_key(uid, message.from_user.first_name or "User")
        bot.send_message(message.chat.id, "❌ Cancelled.\n\n" + text, reply_markup=markup)
        return
    if is_admin(uid) and admin_state.get(uid):
        admin_state.pop(uid, None)
        text, markup = admin_main_screen()
        bot.send_message(message.chat.id, "❌ Cancelled.\n\n" + text, reply_markup=markup)


@bot.message_handler(content_types=["video"], func=lambda m: is_admin(m.from_user.id) and m.from_user.id in admin_state and admin_state[m.from_user.id].get("action") == "set_product_video")
def admin_video_handler(message):
    handle_admin_input(message)


@bot.message_handler(content_types=["photo", "video", "document", "audio", "voice", "animation", "sticker"], func=lambda m: is_admin(m.from_user.id) and m.from_user.id in admin_state and admin_state[m.from_user.id].get("action") == "broadcast")
def admin_broadcast_media_router(message):
    handle_admin_input(message)


@bot.message_handler(content_types=["photo", "text"], func=lambda m: m.from_user.id in deposit_state)
def deposit_input_router(message):
    handle_deposit_input(message)


@bot.message_handler(func=lambda m: m.from_user.id in reset_wait_key and m.text and not m.text.startswith("/"))
def reset_key_text_handler(message):
    uid = message.from_user.id
    key = (message.text or "").strip()
    reset_wait_key.discard(uid)
    if not key:
        bot.send_message(message.chat.id, "❌ Valid key bhejo.")
        return
    text, markup = screen_reset_pick_provider(uid, key)
    bot.send_message(message.chat.id, text, reply_markup=markup)


@bot.message_handler(func=lambda m: is_admin(m.from_user.id) and m.from_user.id in admin_state)
def admin_text_router(message):
    handle_admin_input(message)


@bot.callback_query_handler(func=lambda call: True)
def cb_handler(call):
    chat_id = call.message.chat.id
    msg_id = call.message.message_id
    data = call.data
    uid = call.from_user.id
    name = call.from_user.first_name or "User"

    if data.startswith("demo:"):
        pid = int(data.split(":")[1])
        video, caption, markup = screen_demo_video_data(pid)
        bot.answer_callback_query(call.id)
        try:
            bot.delete_message(chat_id, msg_id)
        except Exception:
            pass
        if not video:
            text, mk = screen_product_plans(pid)
            bot.send_message(chat_id, text, reply_markup=mk)
            return
        try:
            bot.send_video(chat_id, video, caption=caption, reply_markup=markup, parse_mode="HTML")
        except Exception:
            text, mk = screen_product_plans(pid)
            bot.send_message(chat_id, text, reply_markup=mk)
        return

    if data.startswith("shop_now:"):
        pid = int(data.split(":")[1])
        bot.answer_callback_query(call.id)
        try:
            bot.delete_message(chat_id, msg_id)
        except Exception:
            pass
        text, markup = screen_product_plans(pid)
        bot.send_message(chat_id, text, reply_markup=markup)
        return

    if call.message.video or call.message.animation:
        bot.answer_callback_query(call.id)
        try:
            bot.delete_message(chat_id, msg_id)
        except Exception:
            pass
        text, markup = dispatch_callback(uid, name, data)
        bot.send_message(chat_id, text, reply_markup=markup)
        return

    text, markup = dispatch_callback(uid, name, data)
    try:
        bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id, reply_markup=markup)
    except Exception:
        bot.send_message(chat_id, text, reply_markup=markup)
    bot.answer_callback_query(call.id)


# ==================================================
# FLASK RESELLER API SERVER
# ==================================================
if FLASK_AVAILABLE:
    api_app = Flask(__name__)

    def _api_auth(req):
        key = req.headers.get("X-API-Key") or req.args.get("api_key")
        if not key:
            return None
        cur.execute("SELECT user_id, status FROM reseller_accounts WHERE api_key=?", (key,))
        row = cur.fetchone()
        if not row or row[1] != "active":
            return None
        return row[0]

    @api_app.route("/api/v1/health", methods=["GET"])
    def r_health():
        return jsonify({"success": True, "message": "JITU API v1 OK", "timestamp": datetime.now().isoformat()})

    @api_app.route("/api/v1/balance", methods=["GET"])
    def r_balance():
        uid = _api_auth(request)
        if not uid:
            return jsonify({"success": False, "error": "Invalid API key"}), 401
        acc = get_reseller_account(uid)
        u = get_user(uid)
        return jsonify({
            "success": True,
            "data": {
                "user_id": uid,
                "balance": int(u[3]),
                "discount_percent": int(acc["discount_percent"]),
                "total_api_orders": acc["total_api_orders"],
                "total_api_spent": int(acc["total_api_spent"]),
                "status": acc["status"],
            },
        })

    @api_app.route("/api/v1/products", methods=["GET"])
    def r_products():
        uid = _api_auth(request)
        if not uid:
            return jsonify({"success": False, "error": "Invalid API key"}), 401
        acc = get_reseller_account(uid)
        discount = float(acc["discount_percent"])
        cur.execute("SELECT id, name FROM products WHERE active=1 ORDER BY id")
        prods = cur.fetchall()
        out = []
        for pid, pname in prods:
            cur.execute("SELECT id, plan_name, duration_value, duration_unit, price FROM plans WHERE product_id=? AND active=1", (pid,))
            plans = cur.fetchall()
            plist = []
            for plid, plname, dval, dunit, price in plans:
                avail, src = plan_available(plid)
                plist.append({
                    "id": plid,
                    "name": plname,
                    "duration": format_duration(dval, dunit),
                    "retail_price": int(price),
                    "your_price": int(price * (100 - discount) / 100),
                    "stock": "available" if avail else "out_of_stock",
                })
            if plist:
                out.append({"id": pid, "name": pname, "plans": plist})
        return jsonify({"success": True, "data": {"products": out, "your_discount_percent": int(discount)}})

    @api_app.route("/api/v1/buy", methods=["POST"])
    def r_buy():
        uid = _api_auth(request)
        if not uid:
            return jsonify({"success": False, "error": "Invalid API key"}), 401
        body = request.get_json(silent=True) or {}
        plan_id = body.get("plan_id")
        quantity = int(body.get("quantity", 1))
        reference = str(body.get("reference", ""))
        if not plan_id:
            return jsonify({"success": False, "error": "plan_id required"}), 400
        if quantity < 1 or quantity > 20:
            return jsonify({"success": False, "error": "quantity must be 1-20"}), 400
        res = reseller_api_buy(uid, int(plan_id), quantity, reference)
        return jsonify(res), (200 if res["success"] else 400)

    @api_app.route("/api/v1/orders", methods=["GET"])
    def r_orders():
        uid = _api_auth(request)
        if not uid:
            return jsonify({"success": False, "error": "Invalid API key"}), 401
        limit = min(int(request.args.get("limit", 20)), 100)
        cur.execute(
            "SELECT order_code, buyer_ref, product_name, plan_name, duration_text, price, key_code, created_at "
            "FROM reseller_orders WHERE reseller_user_id=? ORDER BY id DESC LIMIT ?",
            (uid, limit),
        )
        rows = cur.fetchall()
        orders = [
            {"order_code": r[0], "reference": r[1], "product": r[2], "plan": r[3],
             "duration": r[4], "price": int(r[5]), "key": r[6], "created_at": r[7]}
            for r in rows
        ]
        return jsonify({"success": True, "data": {"orders": orders, "count": len(orders)}})

    @api_app.route("/api/v1/docs", methods=["GET"])
    def r_docs():
        return """<!DOCTYPE html>
<html><head><title>JITU API Docs</title>
<style>body{font-family:-apple-system,sans-serif;max-width:900px;margin:40px auto;padding:20px;background:#0d1117;color:#c9d1d9;line-height:1.6}
h1,h2{color:#58a6ff}code{background:#161b22;padding:2px 6px;border-radius:4px;color:#79c0ff}
pre{background:#161b22;padding:15px;border-radius:8px;overflow-x:auto}
.ep{background:#161b22;padding:15px;border-radius:8px;margin:15px 0}
.m{display:inline-block;padding:3px 10px;border-radius:4px;font-weight:bold;color:white;font-size:12px}
.get{background:#238636}.post{background:#1f6feb}</style></head>
<body><h1>🚀 JITU RESELLER API v1</h1>
<h2>🔐 Auth</h2><p>Header: <code>X-API-Key: jitu_xxxxx</code></p>
<h2>📡 Endpoints</h2>
<div class="ep"><span class="m get">GET</span> <code>/api/v1/health</code></div>
<div class="ep"><span class="m get">GET</span> <code>/api/v1/balance</code></div>
<div class="ep"><span class="m get">GET</span> <code>/api/v1/products</code></div>
<div class="ep"><span class="m post">POST</span> <code>/api/v1/buy</code><pre>{
  "plan_id": 5,
  "quantity": 1,
  "reference": "my-order-123"
}</pre></div>
<div class="ep"><span class="m get">GET</span> <code>/api/v1/orders</code></div>
<h2>📝 Python Sample</h2><pre>import requests
API_KEY = "jitu_xxxx"
BASE = "http://your-server:8080/api/v1"

# Balance
r = requests.get(f"{BASE}/balance", headers={"X-API-Key": API_KEY})
print(r.json())

# Buy
r = requests.post(
    f"{BASE}/buy",
    headers={"X-API-Key": API_KEY},
    json={"plan_id": 5, "quantity": 1, "reference": "order-1"}
)
print(r.json())</pre>
</body></html>"""

    def run_api_server(port):
        api_app.run(host="0.0.0.0", port=port, threaded=True, use_reloader=False, debug=False)
else:
    def run_api_server(port):
        print("⚠️ Flask not installed — run: pip install flask")


# ==================================================
# START BOT
# ==================================================
if __name__ == "__main__":
    print("✅ JITU CONFIG STORE BOT Started...")
    if FLASK_AVAILABLE and get_setting("reseller_api_enabled") == "1":
        try:
            port = int(get_setting("reseller_api_port") or 8080)
            threading.Thread(target=run_api_server, args=(port,), daemon=True).start()
            print(f"✅ Reseller API Server started on 0.0.0.0:{port}")
        except Exception as e:
            print(f"⚠️ Reseller API Server failed: {e}")
    else:
        print("ℹ️ Reseller API disabled")
    bot.infinity_polling(timeout=30, long_polling_timeout=30)

    resume_pending_orders()
    bot.infinity_polling(skip_pending=True)
