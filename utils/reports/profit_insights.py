from datetime import datetime, date, timedelta
from statistics import mean

WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday',
            'Friday', 'Saturday', 'Sunday']


class ProfitInsights:
    def __init__(self, profit_report):
        # Reuses ProfitReport.fetch for the previous period
        self.report = profit_report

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

    def _rows(self, profits):
        rows = []
        for p in profits:
            d = self._to_date(p.report_date)
            if d is None:
                continue
            sales = self._num(p.sales)
            cost = self._num(p.cost)
            expenses = self._num(p.expenses)
            gross = sales - cost
            rows.append({
                'date': d,
                'sales': sales,
                'cost': cost,
                'gross': gross,
                'expenses': expenses,
                'net': gross - expenses,
            })
        return rows

    @staticmethod
    def _totals(rows):
        sales = sum(r['sales'] for r in rows)
        cost = sum(r['cost'] for r in rows)
        expenses = sum(r['expenses'] for r in rows)
        gross = sales - cost
        return {
            'sales': sales,
            'cost': cost,
            'gross': gross,
            'expenses': expenses,
            'net': gross - expenses,
            'gross_margin': (gross / sales * 100) if sales else 0.0,
        }

    def _previous(self, from_date, to_date, current):
        start = datetime.strptime(from_date, '%Y-%m-%d').date()
        end = datetime.strptime(to_date, '%Y-%m-%d').date()
        span = (end - start).days + 1
        if span <= 0 or span > 366:
            return None

        prev_end = start - timedelta(days=1)
        prev_start = prev_end - timedelta(days=span - 1)

        rows = self._rows(self.report.fetch(
            prev_start.strftime('%Y-%m-%d'),
            prev_end.strftime('%Y-%m-%d')
        ))
        if not rows:
            return None

        t = self._totals(rows)
        net_change = None
        if t['net'] > 0:
            net_change = round((current['net'] - t['net']) / t['net'] * 100)
        sales_change = None
        if t['sales'] > 0:
            sales_change = round(
                (current['sales'] - t['sales']) / t['sales'] * 100
            )

        return {
            'from': prev_start.strftime('%d %b'),
            'to': prev_end.strftime('%d %b'),
            'days': len(rows),
            'sales': round(t['sales']),
            'net': round(t['net']),
            'net_change_pct': net_change,
            'sales_change_pct': sales_change,
            'margin_change': round(
                current['gross_margin'] - t['gross_margin'], 1
            ),
        }

    def build(self, from_date, to_date, profits):
        rows = self._rows(profits)
        if not rows:
            return None

        t = self._totals(rows)

        result = {
            'days': len(rows),
            'sales': round(t['sales']),
            'gross': round(t['gross']),
            'expenses': round(t['expenses']),
            'net': round(t['net']),
            'gross_margin': round(t['gross_margin'], 1),
            'net_margin': round(
                t['net'] / t['sales'] * 100, 1
            ) if t['sales'] else 0.0,
            'expense_pct': self._pct(t['expenses'], t['sales']),
            'prev': None,
            'margin_drop': False,
            'loss_days': [],
            'loss_count': 0,
            'loss_total': 0,
            'best': None,
            'worst': None,
            'spikes': [],
            'weekday': None,
        }

        # Previous period of the same length
        try:
            result['prev'] = self._previous(from_date, to_date, t)
        except Exception as e:
            print(f"Profit previous-period error: {e}")

        if result['prev'] and result['prev']['margin_change'] <= -2:
            result['margin_drop'] = True

        # Loss days
        losses = sorted(
            [r for r in rows if r['net'] < 0],
            key=lambda r: r['net']
        )
        result['loss_count'] = len(losses)
        result['loss_total'] = round(abs(sum(r['net'] for r in losses)))
        result['loss_days'] = [
            {
                'label': self._label(r['date']),
                'loss': round(abs(r['net'])),
            }
            for r in losses[:3]
        ]

        # Best and worst day
        if len(rows) >= 2:
            best = max(rows, key=lambda r: r['net'])
            worst = min(rows, key=lambda r: r['net'])
            result['best'] = {
                'label': self._label(best['date']),
                'net': round(best['net']),
            }
            if worst['date'] != best['date']:
                result['worst'] = {
                    'label': self._label(worst['date']),
                    'net': round(worst['net']),
                }

        # Expense spikes (at least double the average day)
        if len(rows) >= 5:
            avg_exp = mean(r['expenses'] for r in rows)
            if avg_exp > 0:
                spikes = sorted(
                    [r for r in rows if r['expenses'] >= 2 * avg_exp],
                    key=lambda r: r['expenses'],
                    reverse=True
                )[:3]
                result['spikes'] = [
                    {
                        'label': self._label(r['date']),
                        'amount': round(r['expenses']),
                    }
                    for r in spikes
                ]
                result['avg_expenses'] = round(avg_exp)

        # Weekday pattern (needs 14+ days)
        if len(rows) >= 14:
            groups = {}
            for r in rows:
                groups.setdefault(r['date'].weekday(), []).append(r['net'])
            averages = {
                wd: mean(vals)
                for wd, vals in groups.items()
                if len(vals) >= 2
            }
            if len(averages) >= 3:
                best_wd = max(averages, key=averages.get)
                worst_wd = min(averages, key=averages.get)
                if best_wd != worst_wd:
                    result['weekday'] = {
                        'best': WEEKDAYS[best_wd],
                        'best_avg': round(averages[best_wd]),
                        'worst': WEEKDAYS[worst_wd],
                        'worst_avg': round(averages[worst_wd]),
                    }

        return result