"""
One-off: generate demo stock + expenses for all demo shops from a start date to today.

    python backfill_demo.py                      # 2026-01-01 -> today, all demo shops
    python backfill_demo.py --start 2026-03-01   # different start
    python backfill_demo.py --shops -1 -2         # only some shops

Safe to re-run: stock is deterministic, and expenses only replace rows with created_by = 0.
Only negative shop ids (demo shops) are ever touched.
"""
import argparse
import contextlib
import io
import sys
from datetime import date, datetime, timedelta

from demo_stock import DemoStock, DemoExpenses, DEMO_SHOP_IDS, NAIROBI

# Creates the missing daily stock rows (zeros for now; DemoStock fills them in).
# Prices are copied from each product's latest existing stock row.
# ASSUMPTION: these are the only NOT NULL columns on `stock`. If your table needs
# more (e.g. created_at / created_by), add them to the column list and SELECT.
ENSURE_ROWS_QUERY = """
    INSERT INTO stock (shop_id, stock_date, product_id, opening, additions, selling_price, purchase_price)
    SELECT %(shop)s, d::date, p.product_id, 0, 0, p.selling_price, p.purchase_price
    FROM generate_series(%(start)s::date, %(end)s::date, interval '1 day') AS d
    CROSS JOIN (
        SELECT DISTINCT ON (product_id) product_id, selling_price, purchase_price
        FROM stock WHERE shop_id = %(shop)s
        ORDER BY product_id, stock_date DESC
    ) p
    WHERE NOT EXISTS (
        SELECT 1 FROM stock s
        WHERE s.shop_id = %(shop)s AND s.product_id = p.product_id AND DATE(s.stock_date) = d::date
    )
"""


def daterange(start: date, end: date):
    for i in range((end - start).days + 1):
        yield start + timedelta(days=i)


def ensure_rows(db, shop_id, start, end):
    db.ensure_connection()
    try:
        with db.conn.cursor() as cur:
            cur.execute(ENSURE_ROWS_QUERY, {"shop": shop_id, "start": start, "end": end})
            created = cur.rowcount
        db.conn.commit()
        return created
    except Exception:
        db.conn.rollback()
        raise


def run_quiet(job, day, shops):
    with contextlib.redirect_stdout(io.StringIO()):  # silence per-shop-day prints
        return job(day, shops)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2026-01-01")
    ap.add_argument("--end", default=None, help="default: today (Nairobi)")
    ap.add_argument("--shops", type=int, nargs="*", default=DEMO_SHOP_IDS)
    args = ap.parse_args()

    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end) if args.end else datetime.now(NAIROBI).date()
    shops = args.shops
    if any(s >= 0 for s in shops):
        sys.exit("Refusing to run: only negative (demo) shop ids are allowed.")

    stock, expenses = DemoStock(), DemoExpenses()

    print(f"1/3 Creating missing stock rows {start} -> {end} for {len(shops)} shops...")
    for shop in shops:
        print(f"    shop {shop}: {ensure_rows(stock.db, shop, start, end)} rows created")

    print("2/3 Simulating stock, oldest -> newest...")
    for day in daterange(start, end):
        failed = run_quiet(stock, day, shops)
        if failed:  # a gap would corrupt every later day, so stop
            sys.exit(f"Stock failed on {day} for shops {failed}. Fix and re-run (it's safe).")
        if day.day == 1 or day == end:
            print(f"    done through {day}")

    print("3/3 Generating expenses...")
    for day in daterange(start, end):
        failed = run_quiet(expenses, day, shops)
        if failed:
            sys.exit(f"Expenses failed on {day} for shops {failed}. Fix and re-run (it's safe).")
        if day.day == 1 or day == end:
            print(f"    done through {day}")

    print("Finished.")


if __name__ == "__main__":
    main()
