# HEASTY — Smart Restaurant Ordering & Membership App

A responsive customer ordering site and restaurant admin dashboard built around the supplied **HEASTY — Healthy & Tasty** branding and 25-item menu.

## What is included

### Customer application
- Customer registration with name, phone number, email, password, and optional WhatsApp marketing consent.
- Login using either registered phone number or email address.
- Full HEASTY menu with category filters, search, availability labels, cart quantities, and INR prices.
- Dine-in or takeaway selection. No table number is requested; the customer name is shown to the restaurant team.
- Food order placement without an online food-order payment gateway.
- Order history and status notifications.
- Silver and Gold example membership plans with checkout.
- Coin wallet, expiry batches, redemption history, and customer notifications.
- Light and dark themes, stored in the browser.

### Restaurant admin
- Admin-only login and dashboard.
- Incoming order pop-up with Accept / Decline actions.
- Preparing queue with a server-calculated 20-minute deadline and live countdown display.
- Ready and Served actions.
- Registered customer directory.
- Membership register, balances, and coin transaction ledger.
- Menu item availability toggles.
- WhatsApp campaign composer with normal-customer/member segmentation and opt-in filtering.
- Restaurant QR code download.

### Business rules in this starter build
- The admin's Accept action starts the 20-minute preparation clock.
- The customer is identified for collection by name; every order also has a unique order ID.
- Order states: Pending → Preparing → Ready → Served, or Declined.
- A membership purchase credits coins only after a confirmed successful payment.
- Coin batches expire **two calendar months after their credit timestamp**. Unused coins are automatically expired when the wallet is next accessed.
- A customer can redeem coins once per Asia/Kolkata calendar day. A declined order restores coins and releases that day's redemption slot.
- Coins are redeemed in earliest-expiry-first order.
- The starter configuration uses **1 coin = ₹1** and requires enough coins to cover the **entire order**. This is an explicit starter assumption because the final coin conversion and partial-redemption policy have not yet been confirmed.
- Membership plan pricing/coin allocations (Silver ₹499 / 500 coins; Gold ₹999 / 1,200 coins) are examples and must be confirmed before launch.
- Membership itself remains Active until an admin-side deactivation/expiry rule is specified; the **coins**, not the membership record, have the two-month expiry rule in this build.

## Run locally

Requirements: Python 3.10 or newer.

### Windows

1. Extract the ZIP.
2. Open the extracted `HEASTY_Restaurant_App` folder.
3. Double-click `run.bat`, or open PowerShell in that folder and run:

```powershell
python server.py
```

The core application uses only the Python standard library. Install the optional QR/test tools only when needed:

```powershell
python -m pip install -r requirements-dev.txt
```

4. Open `http://localhost:8000` in a browser.

### macOS / Linux

```bash
cd HEASTY_Restaurant_App
python3 server.py
```

Install optional QR/test tools with `python3 -m pip install -r requirements-dev.txt`.

The app uses SQLite and creates `heasty.sqlite3` in the project folder on first run. The server prints its local URL and seeded admin login.

## Demo credentials

- **Admin email:** `admin@heasty.in`
- **Admin password:** `HeastyAdmin#2026`

These are for testing on your own computer. Change the password before any shared or public deployment:

```bash
python server.py --set-admin-password
```

The server refuses to start on a non-local address while a documented default password is still in use. For repeatable local testing, use a fresh database file or delete `heasty.sqlite3` while the server is stopped.

Customers can register from the site. The login field accepts either phone number or email address.

## Payment integration

The default is **demo mode**. Because it credits coins without taking money, it works only when both `HEASTY_HOST` and `HEASTY_PUBLIC_URL` point to this computer. To show the demo on another machine, set `HEASTY_ALLOW_DEMO_PAYMENTS=1`, and never do that on a real restaurant site.

The demo checkout has a “Simulate successful payment” action. It does not charge a card, UPI ID, or bank account; it only exercises the membership activation and coin-credit workflow.

The included live gateway adapter is **Razorpay Standard Checkout**. To configure it:

1. Create/activate a Razorpay merchant account and obtain test keys first.
2. Copy `.env.example` to `.env`.
3. Set `PAYMENT_MODE=razorpay`, `RAZORPAY_KEY_ID`, and `RAZORPAY_KEY_SECRET`.
4. Start the server again. The secret remains on the server; it is not sent to the browser.
5. Configure the Razorpay webhook URL as `https://YOUR-DOMAIN/api/webhooks/razorpay`, subscribe to `payment.captured`, and set `RAZORPAY_WEBHOOK_SECRET` to the webhook secret from the dashboard.
6. Test successful, failed, interrupted and duplicate webhook deliveries using Razorpay Test Mode before enabling live keys.

