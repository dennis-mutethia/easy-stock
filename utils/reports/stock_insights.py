import math

from flask_login import current_user


class StockInsights:
    def __init__(self, stock_report):
        # Reuses the same db connection as StockReport
        self.report = stock_report

    def _history(self, report_date, category_id=0):
        """
        One query: average daily sales over the 7 days before
        report_date, number of days with data, and closing stock
        on report_date, per product.
        """
        db = self.report.db
        db.ensure_connection()

        category_filter = ""
        params = {
            'shop_id': current_user.shop.id,
            'report_date': report_date,
        }

        if category_id > 0:
            category_filter = "AND p.category_id = %(category_id)s"
            params['category_id'] = category_id

        query = """
            WITH d AS (
                SELECT
                    s.stock_date::date AS d,
                    s.product_id,
                    p.name AS item_name,
                    CASE WHEN s.opening = 'Nan' THEN 0
                         ELSE s.opening END AS opening,
                    CASE WHEN s.additions = 'Nan' THEN 0
                         ELSE s.additions END AS additions
                FROM stock s
                INNER JOIN products p ON p.id = s.product_id
                WHERE s.shop_id = %(shop_id)s
                  AND p.shop_id = %(shop_id)s
                  {category_filter}
                  AND s.stock_date >= (%(report_date)s::date - INTERVAL '7 days')
                  AND s.stock_date < (%(report_date)s::date + INTERVAL '2 days')
            ),
            daily AS (
                SELECT
                    t.d,
                    t.item_name,
                    (t.opening + t.additions - n.opening) AS sold,
                    n.opening AS closing
                FROM d t
                INNER JOIN d n
                    ON n.product_id = t.product_id
                   AND n.d = t.d + 1
            )
            SELECT
                item_name,
                AVG(GREATEST(sold, 0))
                    FILTER (WHERE d < %(report_date)s::date) AS avg_sold,
                COUNT(*)
                    FILTER (WHERE d < %(report_date)s::date) AS days_n,
                MAX(closing)
                    FILTER (WHERE d = %(report_date)s::date) AS closing
            FROM daily
            GROUP BY item_name
        """.replace("{category_filter}", category_filter)

        with db.conn.cursor() as cursor:
            cursor.execute(query, params)
            rows = cursor.fetchall()

        history = []
        for row in rows:
            if row[3] is None:
                continue
            history.append({
                'item': row[0],
                'avg_sold': float(row[1] or 0),
                'days_n': int(row[2] or 0),
                'closing': float(row[3]),
            })
        return history

    def build(self, report_date, stocks, category_id=0,
              low_days=3, cover_days=7):
        history = self._history(report_date, category_id)

        # 1. Running low
        low = []
        for h in history:
            if h['days_n'] < 3 or h['avg_sold'] < 1:
                continue

            days_left = max(h['closing'], 0) / h['avg_sold']
            if days_left > low_days:
                continue

            reorder = max(
                0,
                math.ceil(h['avg_sold'] * cover_days - h['closing'])
            )
            low.append({
                'item': h['item'],
                'closing': round(h['closing'], 1),
                'days_left': days_left,
                'label': (
                    'out of stock' if h['closing'] <= 0
                    else f"~{days_left:.1f} days left"
                ),
                'reorder': reorder,
            })
        low.sort(key=lambda x: x['days_left'])

        # 2. Stock count issues (closing higher than opening + additions)
        issues = sorted(
            [s for s in stocks if (s.sold or 0) < 0],
            key=lambda s: s.sold
        )
        issue_items = [s.name for s in issues]

        # 3. Not moving in the last 7 days
        slow = sorted(
            [
                h for h in history
                if h['days_n'] >= 5
                and h['avg_sold'] == 0
                and h['closing'] > 0
            ],
            key=lambda h: h['closing'],
            reverse=True
        )

        # Nothing to analyse at all
        if not history and not stocks:
            return None

        return {
            'low': low[:5],
            'low_count': len(low),
            'issue_items': issue_items[:3],
            'issue_count': len(issue_items),
            'slow': [
                {'item': h['item'], 'closing': round(h['closing'], 1)}
                for h in slow[:5]
            ],
            'slow_count': len(slow),
            'low_days': low_days,
            'cover_days': cover_days,
        }