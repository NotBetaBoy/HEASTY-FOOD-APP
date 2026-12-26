"""HEASTY Restaurant App — dependency-light HTTP server.
Run with: python server.py
"""
from __future__ import annotations
import getpass
import json
import mimetypes
import re
import secrets
import sys
import threading
import time
from datetime import timedelta
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import config
import db
import services
from db import connect, iso_now, now_ist, password_hash, verify_password
from services import public_user
from services import AppError

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
MAX_BODY = 1_000_000


_login_failures: dict = {}
_login_lock = threading.Lock()


def check_login_allowed(key):
    with _login_lock:
        now = time.monotonic()
        recent = [t for t in _login_failures.get(key, []) if now - t < config.LOGIN_LOCK_SECONDS]
        _login_failures[key] = recent
        if len(recent) >= config.LOGIN_MAX_FAILURES:
            raise AppError("Too many failed attempts. Please try again in 15 minutes.", 429, "too_many_attempts")


def record_login_failure(key):
    with _login_lock:
        _login_failures.setdefault(key, []).append(time.monotonic())


def normalize_phone(value):
    return re.sub(r"[^0-9+]", "", value)


def menu_item(row):
    item = dict(row)
    photo = f"dishes/{item['id']}.jpg"
    item["photo"] = photo if (STATIC / "assets" / photo).is_file() else None
    return item


def json_bytes(payload) -> bytes:
    return json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")


