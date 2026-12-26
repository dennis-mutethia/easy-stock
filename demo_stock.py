import math
import random
import sys
from collections import Counter
from datetime import datetime, timedelta, date

import pytz
from psycopg2.extras import execute_values

from utils.db import Db
from utils.entities import Stock

NAIROBI = pytz.timezone("Africa/Nairobi")
DEMO_SHOP_IDS = list(range(-1, -13, -1))
DEMO_USER_ID = 0  # marks rows as demo-generated (updated_by / created_by)

# Mon=0 ... Sun=6: bars sell far more Fri/Sat
DAY_FACTOR = {0: 0.8, 1: 0.8, 2: 0.9, 3: 1.0, 4: 1.5, 5: 1.7, 6: 1.2}
AVG_DAY_FACTOR = sum(DAY_FACTOR.values()) / 7  # keeps the weekly average on target


class DemoBase:
    def __init__(self):
        self.db = Db()

    def run_shop(self, run_date: date, shop_id: int):
        raise NotImplementedError

    def __call__(self, run_date: date = None, shop_ids=None):
        run_date = run_date or datetime.now(NAIROBI).date()
        failed = []
        for shop_id in shop_ids or DEMO_SHOP_IDS:
            try:
                self.run_shop(run_date, shop_id)
            except Exception as e:
                print(f"[{type(self).__name__}] shop {shop_id} {run_date} failed: {e}", file=sys.stderr)
                failed.append(shop_id)
        return failed  # one bad shop doesn't block the others

    def backfill(self, days: int, shop_ids=None):
        """Run oldest -> newest so each day builds on the previous one."""
        today = datetime.now(NAIROBI).date()
        failed = []
        for i in range(days, -1, -1):
            failed += self(today - timedelta(days=i), shop_ids)
        return failed


