"""SQLite persistence and seed data for HEASTY."""
from __future__ import annotations
import hashlib
import json
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from config import DB_PATH, ADMIN_NAME, ADMIN_EMAIL, ADMIN_PHONE, ADMIN_PASSWORD

IST = ZoneInfo("Asia/Kolkata")
ROOT = Path(__file__).resolve().parent


def now_ist() -> datetime:
    return datetime.now(IST)


def iso_now() -> str:
    return now_ist().isoformat(timespec="seconds")


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def add_months(dt: datetime, months: int) -> datetime:
    """Add calendar months, clamping to the last day of the target month."""
    month0 = dt.month - 1 + months
    year = dt.year + month0 // 12
    month = month0 % 12 + 1
    import calendar
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def password_hash(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 260_000)
    return f"pbkdf2_sha256$260000${salt.hex()}${key.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, rounds, salt_hex, key_hex = stored.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        new_key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(rounds))
        return secrets.compare_digest(new_key.hex(), key_hex)
    except (ValueError, TypeError):
        return False


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    db_path = Path(path or DB_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=20, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 20000")
    return conn


def init_db(path: str | Path | None = None) -> None:
    conn = connect(path)
    try:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            phone TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'customer' CHECK(role IN ('customer','admin')),
            whatsapp_opt_in INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS menu_items (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            description TEXT NOT NULL,
            price INTEGER NOT NULL CHECK(price >= 0),
            available INTEGER NOT NULL DEFAULT 1,
            image TEXT NOT NULL,
            vegetarian INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS payments (
            id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id),
            plan_id TEXT NOT NULL,
            plan_name TEXT NOT NULL,
            amount INTEGER NOT NULL,
            currency TEXT NOT NULL DEFAULT 'INR',
            gateway TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDING',
            provider_order_id TEXT,
            provider_payment_id TEXT,
            receipt TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS memberships (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            plan_id TEXT NOT NULL,
            plan_name TEXT NOT NULL,
            amount INTEGER NOT NULL,
            coins_granted INTEGER NOT NULL,
            payment_id TEXT NOT NULL UNIQUE REFERENCES payments(id),
            purchased_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'ACTIVE'
        );
        CREATE TABLE IF NOT EXISTS coin_lots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            membership_id INTEGER NOT NULL REFERENCES memberships(id),
            original_coins INTEGER NOT NULL,
            remaining_coins INTEGER NOT NULL,
            credited_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS orders (
            id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id),
            customer_name TEXT NOT NULL,
            customer_phone TEXT NOT NULL,
            order_type TEXT NOT NULL CHECK(order_type IN ('DINE_IN','TAKEAWAY')),
            items_json TEXT NOT NULL,
            total_amount INTEGER NOT NULL,
            coins_used INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'PENDING',
            customer_note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            accepted_at TEXT,
            deadline_at TEXT,
            ready_at TEXT,
            served_at TEXT,
            declined_at TEXT
        );
        CREATE TABLE IF NOT EXISTS coin_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            coin_lot_id INTEGER REFERENCES coin_lots(id),
            order_id TEXT REFERENCES orders(id),
            type TEXT NOT NULL CHECK(type IN ('CREDIT','REDEEM','REFUND','EXPIRE','ADJUSTMENT')),
            amount INTEGER NOT NULL,
            note TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            title TEXT NOT NULL,
            message TEXT NOT NULL,
            kind TEXT NOT NULL,
            created_at TEXT NOT NULL,
            read_at TEXT
        );
        CREATE TABLE IF NOT EXISTS whatsapp_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER REFERENCES users(id),
            audience TEXT NOT NULL,
            phone TEXT NOT NULL,
            message TEXT NOT NULL,
            status TEXT NOT NULL,
            mode TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_orders_status_created ON orders(status, created_at);
        CREATE INDEX IF NOT EXISTS idx_orders_user_created ON orders(user_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_coin_lots_user_expiry ON coin_lots(user_id, expires_at);
        CREATE INDEX IF NOT EXISTS idx_coin_tx_user_date ON coin_transactions(user_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id, read_at);
        """)
        menu_path = ROOT / "data" / "menu.json"
        menu = json.loads(menu_path.read_text(encoding="utf-8"))
        conn.executemany("""INSERT INTO menu_items(id,name,category,description,price,available,image,vegetarian)
            VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
            name=excluded.name, category=excluded.category, description=excluded.description,
            price=excluded.price, image=excluded.image, vegetarian=excluded.vegetarian""",
            [(m["id"],m["name"],m["category"],m["description"],m["price"],int(m["available"]),m["image"],int(m["vegetarian"])) for m in menu])
        admin = conn.execute("SELECT id FROM users WHERE email = ? COLLATE NOCASE", (ADMIN_EMAIL,)).fetchone()
        if not admin:
            conn.execute("INSERT INTO users(name,phone,email,password_hash,role,created_at) VALUES(?,?,?,?,?,?)",
                         (ADMIN_NAME, ADMIN_PHONE, ADMIN_EMAIL, password_hash(ADMIN_PASSWORD), "admin", iso_now()))
        conn.commit()
    finally:
        conn.close()


def clean_expired_sessions(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (iso_now(),))
