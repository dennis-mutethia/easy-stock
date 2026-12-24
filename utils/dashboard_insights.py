import json
from datetime import datetime, date
from statistics import mean

from datetime import timedelta


class DashboardInsights:
    MIN_DAYS = 3  # trading days needed before comparing with "usual"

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

    def build(self, report_date, sales, cost, purchases, expenses,
              items, qtys, dates, sales_series, purchases_series,
              expenses_series, unpaid_bills, debt_amounts, full=False):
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
        for d, s, p, e in zip(
            dates, sales_series, purchases_series, expenses_series
        ):
            dd = self._to_date(self._decode(d))
            if dd is None:
                continue
            series.append({
                'date': dd,
                'sales': self._num(s),
                'purchases': self._num(p),
                'expenses': self._num(e),
            })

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