class DemoStock(DemoBase):
    SALES_RATE = (0.01, 0.02)   # share of ALL units on hand sold per day (1-2%)
    DELIVERY_DAYS = {0, 3}      # suppliers deliver Mon & Thu
    REORDER_AT = 0.5            # reorder when a product falls below 50% of its par level
    UNITS_PER_PRODUCT = 30      # average par level; keeps each shop's total stock steady

    FETCH_QUERY = """
        WITH products AS (
            SELECT id, name, category_id FROM products WHERE shop_id = %s
        ),
        all_stock AS (
            SELECT id, stock_date, product_id, opening, additions, selling_price, purchase_price
            FROM stock WHERE shop_id = %s
        ),
        yesterday AS (
            SELECT product_id, opening, additions
            FROM all_stock WHERE DATE(stock_date) = %s::date - 1
        ),
        today AS (
            SELECT id, product_id, COALESCE(opening, 0) AS opening,
                   COALESCE(additions, 0) AS additions, selling_price, purchase_price
            FROM all_stock WHERE DATE(stock_date) = %s::date
        )
        SELECT today.id, today.product_id, products.name, product_categories.name,
               COALESCE(yesterday.opening, 0), COALESCE(yesterday.additions, 0),
               today.opening, today.additions, today.selling_price, today.purchase_price
        FROM today
        INNER JOIN products ON products.id = today.product_id
        INNER JOIN product_categories ON product_categories.id = products.category_id
        LEFT JOIN yesterday ON yesterday.product_id = today.product_id
        ORDER BY products.category_id, products.name
    """

    UPDATE_QUERY = """
        UPDATE stock AS s
        SET opening = v.opening, additions = v.additions,
            updated_at = CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Nairobi',
            updated_by = {user_id}
        FROM (VALUES %s) AS v(id, opening, additions)
        WHERE s.id = v.id
    """

    def fetch(self, run_date, shop_id):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cur:
            cur.execute(
                self.FETCH_QUERY, 
                (shop_id, shop_id, run_date, run_date)
            )

            rows = cur.fetchall()

            return [
                Stock(
                    row[0],
                    row[1],
                    row[2],
                    row[3],
                    float(row[4] or 0),
                    float(row[5] or 0),
                    float(row[6] or 0),
                    float(row[7] or 0),
                    float(row[8] or 0),
                    float(row[9] or 0)
                )
                for row in rows
            ]

    @staticmethod
    def popularity(shop_id, name):
        # Stable per product, heavily skewed: most are slow movers, a few are fast
        return 0.02 + random.Random(f"{shop_id}:{name}").random() ** 3

    def allocate_sales(self, rng, run_date, avail, pop):
        """Yesterday's sales: total = 1-2% of units on hand, spread by popularity."""
        yday = run_date - timedelta(days=1)
        rate = rng.uniform(*self.SALES_RATE) * DAY_FACTOR[yday.weekday()] / AVG_DAY_FACTOR
        target = round(sum(avail.values()) * rate)
        ids = [i for i, a in avail.items() if a > 0]
        if not ids or target <= 0:
            return {}
        picks = Counter(rng.choices(ids, weights=[pop[i] for i in ids], k=target))
        return {i: min(n, avail[i]) for i, n in picks.items()}  # can't sell more than we have

    def restock(self, rng, run_date, opening, par):
        """Purchases follow sales: when a product runs low, order back up to par."""
        if opening >= par * self.REORDER_AT:
            return 0
        delivery_day = run_date.weekday() in self.DELIVERY_DAYS
        emergency = opening == 0 and rng.random() < 0.3
        return par - opening if (delivery_day or emergency) else 0

    def plan(self, stocks, shop_id, run_date):
        rng = random.Random(f"{shop_id}:{run_date}")  # reruns give the same result
        pop = {s.id: self.popularity(shop_id, s.name) for s in stocks}
        # Par level per product: fast movers hold more stock. Fixed, so stock never drifts.
        pop_sum = sum(pop.values())
        base_total = len(stocks) * self.UNITS_PER_PRODUCT
        par = {i: max(6, math.ceil(base_total * p / pop_sum)) for i, p in pop.items()}

        avail = {s.id: s.yesterday_opening + s.yesterday_additions for s in stocks}
        if sum(avail.values()) == 0:  # brand-new demo shop with no history: seed near par
            return [(s.id, round(par[s.id] * rng.uniform(0.6, 1.0)), 0) for s in stocks]

        sold = self.allocate_sales(rng, run_date, avail, pop)
        rows = []
        for s in stocks:
            opening = avail[s.id] - sold.get(s.id, 0)
            rows.append((s.id, opening, self.restock(rng, run_date, opening, par[s.id])))
        return rows

    def run_shop(self, run_date, shop_id):
        stocks = self.fetch(run_date, shop_id)
        if not stocks:
            return
        rows = self.plan(stocks, shop_id, run_date)

        self.db.ensure_connection()
        try:
            with self.db.conn.cursor() as cur:
                query = self.UPDATE_QUERY.format(user_id=int(DEMO_USER_ID))
                execute_values(cur, query, rows, page_size=500)
            self.db.conn.commit()  # one commit per shop, not per row
        except Exception:
            self.db.conn.rollback()
            raise
        print(f"[stock] shop {shop_id} {run_date}: {len(rows)} products")


