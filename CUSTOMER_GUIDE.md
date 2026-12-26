# HEASTY Customer User Guide

## 1. Open HEASTY

1. Scan the restaurant's QR code.
2. The HEASTY ordering page opens in your phone browser.
3. Create an account or log in. You need an account to place an order or purchase a membership.

## 2. Create an account

Enter your full name, mobile number, email address and a password of at least eight characters. The WhatsApp offers checkbox is optional. Leave it unticked if you do not want promotional WhatsApp messages.

The current starter build does not send an SMS/email OTP. Phone and email are account identifiers; password-based login is available.

## 3. Browse the menu

1. Open **Menu**.
2. Select a category such as Cold Beverages, Hot Beverages, Wraps, Breads, Oatmeal, Boiled Eggs or Healthy Cheats.
3. Search for a food item, or use the category chips.
4. Press the plus button to add an item to your cart. Use the cart controls to adjust quantities.

Prices are shown in Indian rupees. Nutrition values are not displayed because the supplied menu labels them approximate rather than accurate.

## 4. Place a food order

1. Open **Cart**.
2. Confirm the name that the restaurant team should call. It defaults to your registered name.
3. Select **Dine-in** or **Takeaway**. A table number is not required.
4. Add a short preparation note if needed.
5. You may select **Redeem coins** only when you have enough unexpired coins to cover the full order and have not redeemed coins earlier that day.
6. Press **Place order**.

If you are not logged in, use **Log in to order** in the cart; the cart opens again afterwards. No online payment is collected for a food order in this version. Pay at the counter unless the order shows **Paid with coins**. If you do not redeem coins, the order is sent without a food-payment transaction.

## 5. Follow your order

Open **My Orders** to view the status:

- **Pending:** The restaurant has received the order and must accept or decline it.
- **Preparing:** The restaurant accepted the order. The 20-minute preparation target starts at acceptance.
- **Ready to collect:** The admin has marked the food ready. Listen for your name.
- **Served:** The admin has marked the food handed over to you.
- **Declined:** The restaurant did not accept the order. If coins were used, they are restored where the original coin batch remains valid.

HEASTY notifications appear as in-app pop-ups while you are using the site and are also saved in your account notification list.

## 6. Purchase a membership

1. Open **Membership**.
2. Choose a plan (Silver and Gold are example plans in this starter build).
3. Press **Purchase membership**.
4. In demo mode, press **Simulate successful payment**. This does not charge money.
5. In live mode, complete the Razorpay checkout. Coins are credited only after server-side payment verification confirms capture.

## 7. Redeem virtual coins

- The starter setting is **1 coin = ₹1**.
- You must have enough unexpired coins to cover the complete food order. Partial coin redemption is not enabled in this version.
- A customer may redeem coins once per Asia/Kolkata calendar day.
- A regular food order without coin redemption can still be placed on the same day.
- Coins expire two calendar months after the batch was credited.
- The wallet uses coins with the earliest expiry first.
- If an order is declined after coins were redeemed, the app restores the coins and releases that day's redemption slot. The original coin expiry date is retained.

Open **My Wallet** to see coin batches, expiry dates, transaction history, membership records and notifications.

## 8. Light and dark mode

Use the moon/sun icon in the top bar to switch themes. The choice is saved in the browser on that device.

## 9. WhatsApp messages

At registration you can choose to receive HEASTY WhatsApp offers and updates. Promotional campaigns are only sent to customers who opted in. You can ask the restaurant to update your consent preference. In the included demo setup, messages are simulated and no WhatsApp message is sent.
