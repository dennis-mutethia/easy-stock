from datetime import datetime, date, timedelta


class StatementInsights:
    CREDIT_WARNING_PCT = 20

    def __init__(self, statement_service):
        # Reuses StatementOfAccount.fetch for the previous period
        self.service = statement_service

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

    def _rows(self, statements):
        rows = []
        for s in statements:
            d = self._to_date(s.date)
            if d is None:
                continue
            rows.append({
                'date': d,
                'sales': self._num(s.sales),
                'purchases': self._num(s.purchases),
                'expenses': self._num(s.expenses),
                'paid': self._num(s.paid_debts),
                'new': self._num(s.new_debts),
            })
        return rows

    @staticmethod
    def _totals(rows):
        sales = sum(r['sales'] for r in rows)
        purchases = sum(r['purchases'] for r in rows)
        expenses = sum(r['expenses'] for r in rows)
        paid = sum(r['paid'] for r in rows)
        new = sum(r['new'] for r in rows)
        money_in = sales + paid
        money_out = purchases + expenses + new
        return {
            'sales': sales,
            'purchases': purchases,
            'expenses': expenses,
            'paid': paid,
            'new': new,
            'money_in': money_in,
            'money_out': money_out,
            'net': money_in - money_out,
        }

    def _previous(self, start, end, current):
        span = (end - start).days + 1
        if span <= 0 or span > 366:
            return None

        prev_end = start - timedelta(days=1)
        prev_start = prev_end - timedelta(days=span - 1)

        rows = self._rows(self.service.fetch(
            prev_start.strftime('%Y-%m-%d'),
            prev_end.strftime('%Y-%m-%d')
        ))
        if not rows:
            return None

        t = self._totals(rows)
        sales_change = None
        if t['sales'] > 0:
            sales_change = round(
                (current['sales'] - t['sales']) / t['sales'] * 100
            )

        return {
            'from': prev_start.strftime('%d %b'),
            'to': prev_end.strftime('%d %b'),
            'net': round(t['net']),
            'sales': round(t['sales']),
            'sales_change_pct': sales_change,
        }

    def build(self, from_date, to_date, statements):
        rows = self._rows(statements)
        if not rows:
            return None

        start = datetime.strptime(from_date, '%Y-%m-%d').date()
        end = datetime.strptime(to_date, '%Y-%m-%d').date()

        t = self._totals(rows)
        out = t['money_out']

        credit_pct = self._pct(t['new'], t['sales'])

        result = {
            'days': len(rows),
            'money_in': round(t['money_in']),
            'money_out': round(out),
            'net': round(t['net']),
            'sales': round(t['sales']),
            'credit_given': round(t['new']),
            'collected': round(t['paid']),
            'credit_pct': credit_pct,
            'credit_high': (
                t['new'] > 0 and credit_pct >= self.CREDIT_WARNING_PCT
            ),
            'debt_change': round(t['new'] - t['paid']),
            'out_purchases_pct': self._pct(t['purchases'], out),
            'out_expenses_pct': self._pct(t['expenses'], out),
            'out_credit_pct': self._pct(t['new'], out),
            'restock_pct': self._pct(t['purchases'], t['sales']),
            'prev': None,
            'negative_days': [],
            'negative_count': 0,
        }

        # Previous period of the same length
        try:
            result['prev'] = self._previous(start, end, t)
        except Exception as e:
            print(f"Statement previous-period error: {e}")

        # Days that drained cash
        negatives = []
        for r in rows:
            net = (
                r['sales'] + r['paid']
                - r['purchases'] - r['expenses'] - r['new']
            )
            if net >= 0:
                continue
            drivers = {
                'restocking': r['purchases'],
                'expenses': r['expenses'],
                'credit sales': r['new'],
            }
            negatives.append({
                'label': self._label(r['date']),
                'amount': round(abs(net)),
                'driver': max(drivers, key=drivers.get),
            })
        negatives.sort(key=lambda n: n['amount'], reverse=True)
        result['negative_count'] = len(negatives)
        result['negative_days'] = negatives[:3]

        return result