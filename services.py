"""Business rules for orders, memberships, rewards and messaging."""
from __future__ import annotations
import hashlib
import hmac
import json
import secrets
import urllib.error
import urllib.request
from datetime import timedelta
from typing import Any

from config import (
    MEMBERSHIP_PLANS, COIN_VALUE_INR, COIN_VALIDITY_MONTHS,
    ORDER_PREPARATION_MINUTES, PAYMENT_MODE, RAZORPAY_KEY_ID,
    RAZORPAY_KEY_SECRET, WHATSAPP_MODE, WHATSAPP_ACCESS_TOKEN,
    WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_API_VERSION, WHATSAPP_TEMPLATE_NAME, WHATSAPP_TEMPLATE_LANGUAGE,
    demo_payments_allowed,
)
from db import connect, now_ist, iso_now, parse_dt, add_months


class AppError(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "invalid_request"):
        super().__init__(message)
        self.message, self.status, self.code = message, status, code


def as_dict(row):
    return dict(row) if row is not None else None


def public_user(row):
    if not row:
        return None
    return {"id": row["id"], "name": row["name"], "phone": row["phone"],
            "email": row["email"], "role": row["role"],
            "whatsapp_opt_in": bool(row["whatsapp_opt_in"]), "created_at": row["created_at"]}


def notify(conn, user_id: int, title: str, message: str, kind: str = "GENERAL") -> None:
    conn.execute("INSERT INTO notifications(user_id,title,message,kind,created_at) VALUES(?,?,?,?,?)",
                 (user_id, title, message, kind, iso_now()))


