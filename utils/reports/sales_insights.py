from datetime import datetime, timedelta
from statistics import mean


class SalesInsights:
    def __init__(self, sales_report):
        # Reuses SalesReport.fetch
        self.report = sales_report

    @staticmethod
    def _total(sales):
        return sum(
            (s.selling_price or 0) * (s.sold or 0)
            for s in sales
        )

    def build(self, report_date, today_sales, category_id=0,
              weeks=4, threshold=0.4):
        day = datetime.strptime(report_date, '%Y-%m-%d')

        # Same weekday, previous N weeks
        history = []
        for w in range(1, weeks + 1):
            d = (day - timedelta(weeks=w)).strftime('%Y-%m-%d')
            past_sales = self.report.fetch(d, category_id)
            if past_sales:
                history.append(past_sales)

        # Not enough data yet
        if not history:
            return None

        today_total = self._total(today_sales)
        avg_total = mean(self._total(h) for h in history)

        change_pct = 0
        if avg_total:
            change_pct = round(
                (today_total - avg_total) / avg_total * 100
            )

        # Per-product history
        past_by_item = {}
        for h in history:
            for s in h:
                past_by_item.setdefault(s.item_name, []).append(
                    s.sold or 0
                )

        movers = []
        for s in today_sales:
            past = past_by_item.get(s.item_name)
            if not past or len(past) < 2:
                continue

            avg = mean(past)
            sold = s.sold or 0

            if avg >= 3 and abs((sold - avg) / avg) >= threshold:
                movers.append({
                    'item': s.item_name,
                    'sold': sold,
                    'usual': round(avg, 1),
                    'direction': 'up' if sold > avg else 'down',
                })

        movers.sort(
            key=lambda m: abs(m['sold'] - m['usual']),
            reverse=True
        )

        return {
            'weekday': day.strftime('%A'),
            'total': today_total,
            'avg_total': round(avg_total),
            'change_pct': change_pct,
            'change_label': f"{change_pct:+d}%",
            'weeks_used': len(history),
            'movers': movers[:5],
        }