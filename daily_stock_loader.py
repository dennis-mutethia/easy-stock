import random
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


def payday_factor(d: date) -> float:
    return 1.25 if d.day >= 25 or d.day <= 2 else 1.0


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
                print(f"[{type(self).__name__}] shop {shop_id} {run_date} failed: {e}")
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
            updated_by = %s
        FROM (VALUES %s) AS v(id, opening, additions)
        WHERE s.id = v.id
    """

    def fetch(self, run_date, shop_id):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cur:
            cur.execute(self.FETCH_QUERY, (shop_id, shop_id, run_date, run_date))
            return [Stock(*row) for row in cur.fetchall()]

    def simulate(self, stock, shop_id, run_date, rng_day):
        # Stable per-product traits: same product is always a fast/slow mover
        rng_p = random.Random(f"{shop_id}:{stock.name}")
        par = rng_p.randint(12, 60)              # shelf level the shop restocks to
        popularity = rng_p.uniform(0.05, 0.25)   # share of par sold on an average day

        yday = run_date - timedelta(days=1)
        available = stock.yesterday_opening + stock.yesterday_additions

        # Yesterday's sales (this is what the stock gap between days represents)
        mean_sold = par * popularity * DAY_FACTOR[yday.weekday()] * payday_factor(yday)
        sold = round(rng_day.gauss(mean_sold, mean_sold * 0.35))
        sold = max(0, min(available, sold))
        opening = available - sold

        # Restock when low, occasional small top-up otherwise
        additions = 0
        if opening <= par * 0.3:
            if rng_day.random() < 0.85:
                additions = par - opening
        elif rng_day.random() < 0.05:
            additions = rng_day.randint(1, max(1, par // 4))

        return opening, additions

    def run_shop(self, run_date, shop_id):
        stocks = self.fetch(run_date, shop_id)
        if not stocks:
            return
        rng_day = random.Random(f"{shop_id}:{run_date}")  # reruns give same result
        rows = []
        for s in stocks:
            opening, additions = self.simulate(s, shop_id, run_date, rng_day)
            rows.append((s.id, opening, additions))

        self.db.ensure_connection()
        try:
            with self.db.conn.cursor() as cur:
                # execute_values can't take an extra leading param, so inline the user id
                query = self.UPDATE_QUERY.replace("updated_by = %s", f"updated_by = {int(DEMO_USER_ID)}")
                execute_values(cur, query, rows, page_size=500)
            self.db.conn.commit()  # one commit per shop, not per row
        except Exception:
            self.db.conn.rollback()
            raise
        print(f"[stock] shop {shop_id} {run_date}: {len(rows)} products")


class DemoExpenses(DemoBase):
    # Table: expenses(id, date, name, amount, shop_id, created_at, created_by)
    # Names are stored UPPERCASE, matching ExpenseService.add().

    # (name, min, max, daily probability)
    DAILY = [
        ("TRANSPORT", 200, 800, 0.50),
        ("ICE", 300, 1200, 0.40),
        ("CASUAL LABOUR", 300, 1000, 0.50),
        ("ELECTRICITY TOKENS", 500, 1500, 0.20),
        ("CLEANING", 200, 800, 0.15),
        ("REPAIRS", 500, 2500, 0.07),
    ]
    # day of month -> (name, min, max); amount is stable per shop
    MONTHLY = {
        1: ("RENT", 15000, 35000),
        5: ("WATER BILL", 1500, 4000),
        28: ("SALARIES", 20000, 60000),
    }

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
        return int(round(x / step) * step)

    def generate(self, shop_id, run_date):
        rng = random.Random(f"exp:{shop_id}:{run_date}")
        busy = DAY_FACTOR[run_date.weekday()]
        out = []
        for name, lo, hi, p in self.DAILY:
            if rng.random() < min(0.95, p * busy):
                out.append((name, self._round(rng.uniform(lo, hi))))
        if run_date.day in self.MONTHLY:
            name, lo, hi = self.MONTHLY[run_date.day]
            base = random.Random(f"monthly:{shop_id}:{name}").uniform(lo, hi)
            out.append((name, self._round(base, 500)))
        return out

    def run_shop(self, run_date, shop_id):
        now = datetime.now(NAIROBI).replace(tzinfo=None)  # Nairobi wall-clock, like your AT TIME ZONE
        rows = [(run_date, name, amount, shop_id, now, DEMO_USER_ID)
                for name, amount in self.generate(shop_id, run_date)]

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
            print(f"Error generating expenses for shop {shop_id}: {e}")
            raise
        print(f"[expenses] shop {shop_id} {run_date}: {len(rows)} rows")


if __name__ == "__main__":
    import sys

    # backfill(1) = yesterday + today. Results are deterministic, so re-running
    # yesterday is harmless, and it heals a missed GHA run.
    failed = DemoStock().backfill(1) + DemoExpenses().backfill(1)
    if failed:
        sys.exit(1)  # make the GitHub Action turn red
