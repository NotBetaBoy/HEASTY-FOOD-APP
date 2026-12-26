"""Central configuration for the HEASTY demo application."""
import os
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent

# Small .env loader keeps setup dependency-free. Existing process variables win.
def _load_env_file():
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value

_load_env_file()
DB_PATH = Path(os.getenv("HEASTY_DB_PATH", ROOT / "heasty.sqlite3"))
HOST = os.getenv("HEASTY_HOST", "127.0.0.1")
PORT = int(os.getenv("HEASTY_PORT", "8000"))
PUBLIC_URL = os.getenv("HEASTY_PUBLIC_URL", f"http://localhost:{PORT}").rstrip("/")
SESSION_HOURS = int(os.getenv("SESSION_HOURS", "72"))
DEFAULT_ADMIN_PASSWORD = "HeastyAdmin#2026"
# Passwords printed in the shipped docs; never acceptable on a public server.
WEAK_ADMIN_PASSWORDS = (DEFAULT_ADMIN_PASSWORD, "ChangeThisAdminPassword!")
ADMIN_NAME = os.getenv("HEASTY_ADMIN_NAME", "HEASTY Admin")
ADMIN_EMAIL = os.getenv("HEASTY_ADMIN_EMAIL", "admin@heasty.in").lower()
ADMIN_PHONE = os.getenv("HEASTY_ADMIN_PHONE", "9999999999")
ADMIN_PASSWORD = os.getenv("HEASTY_ADMIN_PASSWORD", DEFAULT_ADMIN_PASSWORD)

LOGIN_MAX_FAILURES = 5
LOGIN_LOCK_SECONDS = 15 * 60


def is_local_only():
    """True only when both the listening address and the public URL are this computer."""
    local = ("127.0.0.1", "localhost", "::1")
    return HOST in local and urlparse(PUBLIC_URL).hostname in local


def demo_payments_allowed():
    """Simulated payments hand out free coins, so they are blocked on non-local servers."""
    return is_local_only() or os.getenv("HEASTY_ALLOW_DEMO_PAYMENTS") == "1"


# Example plans only. Confirm final pricing/coin allocations with the restaurant.
MEMBERSHIP_PLANS = [
    {"id": "silver", "name": "Silver", "price": 499, "coins": 500, "description": "A simple start to HEASTY rewards", "popular": False},
    {"id": "gold", "name": "Gold", "price": 999, "coins": 1200, "description": "More rewards for regular visits", "popular": True},
]
COIN_VALUE_INR = 1  # Demo business rule: 1 coin = ₹1; adjust after confirmation.
COIN_VALIDITY_MONTHS = 2
ORDER_PREPARATION_MINUTES = 20
PAYMENT_MODE = os.getenv("PAYMENT_MODE", "demo").lower()  # demo | razorpay
RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID", "")
RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET", "")
RAZORPAY_WEBHOOK_SECRET = os.getenv("RAZORPAY_WEBHOOK_SECRET", "")
WHATSAPP_MODE = os.getenv("WHATSAPP_MODE", "demo").lower()  # demo | cloud_api
WHATSAPP_ACCESS_TOKEN = os.getenv("WHATSAPP_ACCESS_TOKEN", "")
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
WHATSAPP_API_VERSION = os.getenv("WHATSAPP_API_VERSION", "v27.0")
WHATSAPP_TEMPLATE_LANGUAGE = os.getenv("WHATSAPP_TEMPLATE_LANGUAGE", "en_US")
WHATSAPP_TEMPLATE_NAME = os.getenv("WHATSAPP_TEMPLATE_NAME", "heasty_update")