The implementation creates each payment order server-side, verifies the checkout signature server-side, confirms the provider-side payment is captured, and supports an idempotent signed `payment.captured` webhook. This follows Razorpay's current [Standard Checkout integration steps](https://razorpay.com/docs/payments/payment-gateway/web-integration/standard/integration-steps). Live payment acceptance cannot be tested without merchant credentials and a configured webhook.

PhonePe is not wired into this initial code build. Razorpay is the selected live-gateway option; the payment adapter can be replaced with PhonePe if that provider is selected later.

## WhatsApp integration

The default is **demo mode**. Campaigns are written to the WhatsApp log as `SIMULATED`; no real WhatsApp message is sent.

To configure Meta WhatsApp Cloud API:

1. Set up a Meta business app, WhatsApp Business Account and a registered sending number.
2. Create and get approval for a WhatsApp template named by `WHATSAPP_TEMPLATE_NAME` (default `heasty_update`) with one body text placeholder.
3. Set `WHATSAPP_MODE=cloud_api`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_TEMPLATE_NAME`, and `WHATSAPP_TEMPLATE_LANGUAGE` in `.env`.
4. Use a supported Graph API version. The starter default is `v27.0`.
5. Obtain customer consent before sending promotional WhatsApp messages. The app only targets customers who ticked the WhatsApp opt-in box at registration.

The current send adapter posts template messages to the Meta Graph API `/messages` endpoint. See the official [WhatsApp Business Platform documentation](https://developers.facebook.com/docs/whatsapp/cloud-api/) and [Graph API template reference](https://developers.facebook.com/docs/graph-api/reference/whats-app-business-account/message_templates/). Template approval, token permissions, account quality, messaging limits and Meta charges are outside the local demo and must be configured in the Meta account.

## QR code

The included QR code points to `http://localhost:8000`, suitable only for testing on the same device. To use a printed QR code, deploy the app over HTTPS, set `HEASTY_PUBLIC_URL=https://your-domain` in `.env`, restart the server so it regenerates `static/assets/restaurant-qr.png`, then download it from the admin overview. A phone cannot scan a `localhost` URL on another device.

## Dish photos

Put a square or landscape JPG in `static/assets/dishes/` named after the item id in `data/menu.json` (for example `filter-coffee.jpg`), then reload the page. The included photos were cut from the supplied menu images and are small; replace them with real photographs when you can. Hot drinks and some breads have no photo yet.

## Run tests

```bash
python -m pip install -r requirements-dev.txt
pytest -q
```

Tests cover authentication, menu loading, demo membership payment, idempotent crediting, normal order lifecycle, the 20-minute deadline, coin redemption, daily redemption limit, decline refunds, coin expiry, admin permissions, menu availability, WhatsApp consent and segmentation, Razorpay signature/capture verification, webhook idempotency, static assets and food-payment separation. See `TEST_REPORT.md` for results and environment limitations.

## Important production checklist

This is a working local starter application, not a production-hosted deployment. Before using real customers:
- Change the default admin password and use HTTPS.
- Configure a persistent database and scheduled backups.
- Configure live Razorpay keys, webhook secret and payment capture settings.
- Configure a verified WhatsApp Business Platform account, approved templates and explicit consent records.
- Add an email/SMS OTP provider if phone/email verification is required.
- Add admin password reset, role/user lifecycle controls, rate limiting, audit exports and monitoring.
- Confirm membership pricing, coin value, partial-redemption rule, refund policy and membership duration with the restaurant.
- Review applicable privacy, data retention, tax and consumer requirements.

## Project structure

```text
HEASTY_Restaurant_App/
├── server.py                 # HTTP server and JSON API
├── services.py               # Business rules / payment / WhatsApp adapters
├── db.py                     # SQLite schema, sessions and password hashing
├── config.py                 # Environment configuration and example plans
├── data/menu.json            # 25 menu items transcribed from supplied menu
├── static/
│   ├── index.html            # Responsive app shell
│   ├── styles.css            # Light/dark themes and responsive layouts
│   ├── app.js                # Customer + admin UI logic
│   └── assets/               # HEASTY logo, menu imagery and QR code
├── tests/test_api.py         # API integration tests
├── CUSTOMER_GUIDE.md
├── ADMIN_GUIDE.md
└── IMPLEMENTATION_NOTES.md
```
