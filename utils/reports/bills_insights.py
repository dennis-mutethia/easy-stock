from datetime import datetime, date


class BillsInsights:
    FORMATS = (
        '%Y-%m-%d',
        '%d-%m-%Y',
        '%d/%m/%Y',
        '%d %b %Y',
        '%d-%b-%Y',
        '%b %d, %Y',
    )

    BUCKETS = (
        (0, 30, '0-30 days'),
        (31, 60, '31-60 days'),
        (61, 90, '61-90 days'),
        (91, None, 'Over 90 days'),
    )

    @classmethod
    def _to_date(cls, value):
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if not value:
            return None

        text = str(value).strip()
        candidates = (
            text,
            text[:10],
            ' '.join(text.split()[:3]),
        )
        for fmt in cls.FORMATS:
            for candidate in candidates:
                try:
                    return datetime.strptime(candidate, fmt).date()
                except ValueError:
                    continue
        return None

    @staticmethod
    def _num(value):
        try:
            return float(value or 0)
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _pct(part, whole):
        return round(part / whole * 100) if whole else 0

    def build(self, bills, today, top_n=3):
        if not bills:
            return None

        billed = collected = cash = mpesa = 0.0
        outstanding_total = 0.0
        by_customer = {}
        outstanding_bills = []

        for bill in bills:
            total = self._num(bill.total)
            paid = self._num(bill.paid)
            billed += total
            collected += paid
            cash += self._num(bill.cash)
            mpesa += self._num(bill.mpesa)

            balance = total - paid
            if balance <= 0:
                continue

            outstanding_total += balance
            name = bill.customer_name or 'Unknown'
            entry = by_customer.setdefault(
                name, {'name': name, 'amount': 0.0, 'bills': 0}
            )
            entry['amount'] += balance
            entry['bills'] += 1
            outstanding_bills.append(
                (name, balance, self._to_date(bill.created_at))
            )

        # Collections
        mode_total = cash + mpesa
        collection = {
            'billed': round(billed),
            'collected': round(collected),
            'rate': self._pct(collected, billed),
            'cash_pct': self._pct(cash, mode_total),
            'mpesa_pct': self._pct(mpesa, mode_total),
        }

        result = {
            'outstanding': round(outstanding_total),
            'bill_count': len(outstanding_bills),
            'customer_count': len(by_customer),
            'top': [],
            'top_share': 0,
            'aging': None,
            'overdue_amount': 0,
            'overdue_pct': 0,
            'oldest': None,
            'collection': collection,
        }

        if not outstanding_bills:
            return result

        # Biggest debtors
        top = sorted(
            by_customer.values(),
            key=lambda c: c['amount'],
            reverse=True
        )[:top_n]
        result['top'] = [
            {
                'name': c['name'],
                'amount': round(c['amount']),
                'bills': c['bills'],
                'pct': self._pct(c['amount'], outstanding_total),
            }
            for c in top
        ]
        result['top_share'] = self._pct(
            sum(c['amount'] for c in top),
            outstanding_total
        )

        # Ageing (only if most bill dates could be read)
        dated = [b for b in outstanding_bills if b[2] is not None]
        if len(dated) * 2 >= len(outstanding_bills):
            buckets = [
                {'label': label, 'low': low, 'high': high,
                 'amount': 0.0, 'count': 0}
                for low, high, label in self.BUCKETS
            ]
            oldest = None

            for name, balance, created in dated:
                days = max((today - created).days, 0)

                for bucket in buckets:
                    if days >= bucket['low'] and (
                        bucket['high'] is None or days <= bucket['high']
                    ):
                        bucket['amount'] += balance
                        bucket['count'] += 1
                        break

                if oldest is None or days > oldest['days']:
                    oldest = {
                        'name': name,
                        'days': days,
                        'amount': round(balance),
                    }

            dated_total = sum(b['amount'] for b in buckets)
            overdue = sum(
                b['amount'] for b in buckets if b['low'] >= 61
            )

            result['aging'] = [
                {
                    'label': b['label'],
                    'amount': round(b['amount']),
                    'count': b['count'],
                    'pct': self._pct(b['amount'], dated_total),
                }
                for b in buckets
                if b['amount'] > 0
            ]
            result['overdue_amount'] = round(overdue)
            result['overdue_pct'] = self._pct(overdue, dated_total)
            result['oldest'] = oldest

        return result