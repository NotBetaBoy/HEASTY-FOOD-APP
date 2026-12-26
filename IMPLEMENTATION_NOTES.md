# HEASTY Implementation Notes and Assumptions

This file distinguishes requirements provided for HEASTY from starter-build choices that still need the restaurant owner's confirmation.

## Requirements represented in the application

- Customer account registration uses full name, phone number, email address and password.
- Login accepts phone number or email address.
- Customer scans a restaurant QR code to access the responsive customer site.
- Menu is based on the supplied HEASTY menu image.
- Customer can select Dine-in or Takeaway; no table number is requested.
- Customer name is shown to the admin for food collection.
- Admin can accept or decline Pending orders.
- Acceptance starts a 20-minute preparation timer.
- Admin can mark an order Ready and then Served.
- Customer in-app notifications are created for order placement, acceptance, ready, serving, coin credit, redemption and expiry.
- Membership is optional and purchased online inside the interface.
- Initial live payment provider is Razorpay. A demo payment mode is included.
- Membership coin grants have a two-calendar-month validity from credit time.
- A customer can redeem coins once per Asia/Kolkata calendar day.
- Admin can view membership details and coin transaction history.
- WhatsApp campaign targeting distinguishes normal customers and members and excludes customers without opt-in consent.
- Light and dark themes are provided; layouts have mobile and desktop breakpoints.

## Starter assumptions (confirm before launch)

1. **Plan examples:** Silver costs ₹499 and grants 500 coins; Gold costs ₹999 and grants 1,200 coins. These are placeholders, not confirmed commercial terms.
2. **Coin conversion:** The starter value is 1 coin = ₹1.
3. **Redemption amount:** Coins must cover the full order total. Partial redemption is not enabled. If the restaurant prefers partial redemption, the checkout policy and accounting should be revised.
4. **Expiry:** “Two months” is implemented as two calendar months from the precise coin-credit timestamp, clamped to the target month's last day where needed.
5. **Daily redemption:** The day is based on Asia/Kolkata. A declined order restores the coins and frees the day's redemption limit.
6. **Membership lifetime:** No membership end date was specified. Membership records remain Active; coin batches expire after two months. Add plan-level membership duration only when confirmed.
7. **Order payment:** Food order payment is intentionally excluded. A coin-covered order can be placed without money payment; a standard order is recorded without an online payment record.
8. **Customer name:** The account name is the default collection name; the cart allows a customer to confirm/change the name for that order.
9. **Notifications:** Order and membership updates are in-app notifications/toasts. WhatsApp is used for opt-in campaigns. Automated WhatsApp transactional messages can be added after the approved templates and triggers are specified.
10. **WhatsApp chatbot:** The starter provides admin-initiated campaigns and basic member/normal segmentation. It is not a conversational AI chatbot with two-way natural-language replies yet.
11. **Phone/email verification:** Password login is implemented. OTP delivery requires an SMS or email provider and credentials, which were not supplied.
12. **Admin alert:** The admin receives a pop-up when the dashboard polls and detects a new Pending order. Polling runs every 12 seconds while the admin page is open; push notifications and background alerts when the dashboard is closed require a service worker/push infrastructure.
13. **Menu nutrition values:** Not shown in the app because the supplied menu says nutritional values are appropriate, not accurate.

## Integrations

- **Razorpay:** Server-created order, client Standard Checkout, server-side signature validation, provider-side captured-status confirmation, plus a signed `payment.captured` webhook. A real test payment needs Razorpay test credentials and dashboard configuration.
- **WhatsApp Cloud API:** Template messages via the Meta Graph API. The template must be approved and match the one-body-variable structure used by this build. Real delivery needs Meta credentials and explicit recipient consent.
- **QR:** A QR is generated for `HEASTY_PUBLIC_URL`. The default localhost QR is only useful on the same device.

## Not production-certified

The app is a local working starter. Before public release, add deployment-specific security and operational controls including HTTPS, password-reset flow, OTP if required, request rate limits, admin account management, robust audit exports, backups, privacy and retention controls, monitoring, and formal payment/WhatsApp live testing.