class HEASTYHandler(BaseHTTPRequestHandler):
    server_version = "HEASTY/1.0"

    def log_message(self, fmt, *args):
        # Keep local development output useful without dumping request bodies.
        sys.stdout.write("[HEASTY] " + (fmt % args) + "\n")

    def _headers(self, status=200, content_type="application/json; charset=utf-8", extra=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store" if "/api/" in self.path else "no-cache")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; script-src 'self' https://checkout.razorpay.com; connect-src 'self' https://api.razorpay.com https://checkout.razorpay.com https://*.razorpay.com; font-src 'self' data: https://fonts.gstatic.com; frame-src https://api.razorpay.com https://checkout.razorpay.com https://*.razorpay.com")
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()

    def _json(self, payload, status=200, extra=None):
        body = json_bytes(payload)
        self._headers(status, extra=extra)
        self.wfile.write(body)

    def _raw_body(self):
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            raise AppError("Invalid request.", 400)
        if length < 0:
            raise AppError("Invalid request.", 400)
        if length > MAX_BODY:
            raise AppError("Request is too large.", 413)
        return self.rfile.read(length) if length else b"{}"

    def _body(self):
        raw = self._raw_body()
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise AppError("Request body must be valid JSON.", 400)
        if not isinstance(data, dict):
            raise AppError("Request body must be a JSON object.", 400)
        return data

    def _session_user(self):
        cookie = SimpleCookie()
        cookie.load(self.headers.get("Cookie", ""))
        morsel = cookie.get("heasty_session")
        if not morsel:
            return None
        token = morsel.value
        conn = connect()
        try:
            row = conn.execute("""SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id
                WHERE s.token=? AND s.expires_at>? AND u.is_active=1""", (token, iso_now())).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def _require_user(self, role=None):
        user = self._session_user()
        if not user:
            raise AppError("Please log in to continue.", 401, "authentication_required")
        if role and user["role"] != role:
            raise AppError("You do not have permission to access this section.", 403, "forbidden")
        return user

    def _session_cookie(self, token):
        secure = "; Secure" if config.PUBLIC_URL.startswith("https://") else ""
        return f"heasty_session={token}; HttpOnly; SameSite=Lax; Path=/; Max-Age={config.SESSION_HOURS*3600}{secure}"

    def _new_session(self, user_id):
        token = secrets.token_urlsafe(36)
        expiry = now_ist() + timedelta(hours=config.SESSION_HOURS)
        conn = connect()
        try:
            conn.execute("INSERT INTO sessions(token,user_id,expires_at,created_at) VALUES(?,?,?,?)",
                         (token, user_id, expiry.isoformat(timespec="seconds"), iso_now()))
            conn.commit()
        finally:
            conn.close()
        return token

    def _route(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        q = parse_qs(parsed.query)
        return path, q

    def do_GET(self):
        try:
            path, q = self._route()
            if path == "/api/health":
                return self._json({"ok": True, "app": "HEASTY", "version": "1.0.0", "time": iso_now()})
            if path == "/api/auth/me":
                user = self._session_user()
                return self._json({"user": public_user(user)})
            if path == "/api/menu":
                conn = connect()
                try:
                    rows = conn.execute("SELECT * FROM menu_items ORDER BY CASE category WHEN 'Cold Beverages' THEN 1 WHEN 'Hot Beverages' THEN 2 WHEN 'Wraps' THEN 3 WHEN 'Breads' THEN 4 WHEN 'Oatmeal' THEN 5 WHEN 'Boiled Eggs' THEN 6 ELSE 7 END, name").fetchall()
                    return self._json({"items": [menu_item(r) for r in rows]})
                finally:
                    conn.close()
            if path == "/api/membership/plans":
                return self._json({"plans": services.membership_plans(), "coin_value_inr": config.COIN_VALUE_INR,
                                   "coin_validity_months": config.COIN_VALIDITY_MONTHS})
            if path == "/api/customer/dashboard":
                user = self._require_user("customer")
                return self._json(services.customer_dashboard(user["id"]))
            if path == "/api/customer/orders":
                user = self._require_user("customer")
                return self._json({"orders": services.customer_orders(user["id"])})
            if path == "/api/customer/notifications":
                user = self._require_user("customer")
                return self._json({"notifications": services.list_notifications(user["id"])})
            if path == "/api/admin/overview":
                self._require_user("admin")
                return self._json(services.admin_overview())
            if path == "/api/admin/orders":
                self._require_user("admin")
                return self._json({"orders": services.admin_orders()})
            if path == "/api/admin/members":
                self._require_user("admin")
                search = (q.get("search") or [""])[0]
                return self._json({"members": services.admin_members(search)})
            if path == "/api/admin/customers":
                self._require_user("admin")
                search = (q.get("search") or [""])[0]
                return self._json({"customers": services.admin_customers(search)})
            if path.startswith("/api/admin/members/") and path.endswith("/transactions"):
                self._require_user("admin")
                try:
                    user_id = int(path.split("/")[4])
                except ValueError:
                    raise AppError("Member not found.", 404)
                conn = connect()
                try:
                    rows = conn.execute("""SELECT t.*,l.expires_at FROM coin_transactions t
                        LEFT JOIN coin_lots l ON l.id=t.coin_lot_id WHERE t.user_id=? ORDER BY t.id DESC LIMIT 200""", (user_id,)).fetchall()
                    return self._json({"transactions": [dict(r) for r in rows]})
                finally:
                    conn.close()
            if path == "/api/admin/whatsapp/logs":
                self._require_user("admin")
                return self._json({"logs": services.whatsapp_logs()})
            if path == "/api/admin/config":
                self._require_user("admin")
                return self._json({"payment_mode": config.PAYMENT_MODE, "whatsapp_mode": config.WHATSAPP_MODE,
                                   "public_url": config.PUBLIC_URL, "coin_value_inr": config.COIN_VALUE_INR,
                                   "coin_validity_months": config.COIN_VALIDITY_MONTHS,
                                   "preparation_minutes": config.ORDER_PREPARATION_MINUTES})
            if path == "/" or path == "/index.html":
                return self._static("index.html")
            if path.startswith("/static/"):
                return self._static(path[len("/static/"):])
            return self._json({"error": "Not found"}, 404)
        except AppError as exc:
            self._json({"error": exc.message, "code": exc.code}, exc.status)
        except Exception as exc:
            print("GET ERROR:", repr(exc))
            self._json({"error": "Unexpected server error. Check the server console."}, 500)

    def do_POST(self):
        try:
            path, _ = self._route()
            if path == "/api/webhooks/razorpay":
                raw = self._raw_body()
                result = services.process_razorpay_webhook(raw, self.headers.get("X-Razorpay-Signature", ""))
                return self._json(result)
            data = self._body()
            if path == "/api/auth/register":
                name = str(data.get("name", "")).strip()[:80]
                phone = normalize_phone(str(data.get("phone", "")))
                email = str(data.get("email", "")).strip().lower()[:150]
                password = str(data.get("password", ""))
                whatsapp_opt_in = bool(data.get("whatsapp_opt_in", False))
                if len(name) < 2:
                    raise AppError("Enter your full name.")
                if not re.fullmatch(r"\+?[0-9]{10,15}", phone):
                    raise AppError("Enter a valid phone number with 10–15 digits.")
                if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
                    raise AppError("Enter a valid email address.")
                if len(password) < 8:
                    raise AppError("Password must contain at least 8 characters.")
                conn = connect()
                try:
                    conn.execute("INSERT INTO users(name,phone,email,password_hash,role,whatsapp_opt_in,created_at) VALUES(?,?,?,?,?,?,?)",
                                 (name, phone, email, password_hash(password), "customer", int(whatsapp_opt_in), iso_now()))
                    row = conn.execute("SELECT * FROM users WHERE email=? COLLATE NOCASE", (email,)).fetchone()
                    conn.commit()
                except Exception as exc:
                    conn.rollback()
                    if "UNIQUE constraint failed" in str(exc):
                        raise AppError("An account already exists with this phone number or email.", 409, "account_exists")
                    raise
                finally:
                    conn.close()
                token = self._new_session(row["id"])
                return self._json({"user": public_user(row)}, 201, {"Set-Cookie": self._session_cookie(token)})
            if path == "/api/auth/login":
                identifier = str(data.get("identifier", "")).strip()
                password = str(data.get("password", ""))
                phone = identifier if "@" in identifier else normalize_phone(identifier)
                attempt_key = (self.client_address[0], identifier.lower() if "@" in identifier else phone)
                check_login_allowed(attempt_key)
                conn = connect()
                try:
                    row = conn.execute("SELECT * FROM users WHERE (email=? COLLATE NOCASE OR phone=?) AND is_active=1", (identifier.lower(), phone)).fetchone()
                finally:
                    conn.close()
                if not row or not verify_password(password, row["password_hash"]):
                    record_login_failure(attempt_key)
                    raise AppError("Phone/email or password is incorrect.", 401, "invalid_credentials")
                with _login_lock:
                    _login_failures.pop(attempt_key, None)
                token = self._new_session(row["id"])
                return self._json({"user": public_user(row)}, 200, {"Set-Cookie": self._session_cookie(token)})
            if path == "/api/auth/logout":
                cookie = SimpleCookie(); cookie.load(self.headers.get("Cookie", ""))
                morsel = cookie.get("heasty_session")
                if morsel:
                    conn = connect()
                    try:
                        conn.execute("DELETE FROM sessions WHERE token=?", (morsel.value,)); conn.commit()
                    finally:
                        conn.close()
                return self._json({"ok": True}, 200, {"Set-Cookie": "heasty_session=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"})
            if path == "/api/orders":
                user = self._require_user("customer")
                return self._json({"order": services.create_order(user["id"], data)}, 201)
            if path == "/api/membership/checkout":
                user = self._require_user("customer")
                return self._json(services.create_membership_checkout(user["id"], str(data.get("plan_id", ""))), 201)
            if path == "/api/membership/demo-confirm":
                user = self._require_user("customer")
                result = services.confirm_demo_payment(user["id"], str(data.get("payment_id", "")))
                return self._json(result)
            if path == "/api/membership/razorpay/verify":
                user = self._require_user("customer")
                result = services.verify_razorpay_payment(user["id"], str(data.get("payment_id", "")),
                    str(data.get("razorpay_order_id", "")), str(data.get("razorpay_payment_id", "")),
                    str(data.get("razorpay_signature", "")))
                return self._json(result)
            if path == "/api/customer/preferences":
                user = self._require_user("customer")
                conn = connect()
                try:
                    conn.execute("UPDATE users SET whatsapp_opt_in=? WHERE id=?", (int(bool(data.get("whatsapp_opt_in"))), user["id"]))
                    conn.commit()
                finally:
                    conn.close()
                return self._json({"ok": True, "whatsapp_opt_in": bool(data.get("whatsapp_opt_in"))})
            if path == "/api/notifications/read":
                user = self._require_user()
                notification_id = data.get("notification_id")
                try:
                    notification_id = int(notification_id) if notification_id else None
                except (TypeError, ValueError):
                    raise AppError("Invalid notification.", 400)
                services.mark_notification_read(user["id"], notification_id)
                return self._json({"ok": True})
            if path.startswith("/api/admin/orders/") and path.endswith("/action"):
                self._require_user("admin")
                order_id = path.split("/")[4]
                result = services.update_order_status(order_id, str(data.get("action", "")))
                return self._json({"order": result})
            if path.startswith("/api/admin/menu/") and path.endswith("/availability"):
                self._require_user("admin")
                item_id = path.split("/")[4]
                conn = connect()
                try:
                    cur = conn.execute("UPDATE menu_items SET available=? WHERE id=?", (int(bool(data.get("available"))), item_id))
                    conn.commit()
                    if not cur.rowcount:
                        raise AppError("Menu item not found.", 404)
                finally:
                    conn.close()
                return self._json({"ok": True})
            if path == "/api/admin/whatsapp/campaign":
                self._require_user("admin")
                return self._json(services.send_whatsapp_campaign(str(data.get("audience", "")), str(data.get("message", ""))))
            return self._json({"error": "Not found"}, 404)
        except AppError as exc:
            self._json({"error": exc.message, "code": exc.code}, exc.status)
        except Exception as exc:
            print("POST ERROR:", repr(exc))
            self._json({"error": "Unexpected server error. Check the server console."}, 500)

    def _static(self, relative):
        path = (STATIC / relative).resolve()
        if STATIC.resolve() not in path.parents and path != STATIC.resolve():
            return self._json({"error": "Not found"}, 404)
        if not path.exists() or not path.is_file():
            return self._json({"error": "Not found"}, 404)
        content_type = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in ("application/javascript", "application/json"):
            content_type += "; charset=utf-8"
        body = path.read_bytes()
        self._headers(200, content_type)
        self.wfile.write(body)


def admin_uses_weak_password():
    conn = connect()
    try:
        rows = conn.execute("SELECT password_hash FROM users WHERE role='admin'").fetchall()
    finally:
        conn.close()
    return any(verify_password(p, r["password_hash"]) for r in rows for p in config.WEAK_ADMIN_PASSWORDS)


def set_admin_password():
    db.init_db()
    password = getpass.getpass("New admin password (10+ characters): ")
    if len(password) < 10 or password in config.WEAK_ADMIN_PASSWORDS:
        sys.exit("Password not changed: use 10 or more characters that are not in the documentation.")
    if password != getpass.getpass("Type it again: "):
        sys.exit("Password not changed: the two entries differ.")
    conn = connect()
    try:
        conn.execute("UPDATE users SET password_hash=? WHERE role='admin'", (password_hash(password),))
        conn.execute("DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE role='admin')")
        conn.commit()
    finally:
        conn.close()
    print("Admin password changed. Old admin sessions were signed out.")


def main():
    if "--set-admin-password" in sys.argv:
        return set_admin_password()
    db.init_db()
    weak = admin_uses_weak_password()
    if weak and not config.is_local_only():
        sys.exit("Refusing to start: the admin still has a documented default password on a non-local server.\n"
                 "Run:  python server.py --set-admin-password")
    conn = connect()
    try:
        db.clean_expired_sessions(conn)
        conn.commit()
    finally:
        conn.close()
    qr_file = STATIC / "assets" / "restaurant-qr.png"
    services.generate_qr_png(config.PUBLIC_URL, qr_file)
    server = ThreadingHTTPServer((config.HOST, config.PORT), HEASTYHandler)
    print("\nHEASTY Restaurant App is running")
    print(f"Customer app : http://localhost:{config.PORT}")
    if weak and config.ADMIN_PASSWORD == config.DEFAULT_ADMIN_PASSWORD:
        print(f"Admin login  : {config.ADMIN_EMAIL} / {config.ADMIN_PASSWORD}  (local testing only)")
    else:
        print(f"Admin login  : {config.ADMIN_EMAIL}")
    print(f"Payment mode : {config.PAYMENT_MODE}")
    print(f"WhatsApp mode: {config.WHATSAPP_MODE}")
    print("Press Ctrl+C to stop.\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping HEASTY server...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
