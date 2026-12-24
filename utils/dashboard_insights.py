import json
from datetime import datetime, date, timedelta
from statistics import mean


class DashboardInsights:
    MIN_DAYS = 3             # trading days needed before comparing with "usual"
    STEADY_PCT = 5           # stock change within +/-5% counts as steady
    LOW_COVER_DAYS = 3       # warn when stock covers fewer days than this
    HIGH_COVER_DAYS = 30     # warn when stock covers more days than this

    @staticmethod
    def _num(value):
        try:
            n = float(value or 0)
        except (TypeError, ValueError):
            return 0.0
        return 0.0 if n != n else n  # NaN guard

    @staticmethod
    def _to_date(value):
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        try:
            return datetime.strptime(str(value)[:10], '%Y-%m-%d').date()
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _pct(part, whole):
        return round(part / whole * 100) if whole else 0

    @staticmethod
    def _label(d):
        return d.strftime('%a %d %b')

    @staticmethod
    def _decode(value):
        # The dashboard keeps chart labels as JSON strings, e.g. '"Tusker"'
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return str(value)

    @staticmethod
    def _change(now, before):
        """Percent change, or None when there is nothing to compare with."""
        if not before or before <= 0:
            return None
        return round((now - before) / before * 100)

    def _stock_trend(self, series, day, prior, vs_avg):
        """Trend of the Stock line on the weekly chart."""
        points = [
            r for r in series
            if r['stocks'] > 0 and r['date'] <= day
        ]
        if len(points) < self.MIN_DAYS or points[-1]['date'] != day:
            return None

        first, last = points[0], points[-1]
        change = self._change(last['stocks'], first['stocks'])
        if change is None:
            return None

        if change >= self.STEADY_PCT:
            direction = 'up'
        elif change <= -self.STEADY_PCT:
            direction = 'down'
        else:
            direction = 'steady'

        peak = max(points, key=lambda r: r['stocks'])
        low = min(points, key=lambda r: r['stocks'])

        # Stock left at the end of the day (at selling price)
        closing = max(last['stocks'] - last['sales'], 0)

        # How many days that stock lasts at the recent selling pace
        cover = None
        if len(prior) >= self.MIN_DAYS:
            avg_sales = mean(r['sales'] for r in prior)
            if avg_sales > 0:
                cover = round(closing / avg_sales, 1)

        # Stock growing while sales are slowing
        tied_up = (
            change >= 10
            and vs_avg is not None
            and vs_avg['change_pct'] <= -10
        )

        return {
            'direction': direction,
            'change_pct': change,
            'label': f"{change:+d}%",
            'days': len(points),
            'from_label': self._label(first['date']),
            'peak': {
                'label': self._label(peak['date']),
                'amount': round(peak['stocks']),
            },
            'low': {
                'label': self._label(low['date']),
                'amount': round(low['stocks']),
            },
            'closing': round(closing),
            'cover_days': cover,
            'low_cover': (
                cover is not None and cover < self.LOW_COVER_DAYS
            ),
            'high_cover': (
                cover is not None and cover >= self.HIGH_COVER_DAYS
            ),
            'tied_up': tied_up,
        }

    def build(self, report_date, sales, cost, purchases, expenses,
              items, qtys, dates, sales_series, purchases_series,
              expenses_series, stocks_series, unpaid_bills,
              debt_amounts, full=False):
        day = datetime.strptime(report_date, '%Y-%m-%d').date()

        sales = self._num(sales)
        cost = self._num(cost)
        purchases = max(self._num(purchases), 0)
        expenses = self._num(expenses)

        # Sales only exist once the next day's stock has been recorded
        if sales <= 0:
            return None

        # Weekly series (labels arrive as JSON strings)
        series = []
        for d, s, p, e, st in zip(
            dates, sales_series, purchases_series,
            expenses_series, stocks_series
        ):
            dd = self._to_date(self._decode(d))
            if dd is None:
                continue
            series.append({
                'date': dd,
                'sales': self._num(s),
                'purchases': self._num(p),
                'expenses': self._num(e),
                'stocks': self._num(st),
            })
        series.sort(key=lambda r: r['date'])

        prior = [r for r in series if r['date'] < day and r['sales'] > 0]

        result = {
            'date_label': day.strftime('%a %d %b'),
            'sales': round(sales),
            'vs_avg': None,
            'vs_week': None,
            'rank': None,
            'top': [],
            'product_count': 0,
            'expenses': round(expenses),
            'expense_pct': self._pct(expenses, sales),
            'expense_vs_avg': None,
            'profit': None,
            'purchases': None,
            'stock': None,
            'debts': None,
        }

        # Sales vs the average of the previous trading days
        if len(prior) >= self.MIN_DAYS:
            avg = mean(r['sales'] for r in prior)
            change = self._change(sales, avg)
            if change is not None:
                result['vs_avg'] = {
                    'avg': round(avg),
                    'change_pct': change,
                    'label': f"{change:+d}%",
                    'days': len(prior),
                }

            best_prior = max(r['sales'] for r in prior)
            worst_prior = min(r['sales'] for r in prior)
            if sales >= best_prior:
                result['rank'] = {'kind': 'best', 'days': len(prior) + 1}
            elif sales <= worst_prior:
                result['rank'] = {'kind': 'lowest', 'days': len(prior) + 1}

        # Sales vs the same weekday last week
        last_week = [
            r for r in prior if r['date'] == day - timedelta(days=7)
        ]
        if last_week:
            before = last_week[0]['sales']
            change = self._change(sales, before)
            if change is not None:
                result['vs_week'] = {
                    'before': round(before),
                    'change_pct': change,
                    'label': f"{change:+d}%",
                }

        # Top sellers by quantity
        pairs = []
        for name, qty in zip(items, qtys):
            q = self._num(qty)
            if q > 0:
                pairs.append((str(self._decode(name)), q))
        pairs.sort(key=lambda x: x[1], reverse=True)
        result['product_count'] = len(pairs)
        result['top'] = [
            {'name': n, 'qty': round(q, 1)} for n, q in pairs[:3]
        ]

        # Expenses vs the usual day
        if len(prior) >= self.MIN_DAYS:
            avg_exp = mean(r['expenses'] for r in prior)
            change = self._change(expenses, avg_exp)
            if change is not None:
                result['expense_vs_avg'] = {
                    'avg': round(avg_exp),
                    'change_pct': change,
                    'label': f"{change:+d}%",
                    'high': change >= 50,
                }

        # Everything below is for admins, supervisors and directors only
        if not full:
            return result

        gross = sales - cost
        net = gross - expenses
        result['profit'] = {
            'gross': round(gross),
            'net': round(net),
            'gross_margin': round(gross / sales * 100, 1),
            'net_margin': round(net / sales * 100, 1),
        }

        result['purchases'] = {
            'amount': round(purchases),
            'pct_of_sales': self._pct(purchases, sales),
        }

        result['stock'] = self._stock_trend(
            series, day, prior, result['vs_avg']
        )

        owed = max(self._num(unpaid_bills), 0)
        collected_pct = None
        if len(debt_amounts) > 1:
            unpaid_all = self._num(debt_amounts[0])
            paid_all = self._num(debt_amounts[1])
            if unpaid_all + paid_all > 0:
                collected_pct = self._pct(paid_all, unpaid_all + paid_all)
        if owed > 0 or collected_pct is not None:
            result['debts'] = {
                'owed': round(owed),
                'collected_pct': collected_pct,
            }

        return result