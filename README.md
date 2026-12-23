# EasyStock

A simple stock and cashbox app for small shops in Kenya. The cashier enters opening stock and any new stock; EasyStock works out sales, tracks expenses and customer debts, and shows whether the till is short or in excess. It is web based and also runs as an Android app.

No POS computer, no thermal printer, no training.

## Links

| | |
| --- | --- |
| Web app (laptop, PC, iOS) | https://app.easystock.co.ke |
| Android app | [Google Play](https://play.google.com/store/apps/details?id=co.median.android.zejpmj) |
| Website | https://easystock.co.ke (separate repository) |
| Agents portal (referrals) | https://agents.easystock.co.ke (separate repository) |
| User guide / app walkthrough | [YouTube](https://youtu.be/21iwK5S2hV0) |
| Support | WhatsApp / call 0105 56 55 32 |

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
| AI Insights | A panel at the top of every report that flags what needs attention: fast and stale products, reorder alerts, profit leaks, big and old debtors, comparisons with previous periods. See [AI Insights](#ai-insights). |
| Licence renewal | Clients renew their own licence from the Packages page, paying by M-Pesa STK push through StackHero. See [Licence renewal](#licence-renewal-and-whatsapp-notifications). |
| WhatsApp notifications | Admins and referring agents are notified on WhatsApp when a licence is renewed. |
| Agents and referrals | Agents refer shops through the [agents portal](https://agents.easystock.co.ke). Referral codes are entered at signup. Agent commissions and payouts are handled in the agents project, not in this repo. |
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
- **Daily stock rows** are created by `daily_stock_loader.py`. Each new day starts with `opening = yesterday's opening + yesterday's additions`, and the cashier overwrites it with the real count. A GitHub Action runs the loader for all shops every day at midnight Nairobi time. If that run fails, the system refreshes the stock when a user opens **Stock > Stock take**. It can also be run on its own (`python daily_stock_loader.py`). See [Scheduled jobs](#scheduled-jobs-github-actions).
- **Cashbox** expected amount = sales + debts paid - new debts - expenses - points redeemed. Difference = money received - expected amount.
- **Statement of account** money in = sales + debts paid. Money out = purchases + expenses + new debts.

## AI Insights

Every report has an "AI INSIGHTS" panel above the table. It reads the same data as the report and points out what the owner should look at, so they don't have to dig through rows.

| Report | What the panel tells you |
| --- | --- |
| Sales | Total vs the usual for the same weekday (last 4 weeks). Products selling much faster or slower than usual. |
| Stock | Reorder alerts: products that will run out in about 3 days at their last 7 days' pace, with a suggested quantity to cover a week. Stale products that have not moved in 7 days. Stock count checks (closing stock higher than opening + additions). |
| Customer debts | Total owed, biggest debtors and their share, how old the debt is (0-30, 31-60, 61-90, 90+ days), oldest unpaid bill, collection rate (cash vs M-Pesa). |
| Purchases | Spend vs the usual purchase day. Price changes since the last purchase and the extra cost. Items sold below cost or on thin margins (under 10%). Top categories and items. |
| Expenses | Total and daily average vs the previous period. Groups free-text expense names into categories (e.g. KPLC and tokens become electricity). What grew, high expense days, unusually large entries, possible duplicates, unclear names such as "misc". |
| Profit and loss | Net profit or loss, gross and net margin, expenses as a share of sales, comparison with the previous period, margin drop warning, loss-making days, best and weakest day, expense spikes, strongest and weakest weekday. |
| Statement of account | Balance vs the previous period, where money out went, credit given vs collected, whether debts are growing, restocking vs sales, days that drained cash. |

How it works:

- Each report has its own module in `utils/reports/`: `sales_insights.py`, `stock_insights.py`, `bills_insights.py`, `purchases_insights.py`, `profit_insights.py`, `expenses_insights.py` and `statement_insights.py`.
- A module takes the rows the report already fetched (plus one extra query for history or the previous period where needed) and returns a dictionary. The template turns it into the panel.
- It is plain statistics. No external AI service is called and no extra environment variables are needed.
- Insights are wrapped in `try/except`, so a problem in an insight hides the panel and never breaks the report.
- Thresholds (for example 3 days left, 7 days not moving, 60 days overdue, 2x average expense) are constants or arguments in those modules.
- Sales come from stock movement, so a miscount or missing stock shows up as a sale. Panels are worded with that in mind.
- Comparisons need history. New shops see more insights as they record more days.

## Licence renewal and WhatsApp notifications

Licence renewal is automated from the **Packages** page:

1. The client clicks the package name.
2. A popup asks for their M-Pesa number.
3. They receive an M-Pesa STK push on their phone.
4. When payment is confirmed, the licence is renewed automatically.

**Payments (StackHero):** STK pushes are sent through [StackHero](https://www.stackhero.io), a third-party payment service, so the money settles directly into the company bank account. The integration is in `utils/stack_hero.py` and is configured with the `STACKHERO_` variables below: the company's StackHero account ID and secret key, the StackHero base URL, and a callback URL (`STACKHERO_CALLBACK_URL`) that StackHero uses to confirm payments. StackHero is paid for with transaction tokens, and each transaction costs 4 tokens, so keep the token balance topped up.

**WhatsApp:** on renewal, notifications go to the shop's admins and to the referring agent (if any). Messages are sent through [WAHA](https://waha.devlike.pro) (WhatsApp HTTP API) by `utils/waha.py`, configured with the `WAHA_` variables below.

**Agent payouts** are not handled here. They live in the agents project (https://agents.easystock.co.ke, separate repository), which shares the database with this app.

## Scheduled jobs (GitHub Actions)

Two GitHub Actions run every day (see `.github/workflows/`):

| Job | What it does |
| --- | --- |
| Daily stock loader | Runs `daily_stock_loader.py` at midnight Nairobi time and creates the day's stock rows for all shops. If a run fails, nothing is lost: opening **Stock > Stock take** makes the system refresh the stock for that shop. |
| Demo stock loader | Fills the demo shops with mock stock and expenses (`demo_data.py`), so agents always have realistic data to show prospective clients. |

## Tech stack

- Python 3.13, Flask, Jinja templates
- Flask-Login and Flask-JWT-Extended (cookie tokens)
- PostgreSQL (psycopg2). The `stock` table is partitioned by month.
- Bootstrap 4 admin template plus a custom theme (`static/css/easystock-theme.css`)
- ReportLab for the statement PDF
- StackHero for M-Pesa STK push (licence renewal)
- WAHA for WhatsApp notifications
- GitHub Actions for scheduled jobs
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
  reports/*_insights.py     AI Insights for each report
  stack_hero.py             StackHero client (M-Pesa STK push)
  waha.py                   WAHA client (WhatsApp notifications)
  db.py                     Database connection
  entities.py               Plain data classes
templates/                  Jinja templates
static/                     CSS, JS, images
.github/workflows/          Scheduled jobs (daily stock loader, demo stock loader)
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
| `IS_DEBUG` | `True` or `1` to run with the Flask debugger |
| `DATABASE_URL` | PostgreSQL connection string |
| `SECRET_KEY` | Flask session secret |
| `JWT_SECRET_KEY` | JWT secret (falls back to `SECRET_KEY`) |
| `STACKHERO_BASE_URL` | Base URL of the StackHero API |
| `STACKHERO_CALLBACK_URL` | URL StackHero calls back to confirm payments |
| `STACKHERO_ACCOUNT_ID` | Company StackHero account ID |
| `STACKHERO_SECRET_KEY` | StackHero secret key. Keep it private. |
| `WAHA_HOST` | Base URL of the WAHA server used to send WhatsApp notifications |
| `WAHA_API_KEY` | API key for the WAHA server |
| `WAHA_SESSION` | WAHA session name (falls back to `easyatock`) |
| `HTTP_TIMEOUT_SEC` | Timeout in seconds for WAHA requests (default 30) |

## Deploy

**Vercel:** `vercel.json` sends every request to `app.py`. Add the environment variables in the Vercel project settings, and point `app.easystock.co.ke` at the project.

**Docker:** the Dockerfile builds a Python 3.13 image with the Africa/Nairobi time zone. Time-based logic in the code uses `Africa/Nairobi`.

## Android app

The Android app is on [Google Play](https://play.google.com/store/apps/details?id=co.median.android.zejpmj). It is built with Median.co and loads the web app. Median uses a self-contained `offline.html` page when the phone has no connection.

iOS, laptop and PC users use the web app at https://app.easystock.co.ke.

For a walkthrough of the app, watch the [user guide on YouTube](https://youtu.be/21iwK5S2hV0).

## Look and feel

All styling beyond the base admin template is in `static/css/easystock-theme.css`, loaded last from `templates/css.html`. Static files are cached for a year (see `SEND_FILE_MAX_AGE_DEFAULT` in `app.py`), so **change the `?v=` number on that stylesheet link whenever you edit the CSS**, otherwise phones keep the old file.

## Ideas for version 4

These are ideas, not commitments:

- Keep the product list and the last stock counts on the phone, so the stock take page opens instantly and only changes go to the server.
- Queue entries made while the connection drops and send them when it returns.
- Fewer database round trips per page (batch queries, cache static lists such as products and categories).
- Short plain-language summaries (English or Swahili) written by an LLM from the AI Insights data, and a daily WhatsApp briefing for owners.
- Suggest earlier expense names as the user types, so names stay consistent and expense insights get more accurate.

## Licence

Apache License 2.0. See `LICENSE`.