def expire_due_lots(conn, user_id: int | None = None) -> int:
    now = iso_now()
    if user_id is None:
        rows = conn.execute("SELECT * FROM coin_lots WHERE remaining_coins > 0 AND expires_at <= ?", (now,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM coin_lots WHERE user_id=? AND remaining_coins > 0 AND expires_at <= ?", (user_id, now)).fetchall()
    expired_total = 0
    for lot in rows:
        amount = int(lot["remaining_coins"])
        if amount <= 0:
            continue
        changed = conn.execute("UPDATE coin_lots SET remaining_coins=0 WHERE id=? AND remaining_coins>0", (lot["id"],))
        if not changed.rowcount:  # another request expired this batch first
            continue
        conn.execute("INSERT INTO coin_transactions(user_id,coin_lot_id,type,amount,note,created_at) VALUES(?,?,?,?,?,?)",
                     (lot["user_id"], lot["id"], "EXPIRE", amount, "Unused coins expired after their two-month validity", now))
        notify(conn, lot["user_id"], "Some HEASTY coins have expired",
               f"{amount} unused virtual coins have expired. Check your wallet for the latest balance.", "COIN_EXPIRY")
        expired_total += amount
    return expired_total


def get_wallet(conn, user_id: int, commit: bool = True) -> dict[str, Any]:
    expire_due_lots(conn, user_id)
    row = conn.execute("SELECT COALESCE(SUM(remaining_coins),0) AS balance FROM coin_lots WHERE user_id=? AND expires_at > ?",
                       (user_id, iso_now())).fetchone()
    balance = int(row["balance"] or 0)
    now = now_ist()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")
    day_end = (now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).isoformat(timespec="seconds")
    used = conn.execute("""SELECT COUNT(DISTINCT r.order_id) AS c
        FROM coin_transactions r JOIN orders o ON o.id=r.order_id
        WHERE r.user_id=? AND r.type='REDEEM' AND r.created_at>=? AND r.created_at<? AND o.status!='DECLINED'""",
        (user_id, day_start, day_end)).fetchone()["c"]
    lots = conn.execute("""SELECT id, original_coins, remaining_coins, credited_at, expires_at
        FROM coin_lots WHERE user_id=? ORDER BY expires_at ASC""", (user_id,)).fetchall()
    txs = conn.execute("""SELECT id,type,amount,note,order_id,created_at FROM coin_transactions
        WHERE user_id=? ORDER BY id DESC LIMIT 50""", (user_id,)).fetchall()
    if commit:
        conn.commit()
    return {"balance": balance, "can_redeem_today": int(used) == 0, "redeemed_today": int(used) > 0,
            "coin_value_inr": COIN_VALUE_INR, "lots": [dict(r) for r in lots],
            "transactions": [dict(r) for r in txs]}


def _redeem_coins(conn, user_id: int, order_id: str, amount: int) -> None:
    lots = conn.execute("""SELECT * FROM coin_lots WHERE user_id=? AND remaining_coins>0 AND expires_at>?
        ORDER BY expires_at ASC, credited_at ASC, id ASC""", (user_id, iso_now())).fetchall()
    remaining = amount
    for lot in lots:
        if remaining <= 0:
            break
        take = min(remaining, int(lot["remaining_coins"]))
        conn.execute("UPDATE coin_lots SET remaining_coins=remaining_coins-? WHERE id=?", (take, lot["id"]))
        conn.execute("""INSERT INTO coin_transactions(user_id,coin_lot_id,order_id,type,amount,note,created_at)
            VALUES(?,?,?,?,?,?,?)""", (user_id, lot["id"], order_id, "REDEEM", take,
            f"Redeemed for order {order_id}", iso_now()))
        remaining -= take
    if remaining:
        raise AppError("Your unexpired coin balance is not sufficient for this order.", 409, "insufficient_coins")


def _refund_order_coins(conn, order_id: str, user_id: int) -> int:
    rows = conn.execute("""SELECT r.coin_lot_id, r.amount, l.expires_at, l.remaining_coins
        FROM coin_transactions r LEFT JOIN coin_lots l ON l.id=r.coin_lot_id
        WHERE r.order_id=? AND r.user_id=? AND r.type='REDEEM'""", (order_id, user_id)).fetchall()
    refunded = 0
    for row in rows:
        amount = int(row["amount"])
        lot_id = row["coin_lot_id"]
        if lot_id and row["expires_at"] and row["expires_at"] > iso_now():
            conn.execute("UPDATE coin_lots SET remaining_coins=remaining_coins+? WHERE id=?", (amount, lot_id))
            refunded += amount
            note = f"Restored after order {order_id} was declined; original expiry retained"
        else:
            note = f"Order {order_id} declined; {amount} coins not restored because their batch had expired"
        # An expired batch gets a zero-value entry so balances and reports stay correct.
        restored = note.startswith("Restored")
        conn.execute("""INSERT INTO coin_transactions(user_id,coin_lot_id,order_id,type,amount,note,created_at)
            VALUES(?,?,?,?,?,?,?)""", (user_id, lot_id, order_id, "REFUND" if restored else "ADJUSTMENT",
                                     amount if restored else 0, note, iso_now()))
    return refunded


def create_order(user_id: int, payload: dict) -> dict:
    order_type = str(payload.get("order_type", "")).upper()
    if order_type not in ("DINE_IN", "TAKEAWAY"):
        raise AppError("Choose Dine-in or Takeaway.")
    items = payload.get("items")
    if not isinstance(items, list) or not items or len(items) > 30:
        raise AppError("Add at least one menu item to your cart.")
    note = str(payload.get("note", "")).strip()[:300]
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        user = conn.execute("SELECT * FROM users WHERE id=? AND role='customer' AND is_active=1", (user_id,)).fetchone()
        if not user:
            raise AppError("Customer account not found.", 404)
        item_map = {}
        for raw in items:
            if not isinstance(raw, dict):
                raise AppError("Invalid cart item.")
            item_id = str(raw.get("id", ""))
            qty = raw.get("quantity", 1)
            if not isinstance(qty, int) or qty < 1 or qty > 20:
                raise AppError("Item quantity must be between 1 and 20.")
            item = conn.execute("SELECT * FROM menu_items WHERE id=? AND available=1", (item_id,)).fetchone()
            if not item:
                raise AppError("One of the selected menu items is unavailable.", 409)
            item_map[item_id] = item_map.get(item_id, 0) + qty
        order_items = []
        total = 0
        for item_id, qty in item_map.items():
            item = conn.execute("SELECT * FROM menu_items WHERE id=?", (item_id,)).fetchone()
            line_total = int(item["price"]) * qty
            total += line_total
            order_items.append({"id": item_id, "name": item["name"], "category": item["category"],
                                "price": int(item["price"]), "quantity": qty, "line_total": line_total})
        use_coins = bool(payload.get("redeem_coins", False))
        order_id = f"HST-{now_ist().strftime('%y%m%d')}-{secrets.token_hex(3).upper()}"
        coins_used = total if use_coins else 0  # 1 coin = ₹1 in this starter configuration.
        if use_coins:
            expire_due_lots(conn, user_id)
            wallet = get_wallet(conn, user_id, commit=False)
            if not wallet["can_redeem_today"]:
                raise AppError("You have already redeemed coins today. You can redeem again tomorrow.", 409, "daily_redemption_limit")
            if wallet["balance"] < coins_used:
                raise AppError(f"You need {coins_used} coins to cover this order. Your available balance is {wallet['balance']}.", 409, "insufficient_coins")
        customer_name = str(payload.get("customer_name") or user["name"]).strip()[:80]
        if len(customer_name) < 2:
            raise AppError("Please provide a valid customer name.")
        created = iso_now()
        conn.execute("""INSERT INTO orders(id,user_id,customer_name,customer_phone,order_type,items_json,total_amount,
            coins_used,status,customer_note,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (order_id, user_id, customer_name, user["phone"], order_type, json.dumps(order_items), total,
             coins_used, "PENDING", note, created))
        if use_coins:
            _redeem_coins(conn, user_id, order_id, coins_used)
            notify(conn, user_id, "Coins redeemed successfully",
                   f"You used {coins_used} coins for order {order_id}. If the restaurant declines this order, the coins will be restored.", "COIN_REDEEM")
        notify(conn, user_id, "Order placed successfully", f"Your order {order_id} has been sent to HEASTY for approval.", "ORDER")
        conn.commit()
        return get_order_for_user(order_id, user_id)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_order_for_user(order_id: str, user_id: int) -> dict:
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM orders WHERE id=? AND user_id=?", (order_id, user_id)).fetchone()
        if not row:
            raise AppError("Order not found.", 404)
        return _order_dict(row)
    finally:
        conn.close()


def _order_dict(row) -> dict:
    result = dict(row)
    result["items"] = json.loads(result.pop("items_json"))
    return result


def update_order_status(order_id: str, status: str) -> dict:
    status = status.upper()
    allowed = {"ACCEPT", "DECLINE", "READY", "SERVED"}
    if status not in allowed:
        raise AppError("Unsupported order action.")
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        order = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not order:
            raise AppError("Order not found.", 404)
        now = now_ist()
        if status == "ACCEPT":
            if order["status"] != "PENDING":
                raise AppError("Only pending orders can be accepted.", 409)
            deadline = now + timedelta(minutes=ORDER_PREPARATION_MINUTES)
            conn.execute("UPDATE orders SET status='PREPARING',accepted_at=?,deadline_at=? WHERE id=?",
                         (now.isoformat(timespec="seconds"), deadline.isoformat(timespec="seconds"), order_id))
            notify(conn, order["user_id"], "Your order was accepted", "Hold up, your order is getting ready.", "ORDER")
        elif status == "DECLINE":
            if order["status"] != "PENDING":
                raise AppError("Only pending orders can be declined.", 409)
            conn.execute("UPDATE orders SET status='DECLINED',declined_at=? WHERE id=?", (iso_now(), order_id))
            refunded = _refund_order_coins(conn, order_id, order["user_id"])
            msg = f"Your order {order_id} was declined by the restaurant."
            if order["coins_used"]:
                msg += f" {refunded} coins were restored to your wallet where the original coin batch is still valid."
            notify(conn, order["user_id"], "Order declined", msg, "ORDER")
        elif status == "READY":
            if order["status"] != "PREPARING":
                raise AppError("Only preparing orders can be marked ready.", 409)
            conn.execute("UPDATE orders SET status='READY',ready_at=? WHERE id=?", (iso_now(), order_id))
            notify(conn, order["user_id"], "Your food is ready", "Your food order is ready! Please collect it when your name is called.", "ORDER")
        elif status == "SERVED":
            if order["status"] != "READY":
                raise AppError("Mark an order Ready before marking it Served.", 409)
            conn.execute("UPDATE orders SET status='SERVED',served_at=? WHERE id=?", (iso_now(), order_id))
            notify(conn, order["user_id"], "Order served", "Your food has been served. Enjoy!", "ORDER")
        updated = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        conn.commit()
        return _order_dict(updated)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def membership_plans() -> list[dict]:
    return [dict(plan) for plan in MEMBERSHIP_PLANS]


def create_membership_checkout(user_id: int, plan_id: str) -> dict:
    plan = next((p for p in MEMBERSHIP_PLANS if p["id"] == plan_id), None)
    if not plan:
        raise AppError("Membership plan not found.", 404)
    if PAYMENT_MODE != "razorpay" and not demo_payments_allowed():
        raise AppError("Online membership payment is not set up yet. Please ask the restaurant.", 503, "payment_not_configured")
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        payment_id = f"PAY-{now_ist().strftime('%y%m%d')}-{secrets.token_hex(4).upper()}"
        receipt = f"heasty-{payment_id.lower()}"
        if PAYMENT_MODE == "razorpay":
            if not RAZORPAY_KEY_ID or not RAZORPAY_KEY_SECRET:
                raise AppError("Razorpay is selected but API keys are not configured. Use demo mode or add the keys to .env.", 503, "payment_not_configured")
            amount_paise = int(plan["price"] * 100)
            payload = json.dumps({"amount": amount_paise, "currency": "INR", "receipt": receipt,
                                  "notes": {"heasty_user_id": str(user_id), "plan_id": plan_id}}).encode()
            req = urllib.request.Request("https://api.razorpay.com/v1/orders", data=payload, method="POST")
            import base64
            auth = base64.b64encode(f"{RAZORPAY_KEY_ID}:{RAZORPAY_KEY_SECRET}".encode()).decode()
            req.add_header("Authorization", f"Basic {auth}")
            req.add_header("Content-Type", "application/json")
            try:
                with urllib.request.urlopen(req, timeout=20) as response:
                    provider = json.loads(response.read().decode())
            except Exception as exc:
                raise AppError(f"Could not create Razorpay order: {str(exc)[:180]}", 502, "gateway_error")
            gateway = "razorpay"
            provider_order_id = provider["id"]
        else:
            gateway = "demo"
            provider_order_id = f"demo_order_{secrets.token_hex(6)}"
        conn.execute("""INSERT INTO payments(id,user_id,plan_id,plan_name,amount,gateway,status,provider_order_id,receipt,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (payment_id, user_id, plan_id, plan["name"], plan["price"], gateway,
            "PENDING", provider_order_id, receipt, iso_now(), iso_now()))
        conn.commit()
        result = {"payment_id": payment_id, "plan": plan, "gateway": gateway, "mode": PAYMENT_MODE,
                  "provider_order_id": provider_order_id, "amount_paise": int(plan["price"] * 100)}
        if gateway == "razorpay":
            result["key_id"] = RAZORPAY_KEY_ID
        return result
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _activate_paid_membership(conn, payment) -> dict:
    existing = conn.execute("SELECT * FROM memberships WHERE payment_id=?", (payment["id"],)).fetchone()
    if existing:
        return dict(existing)
    plan = next((p for p in MEMBERSHIP_PLANS if p["id"] == payment["plan_id"]), None)
    if not plan:
        raise AppError("The purchased plan is no longer available.", 409)
    purchased = now_ist()
    expiry = add_months(purchased, COIN_VALIDITY_MONTHS)
    cur = conn.execute("""INSERT INTO memberships(user_id,plan_id,plan_name,amount,coins_granted,payment_id,purchased_at,status)
        VALUES(?,?,?,?,?,?,?,'ACTIVE')""", (payment["user_id"], plan["id"], plan["name"], plan["price"], plan["coins"],
        payment["id"], purchased.isoformat(timespec="seconds")))
    membership_id = cur.lastrowid
    cur = conn.execute("""INSERT INTO coin_lots(user_id,membership_id,original_coins,remaining_coins,credited_at,expires_at)
        VALUES(?,?,?,?,?,?)""", (payment["user_id"], membership_id, plan["coins"], plan["coins"],
        purchased.isoformat(timespec="seconds"), expiry.isoformat(timespec="seconds")))
    conn.execute("""INSERT INTO coin_transactions(user_id,coin_lot_id,type,amount,note,created_at)
        VALUES(?,?,'CREDIT',?,?,?)""", (payment["user_id"], cur.lastrowid, plan["coins"],
        f"{plan['name']} membership coins credited", purchased.isoformat(timespec="seconds")))
    notify(conn, payment["user_id"], "Membership activated",
           f"Your {plan['name']} membership is active. {plan['coins']} coins have been credited and will expire on {expiry.strftime('%d %b %Y')}.",
           "MEMBERSHIP")
    return {"id": membership_id, "user_id": payment["user_id"], "plan_name": plan["name"],
            "coins_granted": plan["coins"], "purchased_at": purchased.isoformat(timespec="seconds"),
            "coin_expiry": expiry.isoformat(timespec="seconds"), "status": "ACTIVE"}


def confirm_demo_payment(user_id: int, payment_id: str) -> dict:
    if PAYMENT_MODE == "razorpay" or not demo_payments_allowed():
        raise AppError("Simulated payments are disabled on this server.", 403, "demo_disabled")
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        payment = conn.execute("SELECT * FROM payments WHERE id=? AND user_id=?", (payment_id, user_id)).fetchone()
        if not payment:
            raise AppError("Payment record not found.", 404)
        if payment["gateway"] != "demo":
            raise AppError("This payment is not a demo checkout.", 409)
        if payment["status"] == "SUCCESS":
            membership = conn.execute("SELECT * FROM memberships WHERE payment_id=?", (payment_id,)).fetchone()
            conn.commit()
            return {"payment_status": "SUCCESS", "membership": dict(membership)}
        conn.execute("UPDATE payments SET status='SUCCESS',provider_payment_id=?,updated_at=? WHERE id=?",
                     (f"demo_pay_{secrets.token_hex(5)}", iso_now(), payment_id))
        fresh = conn.execute("SELECT * FROM payments WHERE id=?", (payment_id,)).fetchone()
        membership = _activate_paid_membership(conn, fresh)
        conn.commit()
        return {"payment_status": "SUCCESS", "membership": membership}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _fetch_razorpay_payment_details(payment_id: str) -> dict:
    """Fetch provider-side payment status so browser success alone is never trusted."""
    if not RAZORPAY_KEY_ID or not RAZORPAY_KEY_SECRET:
        raise AppError("Razorpay credentials are not configured.", 503)
    import base64
    auth = base64.b64encode(f"{RAZORPAY_KEY_ID}:{RAZORPAY_KEY_SECRET}".encode()).decode()
    req = urllib.request.Request(f"https://api.razorpay.com/v1/payments/{payment_id}", method="GET")
    req.add_header("Authorization", f"Basic {auth}")
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            return json.loads(response.read().decode())
    except Exception as exc:
        raise AppError(f"Could not confirm payment status with Razorpay: {str(exc)[:160]}", 502, "gateway_error")


def verify_razorpay_payment(user_id: int, payment_id: str, razorpay_order_id: str, razorpay_payment_id: str, signature: str) -> dict:
    if not RAZORPAY_KEY_SECRET:
        raise AppError("Razorpay secret is not configured.", 503)
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        payment = conn.execute("SELECT * FROM payments WHERE id=? AND user_id=?", (payment_id, user_id)).fetchone()
        if not payment or payment["gateway"] != "razorpay":
            raise AppError("Payment order does not match this account.", 404)
        # Use the provider order ID stored by our server, not a value trusted from the browser.
        stored_order_id = payment["provider_order_id"]
        if stored_order_id != razorpay_order_id:
            raise AppError("Payment order ID does not match the server record.", 400, "invalid_payment_order")
        expected = hmac.new(RAZORPAY_KEY_SECRET.encode(), f"{stored_order_id}|{razorpay_payment_id}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature or ""):
            raise AppError("Payment signature verification failed.", 400, "invalid_payment_signature")
        provider_payment = _fetch_razorpay_payment_details(razorpay_payment_id)
        if provider_payment.get("order_id") != stored_order_id:
            raise AppError("Razorpay payment is not linked to this membership order.", 400, "payment_order_mismatch")
        if int(provider_payment.get("amount", -1)) != int(payment["amount"] * 100) or provider_payment.get("currency") != "INR":
            raise AppError("Razorpay payment amount or currency does not match the membership plan.", 400, "payment_amount_mismatch")
        if provider_payment.get("status") != "captured":
            raise AppError("Payment is not captured yet. Membership coins will be credited after capture is confirmed.", 409, "payment_not_captured")
        conn.execute("UPDATE payments SET status='SUCCESS',provider_payment_id=?,updated_at=? WHERE id=?",
                     (razorpay_payment_id, iso_now(), payment_id))
        fresh = conn.execute("SELECT * FROM payments WHERE id=?", (payment_id,)).fetchone()
        membership = _activate_paid_membership(conn, fresh)
        conn.commit()
        return {"payment_status": "SUCCESS", "membership": membership}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def process_razorpay_webhook(raw_body: bytes, signature: str) -> dict:
    """Idempotently activate a membership after a verified payment.captured webhook."""
    from config import RAZORPAY_WEBHOOK_SECRET
    if not RAZORPAY_WEBHOOK_SECRET:
        raise AppError("Razorpay webhook secret is not configured.", 503)
    expected = hmac.new(RAZORPAY_WEBHOOK_SECRET.encode(), raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature or ""):
        raise AppError("Invalid Razorpay webhook signature.", 400, "invalid_webhook_signature")
    try:
        event_data = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise AppError("Invalid webhook payload.", 400)
    if event_data.get("event") != "payment.captured":
        return {"ok": True, "ignored": True, "event": event_data.get("event")}
    entity = (((event_data.get("payload") or {}).get("payment") or {}).get("entity") or {})
    provider_order_id = entity.get("order_id")
    provider_payment_id = entity.get("id")
    amount_paise = entity.get("amount")
    if not provider_order_id or not provider_payment_id:
        raise AppError("Webhook is missing payment identifiers.", 400)
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        payment = conn.execute("SELECT * FROM payments WHERE provider_order_id=? AND gateway='razorpay'", (provider_order_id,)).fetchone()
        if not payment:
            conn.commit()
            return {"ok": True, "ignored": True, "reason": "No matching HEASTY payment"}
        if int(amount_paise or -1) != int(payment["amount"] * 100) or entity.get("currency") != "INR":
            raise AppError("Webhook amount or currency does not match the membership payment.", 400, "payment_amount_mismatch")
        conn.execute("UPDATE payments SET status='SUCCESS',provider_payment_id=?,updated_at=? WHERE id=?",
                     (provider_payment_id, iso_now(), payment["id"]))
        fresh = conn.execute("SELECT * FROM payments WHERE id=?", (payment["id"],)).fetchone()
        membership = _activate_paid_membership(conn, fresh)
        conn.commit()
        return {"ok": True, "processed": True, "membership_id": membership["id"]}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def customer_dashboard(user_id: int) -> dict:
    conn = connect()
    try:
        wallet = get_wallet(conn, user_id, commit=False)
        memberships = conn.execute("""SELECT m.*,p.gateway,p.status AS payment_status,
            (SELECT COALESCE(SUM(remaining_coins),0) FROM coin_lots l WHERE l.membership_id=m.id AND l.expires_at>?) AS available_coins,
            (SELECT MIN(expires_at) FROM coin_lots l WHERE l.membership_id=m.id AND l.remaining_coins>0) AS coin_expiry
            FROM memberships m JOIN payments p ON p.id=m.payment_id WHERE m.user_id=? ORDER BY m.id DESC""",
            (iso_now(), user_id)).fetchall()
        orders = conn.execute("SELECT * FROM orders WHERE user_id=? ORDER BY created_at DESC LIMIT 20", (user_id,)).fetchall()
        notes = conn.execute("SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 15", (user_id,)).fetchall()
        conn.commit()
        return {"wallet": wallet, "memberships": [dict(r) for r in memberships],
                "orders": [_order_dict(r) for r in orders], "notifications": [dict(r) for r in notes]}
    finally:
        conn.close()


def customer_orders(user_id: int) -> list[dict]:
    conn = connect()
    try:
        rows = conn.execute("SELECT * FROM orders WHERE user_id=? ORDER BY created_at DESC", (user_id,)).fetchall()
        return [_order_dict(r) for r in rows]
    finally:
        conn.close()


def list_notifications(user_id: int) -> list[dict]:
    conn = connect()
    try:
        rows = conn.execute("SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 50", (user_id,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def mark_notification_read(user_id: int, notification_id: int | None = None) -> None:
    conn = connect()
    try:
        if notification_id:
            conn.execute("UPDATE notifications SET read_at=? WHERE id=? AND user_id=?", (iso_now(), notification_id, user_id))
        else:
            conn.execute("UPDATE notifications SET read_at=? WHERE user_id=? AND read_at IS NULL", (iso_now(), user_id))
        conn.commit()
    finally:
        conn.close()


def admin_overview() -> dict:
    conn = connect()
    try:
        expire_due_lots(conn)
        def scalar(sql): return int(conn.execute(sql).fetchone()[0] or 0)
        counts = {
            "pending_orders": scalar("SELECT COUNT(*) FROM orders WHERE status='PENDING'"),
            "preparing_orders": scalar("SELECT COUNT(*) FROM orders WHERE status='PREPARING'"),
            "ready_orders": scalar("SELECT COUNT(*) FROM orders WHERE status='READY'"),
            "served_today": conn.execute("SELECT COUNT(*) FROM orders WHERE status='SERVED' AND substr(served_at,1,10)=?", (now_ist().date().isoformat(),)).fetchone()[0],
            "customers": scalar("SELECT COUNT(*) FROM users WHERE role='customer' AND is_active=1"),
            "active_memberships": scalar("SELECT COUNT(*) FROM memberships WHERE status='ACTIVE'"),
            "coins_redeemed_total": scalar("SELECT COALESCE(SUM(CASE type WHEN 'REDEEM' THEN amount WHEN 'REFUND' THEN -amount ELSE 0 END),0) FROM coin_transactions"),
            "coins_expired_total": scalar("SELECT COALESCE(SUM(amount),0) FROM coin_transactions WHERE type='EXPIRE'"),
        }
        conn.commit()
        return counts
    finally:
        conn.close()


def admin_orders() -> list[dict]:
    conn = connect()
    try:
        # All open orders, plus only the ones closed today so the board stays short.
        today = now_ist().date().isoformat()
        rows = conn.execute("""SELECT * FROM orders WHERE status IN ('PENDING','PREPARING','READY')
            OR substr(COALESCE(served_at, declined_at),1,10)=?
            ORDER BY CASE status WHEN 'PENDING' THEN 0 WHEN 'PREPARING' THEN 1 WHEN 'READY' THEN 2 ELSE 3 END, created_at ASC""", (today,)).fetchall()
        return [_order_dict(r) for r in rows]
    finally:
        conn.close()


def admin_members(search: str = "") -> list[dict]:
    conn = connect()
    try:
        expire_due_lots(conn)
        conn.commit()
        query = """SELECT u.id AS user_id,u.name,u.phone,u.email,u.created_at AS customer_since,
            m.id AS membership_id,m.plan_name,m.amount,m.coins_granted,m.purchased_at,m.status,
            m.payment_id,p.gateway,p.status AS payment_status,
            (SELECT COALESCE(SUM(remaining_coins),0) FROM coin_lots l WHERE l.membership_id=m.id AND l.expires_at>?) AS available_coins,
            (SELECT COALESCE(SUM(CASE WHEN t.type='REDEEM' THEN t.amount WHEN t.type='REFUND' THEN -t.amount ELSE 0 END),0)
                FROM coin_transactions t JOIN coin_lots l ON l.id=t.coin_lot_id WHERE l.membership_id=m.id) AS redeemed_coins,
            (SELECT MIN(expires_at) FROM coin_lots l WHERE l.membership_id=m.id AND l.remaining_coins>0) AS coin_expiry
            FROM memberships m JOIN users u ON u.id=m.user_id JOIN payments p ON p.id=m.payment_id"""
        params = [iso_now()]
        if search.strip():
            needle = f"%{search.strip()}%"
            query += " WHERE u.name LIKE ? OR u.phone LIKE ? OR u.email LIKE ? OR m.plan_name LIKE ?"
            params.extend([needle, needle, needle, needle])
        query += " ORDER BY m.purchased_at DESC"
        return [dict(r) for r in conn.execute(query, params).fetchall()]
    finally:
        conn.close()


def admin_customers(search: str = "") -> list[dict]:
    conn = connect()
    try:
        expire_due_lots(conn)
        conn.commit()
        sql = """SELECT u.id,u.name,u.phone,u.email,u.created_at,u.whatsapp_opt_in,
          (SELECT COUNT(*) FROM orders o WHERE o.user_id=u.id) AS order_count,
          (SELECT COUNT(*) FROM memberships m WHERE m.user_id=u.id AND m.status='ACTIVE') AS membership_count,
          (SELECT COALESCE(SUM(l.remaining_coins),0) FROM coin_lots l WHERE l.user_id=u.id AND l.expires_at>?) AS coin_balance
          FROM users u WHERE u.role='customer'"""
        params: list[Any] = [iso_now()]
        if search.strip():
            needle = f"%{search.strip()}%"
            sql += " AND (u.name LIKE ? OR u.phone LIKE ? OR u.email LIKE ?)"
            params.extend([needle, needle, needle])
        sql += " ORDER BY u.created_at DESC"
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def send_whatsapp_campaign(audience: str, message: str) -> dict:
    audience = audience.upper()
    if audience not in ("ALL", "NORMAL", "MEMBERS"):
        raise AppError("Choose all customers, normal customers or members.")
    message = message.strip()
    if not message or len(message) > 900:
        raise AppError("Message must contain 1 to 900 characters.")
    conn = connect()
    try:
        member_filter = "EXISTS (SELECT 1 FROM memberships m WHERE m.user_id=u.id AND m.status='ACTIVE')"
        where = "u.role='customer' AND u.is_active=1 AND u.whatsapp_opt_in=1"
        if audience == "NORMAL":
            where += f" AND NOT {member_filter}"
        elif audience == "MEMBERS":
            where += f" AND {member_filter}"
        users = conn.execute(f"SELECT u.id,u.phone FROM users u WHERE {where}").fetchall()
        sent = 0
        failed = 0
        for user in users:
            phone = ''.join(ch for ch in user["phone"] if ch.isdigit())
            if len(phone) == 10:
                phone = "91" + phone
            status = "SIMULATED"
            mode = WHATSAPP_MODE
            if WHATSAPP_MODE == "cloud_api":
                if not WHATSAPP_ACCESS_TOKEN or not WHATSAPP_PHONE_NUMBER_ID:
                    status = "FAILED: WhatsApp Cloud API credentials missing"
                else:
                    payload = {"messaging_product": "whatsapp", "to": phone, "type": "template", "template": {
                        "name": WHATSAPP_TEMPLATE_NAME, "language": {"code": WHATSAPP_TEMPLATE_LANGUAGE},
                        "components": [{"type": "body", "parameters": [{"type": "text", "text": message}]}]}}
                    req = urllib.request.Request(
                        f"https://graph.facebook.com/{WHATSAPP_API_VERSION}/{WHATSAPP_PHONE_NUMBER_ID}/messages",
                        data=json.dumps(payload).encode(), method="POST")
                    req.add_header("Authorization", f"Bearer {WHATSAPP_ACCESS_TOKEN}")
                    req.add_header("Content-Type", "application/json")
                    try:
                        with urllib.request.urlopen(req, timeout=20) as response:
                            response.read()
                        status = "SENT"
                    except Exception as exc:
                        status = f"FAILED: {str(exc)[:150]}"
            conn.execute("INSERT INTO whatsapp_logs(user_id,audience,phone,message,status,mode,created_at) VALUES(?,?,?,?,?,?,?)",
                         (user["id"], audience, phone, message, status, mode, iso_now()))
            if status.startswith("FAILED"):
                failed += 1
            else:
                sent += 1
        conn.commit()
        return {"recipients": len(users), "sent_or_simulated": sent, "failed": failed, "mode": WHATSAPP_MODE,
                "note": "Only customers who opted in to WhatsApp updates are included."}
    finally:
        conn.close()


def whatsapp_logs() -> list[dict]:
    conn = connect()
    try:
        return [dict(r) for r in conn.execute("""SELECT w.*,u.name FROM whatsapp_logs w LEFT JOIN users u ON u.id=w.user_id
            ORDER BY w.id DESC LIMIT 100""").fetchall()]
    finally:
        conn.close()


def generate_qr_png(url: str, path) -> bool:
    try:
        import qrcode
        qr = qrcode.QRCode(version=3, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=4)
        qr.add_data(url)
        qr.make(fit=True)
        img = qr.make_image(fill_color="#15351f", back_color="#f8f4e9")
        img.save(path)
        return True
    except Exception:
        return False
