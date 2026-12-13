# EasyStock

A simple stock and cashbox app for small shops in Kenya. The cashier enters opening stock and any new stock; EasyStock works out sales, tracks expenses and customer debts, and shows whether the till is short or in excess. It is web based and also runs as an Android app.

No POS computer, no thermal printer, no training.

- App: https://app.easystock.co.ke
- Website: https://easystock.co.ke (separate repository)
- Support: WhatsApp / call 0105 56 55 32

## What it does

| Area | What you get |
| --- | --- |
| Stock take | Opening stock and additions per product, per day. Sales are worked out from the stock counts. |
| Inventory | Product categories, price list (buying and selling price), purchases, stock adjustment. |
| Customer debts | Customers, bills, part payments (cash or M-Pesa), balances. |
| Loyalty points | Cards, points and redemptions. |
| Expenses | Daily expenses that feed the dashboard, cashbox and reports. |
| Cashbox | Expected amount vs cash and M-Pesa received. Shows short or excess, with a monthly trend. |
| Dashboard | Sales, expenses, net profit, stock value, purchases and unpaid debts for any date, with charts. |
| Reports | Sales, purchases, stock, expenses, customer debts, profit and loss, statement of account (PDF export). |
| Users and shops | Companies, shops, users and roles. |

### User roles

| Role | Access |
| --- | --- |
| Admin | Everything. Can switch between shops. |
| Supervisor | Stock, inventory, customer bills and expenses. Can switch between shops. |
| Sales | Stock, inventory, customer bills and expenses for one shop. |
| Director | Reports only. Can switch between shops. |

## How the numbers work

- **Sales** are not entered item by item. For each product and day: `sold = opening + additions - next day's opening`, and `sales = sold x selling price`.
- **Daily stock rows** are created by `daily_stock_loader.py`. Each new day starts with `opening = yesterday's opening + yesterday's additions`, and the cashier overwrites it with the real count. The loader runs when a user logs in, and can also be run on its own (`python daily_stock_loader.py`).
- **Cashbox** expected amount = sales + debts paid - new debts - expenses - points redeemed. Difference = money received - expected amount.
- **Statement of account** money in = sales + debts paid. Money out = purchases + expenses + new debts.

## Tech stack

- Python 3.13, Flask, Jinja templates
- Flask-Login and Flask-JWT-Extended (cookie tokens)
- PostgreSQL (psycopg2). The `stock` table is partitioned by month.
- Bootstrap 4 admin template plus a custom theme (`static/css/easystock-theme.css`)
- ReportLab for the statement PDF
- Deployed on Vercel. A Dockerfile is included.
- Android app is a Median.co wrapper around the web app (see below).

## Project structure

```
app.py                      Flask app and all routes
daily_stock_loader.py       Creates each day's stock rows
db_schema.sql               Table definitions
db_data.sql                 Seed data (packages, roles, shop types, payment modes)
utils/                      One class per page or feature
  customers/  inventory/  reports/  settings/  stock/
  db.py                     Database connection
  entities.py               Plain data classes
templates/                  Jinja templates
static/                     CSS, JS, images, Android APK (static/bundles/)
vercel.json                 Vercel routing
Dockerfile                  Container image
```

## Run it locally

1. Create a PostgreSQL database.
2. Load the schema and seed data:
   ```
   psql "$DATABASE_URL" -f db_schema.sql
   psql "$DATABASE_URL" -f db_data.sql
   ```
   > **Warning:** `db_schema.sql` starts each table with `DROP TABLE IF EXISTS`. Only run it on a new, empty database. Never run it against production.
3. Create a `.env` file (see the table below).
4. Install and run:
   ```
   python -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   python app.py
   ```
   The app listens on `APP_PORT` (default 5000).

### Environment variables

| Name | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection string |
| `SECRET_KEY` | Flask session secret |
| `JWT_SECRET_KEY` | JWT secret (falls back to `SECRET_KEY`) |
| `PAYSTACK_SECRET_KEY` | Used by `utils/paystack.py` |
| `IS_DEBUG` | `True` or `1` to run with the Flask debugger |
| `APP_PORT` | Port when running `python app.py` (default 5000) |

## Deploy

**Vercel:** `vercel.json` sends every request to `app.py`. Add the environment variables in the Vercel project settings, and point `app.easystock.co.ke` at the project.

**Docker:** the Dockerfile builds a Python 3.13 image with the Africa/Nairobi time zone. Time-based logic in the code uses `Africa/Nairobi`.

## Android app

The Android app is built with Median.co and loads the web app. The APK is served from `/download/android` (file: `static/bundles/EasyStock.apk`), and `/share-android-app` shows a QR code for it. Median uses a self-contained `offline.html` page when the phone has no connection.

When you publish a new APK, replace `static/bundles/EasyStock.apk`.

## Look and feel

All styling beyond the base admin template is in `static/css/easystock-theme.css`, loaded last from `templates/css.html`. Static files are cached for a year (see `SEND_FILE_MAX_AGE_DEFAULT` in `app.py`), so **change the `?v=` number on that stylesheet link whenever you edit the CSS**, otherwise phones keep the old file.

## Ideas for version 3

These are ideas, not commitments:

- Keep the product list and the last stock counts on the phone, so the stock take page opens instantly and only changes go to the server.
- Queue entries made while the connection drops and send them when it returns.
- Fewer database round trips per page (batch queries, cache static lists such as products and categories).

## Licence

Apache License 2.0. See `LICENSE`.