class DemoExpenses(DemoBase):
    """Expenses are sized from the shop's real trailing gross profit, so every
    demo shop stays believable: roughly 45% of gross profit goes to expenses."""

    # Table: expenses(id, date, name, amount, shop_id, created_at, created_by)
    DEFAULT_DAILY_GP = 2500  # KES, used if a shop has no sales history yet

    # (name, share of daily gross profit, probability it occurs on a given day)
    DAILY = [
        ("TRANSPORT", 0.04, 0.50),
        ("CASUAL LABOUR", 0.05, 0.50),
        ("ICE", 0.03, 0.40),
        ("ELECTRICITY TOKENS", 0.03, 0.20),
        ("CLEANING", 0.01, 0.15),
        ("REPAIRS", 0.02, 0.07),
    ]  # ~18% of gross profit
    # day of month -> (name, share of 30-day gross profit, round-to)
    MONTHLY = {
        1: ("RENT", 0.10, 500),
        5: ("WATER BILL", 0.02, 50),
        28: ("SALARIES", 0.14, 500),
    }  # ~26% of gross profit

    # Gross profit = units sold x (selling - purchase price). Units sold on a day are
    # derived from the next day's opening, so this only needs the stock table.
    GP_QUERY = """
        WITH s AS (
            SELECT DATE(stock_date) AS d,
                   COALESCE(opening, 0) + COALESCE(additions, 0) AS available,
                   LEAD(COALESCE(opening, 0)) OVER (PARTITION BY product_id ORDER BY stock_date) AS next_opening,
                   selling_price, purchase_price
            FROM stock
            WHERE shop_id = %s AND DATE(stock_date) BETWEEN %s::date - 30 AND %s::date
        )
        SELECT COALESCE(SUM(GREATEST(available - next_opening, 0) * (selling_price - purchase_price)), 0),
               COUNT(DISTINCT d)
        FROM s WHERE next_opening IS NOT NULL
    """
    DELETE_QUERY = """
        DELETE FROM expenses
        WHERE shop_id = %s AND DATE(date) = %s::date AND created_by = %s
    """
    INSERT_QUERY = """
        INSERT INTO expenses (date, name, amount, shop_id, created_at, created_by)
        VALUES %s
    """

    @staticmethod
    def _round(x, step=50):
        return max(step, int(round(x / step) * step))

    def daily_gross_profit(self, shop_id, run_date):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cur:
            cur.execute(self.GP_QUERY, (shop_id, run_date, run_date))
            gp, days = cur.fetchone()
        return float(gp) / days if days and gp and float(gp) > 0 else self.DEFAULT_DAILY_GP

    def generate(self, shop_id, run_date, daily_gp):
        rng = random.Random(f"exp:{shop_id}:{run_date}")
        busy = DAY_FACTOR[run_date.weekday()] / AVG_DAY_FACTOR
        out = []
        for name, share, prob in self.DAILY:
            if rng.random() < prob:
                # divide by prob so the long-run average still matches the share
                amount = daily_gp * busy * share / prob * rng.uniform(0.6, 1.4)
                out.append((name, self._round(amount)))
        if run_date.day in self.MONTHLY:
            name, share, step = self.MONTHLY[run_date.day]
            out.append((name, self._round(daily_gp * 30 * share, step)))
        return out

    def run_shop(self, run_date, shop_id):
        daily_gp = self.daily_gross_profit(shop_id, run_date)
        now = datetime.now(NAIROBI).replace(tzinfo=None)  # Nairobi wall-clock time
        rows = [(run_date, name, amount, shop_id, now, DEMO_USER_ID)
                for name, amount in self.generate(shop_id, run_date, daily_gp)]

        self.db.ensure_connection()
        try:
            with self.db.conn.cursor() as cur:
                # delete-then-insert keeps reruns idempotent; only touches demo rows
                cur.execute(self.DELETE_QUERY, (shop_id, run_date, DEMO_USER_ID))
                if rows:
                    execute_values(cur, self.INSERT_QUERY, rows)
            self.db.conn.commit()
        except Exception as e:
            self.db.conn.rollback()
            print(f"Error generating expenses for shop {shop_id}: {e}", file=sys.stderr)
            raise
        print(f"[expenses] shop {shop_id} {run_date}: {len(rows)} rows (daily GP ~{daily_gp:,.0f})")


if __name__ == "__main__":
    # Stock first (expenses read its sales). backfill(1) = yesterday + today: results
    # are deterministic, so re-running yesterday is harmless and heals a missed run.
    failed = DemoStock().backfill(1) + DemoExpenses().backfill(1)
    if failed:
        sys.exit(1)  # make the GitHub Action turn red
