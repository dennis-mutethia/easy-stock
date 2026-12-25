import hashlib
import json
import pytz

from datetime import datetime, timedelta
from flask import render_template, request
from flask_login import current_user

from utils.helper import Helper
from utils.dashboard_insights import DashboardInsights


class Dashboard():
    def __init__(self, db):
        self.db = db

    def _stable_color(self, text):
        """Generate a stable RGB color from a string."""
        h = hashlib.md5(text.encode()).hexdigest()

        r = int(h[0:2], 16)
        g = int(h[2:4], 16)
        b = int(h[4:6], 16)

        r, g, b = max(r, 80), max(g, 80), max(b, 80)

        return f"'rgb({r},{g},{b})'"

    def fetch_all(self, report_date):
        """
        Fetch dashboard sales, purchases, product sales,
        weekly performance and debt summaries in one query.

        Stock and expenses are restricted to the required
        reporting period instead of scanning all history.
        """

        self.db.ensure_connection()

        query = """
        WITH all_stock AS (
            SELECT
                stock_date,
                product_id,

                CASE
                    WHEN opening = 'Nan' THEN 0
                    ELSE opening
                END AS opening,

                CASE
                    WHEN additions = 'Nan' THEN 0
                    ELSE additions
                END AS additions,

                purchase_price,
                selling_price

            FROM stock

            WHERE shop_id = %s
              AND stock_date >= %s::date - INTERVAL '7 days'
              AND stock_date < %s::date + INTERVAL '2 days'
        ),

        -- Daily sales per product.
        sales AS (
            SELECT
                t.stock_date,
                t.product_id,
                t.purchase_price,
                t.selling_price,
                t.additions,
                t.opening,

                (t.opening + t.additions - n.opening) AS sold

            FROM all_stock t

            INNER JOIN all_stock n
                ON n.product_id = t.product_id
               AND n.stock_date = t.stock_date + INTERVAL '1 day'
        ),

        -- Selected report date totals.
        today_totals AS (
            SELECT
                SUM(sold * selling_price) AS total_sales,
                SUM(sold * purchase_price) AS total_cost,
                SUM(additions * purchase_price) AS total_purchases

            FROM sales

            WHERE stock_date = %s::date
        ),

        -- Product sales for the selected report date.
        item_sales AS (
            SELECT
                p.name AS item_name,
                s.sold

            FROM sales s

            INNER JOIN products p
                ON p.id = s.product_id

            WHERE s.stock_date = %s::date
              AND s.sold > 0
        ),

        -- Weekly performance.
        weekly_totals AS (
            SELECT
                stock_date AS report_date,

                SUM(additions * purchase_price) AS purchases,

                SUM(
                    (opening + additions) * selling_price
                ) AS stocks,

                SUM(sold * selling_price) AS sales

            FROM sales

            WHERE stock_date >= %s::date - INTERVAL '7 days'
              AND stock_date <= %s::date

            GROUP BY stock_date
        ),

        -- Expenses restricted to the weekly reporting period.
        weekly_exp AS (
            SELECT
                date,
                SUM(amount) AS expenses

            FROM expenses

            WHERE shop_id = %s
              AND date >= %s::date - INTERVAL '7 days'
              AND date <= %s::date

            GROUP BY date
        ),

        weekly AS (
            SELECT
                w.report_date,

                COALESCE(w.purchases, 0) AS purchases,
                w.stocks,
                COALESCE(w.sales, 0) AS sales,
                COALESCE(e.expenses, 0) AS expenses

            FROM weekly_totals w

            LEFT JOIN weekly_exp e
                ON e.date = w.report_date
        ),

        -- Keep cumulative debt calculation unchanged.
        debts AS (
            SELECT
                SUM(total - paid) AS unpaid_debts,
                SUM(paid) AS paid_debts

            FROM bills

            WHERE shop_id = %s
              AND total != 'Nan'
              AND created_at < (%s::date + INTERVAL '1 day')
        )
        
        -- Return all result sets tagged by type.
        SELECT
            'today'::TEXT AS result_type,
            total_sales::NUMERIC AS value1,
            total_cost::NUMERIC AS value2,
            total_purchases::NUMERIC AS value3,
            NULL::TEXT AS label,
            NULL::TEXT AS report_date,
            NULL::NUMERIC AS expenses,
            NULL::NUMERIC AS extra1,
            NULL::NUMERIC AS extra2,
            NULL::NUMERIC AS extra3

        FROM today_totals

        UNION ALL

        SELECT
            'item'::TEXT,
            sold::NUMERIC,
            NULL::NUMERIC,
            NULL::NUMERIC,
            item_name::TEXT,
            NULL::TEXT,
            NULL::NUMERIC,
            NULL::NUMERIC,
            NULL::NUMERIC,
            NULL::NUMERIC

        FROM item_sales

        UNION ALL

        SELECT
            'weekly'::TEXT,
            purchases::NUMERIC,
            stocks::NUMERIC,
            sales::NUMERIC,
            NULL::TEXT,
            report_date::TEXT,
            expenses::NUMERIC,
            NULL::NUMERIC,
            NULL::NUMERIC,
            NULL::NUMERIC

        FROM weekly

        UNION ALL

        SELECT
            'debt'::TEXT,
            unpaid_debts::NUMERIC,
            paid_debts::NUMERIC,
            NULL::NUMERIC,
            NULL::TEXT,
            NULL::TEXT,
            NULL::NUMERIC,
            NULL::NUMERIC,
            NULL::NUMERIC,
            NULL::NUMERIC

        FROM debts
        """

        shop_id = current_user.shop.id

        params = (
            shop_id,        # all_stock: shop
            report_date,    # all_stock: start date
            report_date,    # all_stock: end date

            report_date,    # today_totals
            report_date,    # item_sales

            report_date,    # weekly_totals: start date
            report_date,    # weekly_totals: end date

            shop_id,        # weekly_exp: shop
            report_date,    # weekly_exp: start date
            report_date,    # weekly_exp: end date

            shop_id,        # debts: shop
            report_date     # debts: selected report date
        )

        with self.db.conn.cursor() as cursor:
            cursor.execute(query, params)
            rows = cursor.fetchall()

        # Parse results.
        total_sales = 0
        total_cost = 0
        total_purchases = 0

        items = []
        qtys = []
        bgcolors = []

        weekly_rows = []

        unpaid_debts = 0
        paid_debts = 0

        for row in rows:

            rtype = row[0]

            if rtype == 'today':

                total_sales = row[1] or 0
                total_cost = row[2] or 0
                total_purchases = row[3] or 0

            elif rtype == 'item':

                name = row[4] or 'Unknown'

                items.append(json.dumps(name))
                qtys.append(row[1] or 0)
                bgcolors.append(self._stable_color(name))

            elif rtype == 'weekly':

                weekly_rows.append(row)

            elif rtype == 'debt':

                unpaid_debts = row[1] or 0
                paid_debts = row[2] or 0

        # The query does not guarantee row order, so sort the
        # weekly rows by date before building the chart data.
        weekly_rows.sort(key=lambda r: str(r[5]))

        dates = []
        purchases_all = []
        stocks_all = []
        sales_all = []
        expenses_all = []

        for row in weekly_rows:
            dates.append(json.dumps(str(row[5])))

            purchases_all.append(row[1] or 0)
            stocks_all.append(row[2] or 0)
            sales_all.append(row[3] or 0)
            expenses_all.append(row[6] or 0)

        debts = ["'UnPaid Debts', 'Paid Debts'"]

        amounts = [
            unpaid_debts,
            paid_debts
        ]

        bgcolors_2 = ["'red','lime'"]

        return (
            total_sales,
            total_cost,
            total_purchases,

            items,
            qtys,
            bgcolors,

            dates,
            purchases_all,
            stocks_all,
            sales_all,
            expenses_all,

            debts,
            amounts,
            bgcolors_2
        )

    def __call__(self):

        nairobi = pytz.timezone("Africa/Nairobi")

        now = datetime.now(nairobi)

        yesterday = (
            now - timedelta(days=1)
        ).strftime('%Y-%m-%d')

        max_date = now.strftime('%Y-%m-%d')

        report_date = (
            request.args.get('report_date', yesterday)
            if request.method == 'GET'
            else yesterday
        )

        # Validate report date.
        try:
            datetime.strptime(report_date, '%Y-%m-%d')
        except (ValueError, TypeError):
            return "Invalid report date", 400

        (
            total_sales,
            total_cost,
            total_purchases,

            items,
            qtys,
            bgcolors,

            dates,
            purchases_all,
            stocks_all,
            sales_all,
            expenses_all,

            debts,
            amounts,
            bgcolors_2

        ) = self.fetch_all(report_date)

        # Additional dashboard totals.
        from utils.expenses import Expenses
        from utils.stock.stock_take import StockTake
        from utils.customers.customer_bills import CustomerBills

        total_expenses = Expenses(self.db).get_total(report_date)

        total_capital, total_stock = (
            StockTake(self.db).get_total(report_date)
        )

        total_unpaid_bills = (
            CustomerBills(self.db).get_total_unpaid_bills(report_date)
        )

        purchases_shown = total_purchases if total_purchases >= 0 else 0

        # Insights must never break the dashboard.
        try:
            insights = DashboardInsights().build(
                report_date,
                total_sales,
                total_cost,
                purchases_shown,
                total_expenses,
                items,
                qtys,
                dates,
                sales_all,
                purchases_all,
                expenses_all,
                stocks_all,
                total_unpaid_bills,
                amounts,
                full=current_user.user_level.id in [0, 1, 4]
            )
        except Exception as e:
            print(f"Dashboard insights error: {e}")
            insights = None

        return render_template(
            'dashboard/index.html',

            page_title='Dashboard',
            helper=Helper(),
            menu='dashboard',

            report_date=report_date,
            max_date=max_date,

            total_purchases=purchases_shown,

            total_sales=total_sales,
            total_expenses=total_expenses,

            total_capital=total_capital,
            total_stock=total_stock,

            total_cost=total_cost,
            total_unpaid_bills=total_unpaid_bills,

            insights=insights,

            items=items,
            qtys=qtys,
            bgcolors=bgcolors,

            debts=debts,
            amounts=amounts,
            bgcolors_2=bgcolors_2,

            dates=dates,
            sales=sales_all,
            expenses=expenses_all,
            stocks=stocks_all,
            purchases=purchases_all
        )