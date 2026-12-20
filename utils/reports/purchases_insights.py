import math
from statistics import mean

from flask_login import current_user


class PurchasesInsights:
    def __init__(self, purchases_report):
        # Reuses the same db connection as PurchasesReport
        self.report = purchases_report

    @staticmethod
    def _num(value):
        try:
            n = float(value)
        except (TypeError, ValueError):
            return None
        return None if math.isnan(n) else n

    @staticmethod
    def _pct(part, whole):
        return round(part / whole * 100) if whole else 0

    def _lookups(self, report_date, category_id=0, days=30):
        """
        Three small queries:
        - last purchase price per product before report_date
        - selling price per product on report_date
        - total spend per purchase day in the last `days` days
        """
        db = self.report.db
        db.ensure_connection()

        params = {
            'shop_id': current_user.shop.id,
            'report_date': report_date,
            'days': days,
        }
        category_filter = ""
        if category_id > 0:
            category_filter = "AND p.category_id = %(category_id)s"
            params['category_id'] = category_id

        valid_purchase = """
            s.additions IS NOT NULL AND s.additions <> 'Nan'
            AND s.additions > 0
            AND s.purchase_price IS NOT NULL
            AND s.purchase_price <> 'Nan'
        """

        prev_query = f"""
            SELECT DISTINCT ON (p.name) p.name, s.purchase_price
            FROM stock s
            INNER JOIN products p ON p.id = s.product_id
            WHERE s.shop_id = %(shop_id)s
              AND p.shop_id = %(shop_id)s
              {category_filter}
              AND DATE(s.stock_date) < DATE(%(report_date)s)
              AND {valid_purchase}
            ORDER BY p.name, s.stock_date DESC
        """

        sell_query = f"""
            SELECT DISTINCT ON (p.name) p.name, s.selling_price
            FROM stock s
            INNER JOIN products p ON p.id = s.product_id
            WHERE s.shop_id = %(shop_id)s
              AND p.shop_id = %(shop_id)s
              {category_filter}
              AND DATE(s.stock_date) = DATE(%(report_date)s)
              AND s.selling_price IS NOT NULL
              AND s.selling_price <> 'Nan'
            ORDER BY p.name, s.stock_date DESC
        """

        daily_query = f"""
            SELECT DATE(s.stock_date) AS d,
                   SUM(s.purchase_price * s.additions) AS spend
            FROM stock s
            INNER JOIN products p ON p.id = s.product_id
            WHERE s.shop_id = %(shop_id)s
              AND p.shop_id = %(shop_id)s
              {category_filter}
              AND DATE(s.stock_date) >= DATE(%(report_date)s) - %(days)s
              AND DATE(s.stock_date) < DATE(%(report_date)s)
              AND {valid_purchase}
            GROUP BY DATE(s.stock_date)
        """

        with db.conn.cursor() as cursor:
            cursor.execute(prev_query, params)
            prev_rows = cursor.fetchall()

            cursor.execute(sell_query, params)
            sell_rows = cursor.fetchall()

            cursor.execute(daily_query, params)
            daily_rows = cursor.fetchall()

        prev_prices = {}
        for name, price in prev_rows:
            n = self._num(price)
            if n is not None and n > 0:
                prev_prices[name] = n

        sell_prices = {}
        for name, price in sell_rows:
            n = self._num(price)
            if n is not None and n > 0:
                sell_prices[name] = n

        daily = []
        for _, spend in daily_rows:
            n = self._num(spend)
            if n is not None and n > 0:
                daily.append(n)

        return prev_prices, sell_prices, daily

    def build(self, report_date, purchases, category_id=0,
              price_threshold=0.02, thin_margin=0.10):
        if not purchases:
            return None

        # Clean lines from the report's own data
        lines = []
        for p in purchases:
            price = self._num(p.purchase_price)
            qty = self._num(p.additions)
            if price is None or qty is None or price <= 0 or qty <= 0:
                continue
            lines.append({
                'name': p.name,
                'category': p.category_name or 'Uncategorised',
                'price': price,
                'qty': qty,
                'spend': price * qty,
            })

        if not lines:
            return None

        prev_prices, sell_prices, daily = self._lookups(
            report_date, category_id
        )

        total = sum(l['spend'] for l in lines)

        # 1. Spend vs usual purchase day
        usual = None
        change_pct = None
        if len(daily) >= 3:
            usual = mean(daily)
            change_pct = round((total - usual) / usual * 100)

        # 2. Where the money went
        by_category = {}
        for l in lines:
            by_category[l['category']] = (
                by_category.get(l['category'], 0) + l['spend']
            )
        top_categories = [
            {
                'name': name,
                'amount': round(amount),
                'pct': self._pct(amount, total),
            }
            for name, amount in sorted(
                by_category.items(), key=lambda x: x[1], reverse=True
            )[:3]
        ]
        top_items = [
            {
                'name': l['name'],
                'amount': round(l['spend']),
                'pct': self._pct(l['spend'], total),
            }
            for l in sorted(
                lines, key=lambda l: l['spend'], reverse=True
            )[:3]
        ]

        # 3. Price changes since last purchase
        changes = []
        extra_cost = 0.0
        increases = 0
        for l in lines:
            prev = prev_prices.get(l['name'])
            if not prev:
                continue
            change = (l['price'] - prev) / prev
            if abs(change) < price_threshold:
                continue
            impact = (l['price'] - prev) * l['qty']
            if impact > 0:
                extra_cost += impact
                increases += 1
            changes.append({
                'name': l['name'],
                'prev': round(prev, 2),
                'now': round(l['price'], 2),
                'pct': round(change * 100),
                'direction': 'up' if change > 0 else 'down',
                'impact': round(abs(impact)),
            })
        changes.sort(key=lambda c: c['impact'], reverse=True)

        # 4. Margin warnings
        below_cost = []
        thin = []
        for l in lines:
            sell = sell_prices.get(l['name'])
            if not sell:
                continue
            margin = (sell - l['price']) / sell
            entry = {
                'name': l['name'],
                'cost': round(l['price'], 2),
                'sell': round(sell, 2),
                'margin_pct': round(margin * 100),
            }
            if sell < l['price']:
                below_cost.append(entry)
            elif margin < thin_margin:
                thin.append(entry)
        below_cost.sort(key=lambda e: e['margin_pct'])
        thin.sort(key=lambda e: e['margin_pct'])

        return {
            'total': round(total),
            'item_count': len(lines),
            'usual': round(usual) if usual is not None else None,
            'change_pct': change_pct,
            'change_label': (
                f"{change_pct:+d}%" if change_pct is not None else None
            ),
            'days_used': len(daily),
            'top_categories': top_categories,
            'top_items': top_items,
            'changes': changes[:5],
            'change_count': len(changes),
            'increase_count': increases,
            'extra_cost': round(extra_cost),
            'below_cost': below_cost[:5],
            'below_cost_count': len(below_cost),
            'thin': thin[:5],
            'thin_count': len(thin),
            'thin_margin_pct': round(thin_margin * 100),
        }