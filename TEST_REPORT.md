# HEASTY Test Report

**Mode:** local SQLite, demo payment, demo WhatsApp

## Automated API tests

`pytest -q`: 22 tests (13 original, 9 new in `tests/test_hardening.py`).

## Browser journey (Chromium)

Customer and admin used side by side: menu, cart, registration from the cart, double-tap on Place order, new-order pop-up, accept, ready, served, decline with coin return, demo membership, sold-out item in cart, admin screens, logout. Page widths 320 to 1280 px; light and dark themes.

## Not tested

- Real phones, Safari and Firefox.
- Real Razorpay payments and real WhatsApp delivery (no merchant or Meta credentials).
- The beep on a real speaker.
- Online fonts (blocked in the test environment).
