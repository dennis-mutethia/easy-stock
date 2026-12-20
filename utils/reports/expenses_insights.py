import re
from datetime import datetime, date, timedelta
from difflib import SequenceMatcher
from statistics import mean, median


class ExpensesInsights:
    SALARIES = 'SALARIES & WAGES'
    VAGUE = 'UNCLEAR NAMES'

    # (group label, keywords). Keywords of 4+ letters match the start
    # of a word (SALAR matches SALARY and SALARIES); shorter ones
    # must match the whole word. Add your own as you see new names.
    CATEGORIES = [
        ('ELECTRICITY', ['KPLC', 'TOKEN', 'POWER', 'STIMA', 'ELECTRIC']),
        ('RENT', ['RENT', 'KODI']),
        (SALARIES, ['SALAR', 'WAGE', 'PAYROLL', 'MSHAHARA']),
        ('TRANSPORT', ['FARE', 'TRANSPORT', 'FUEL', 'PETROL', 'DIESEL',
                       'MATATU', 'BODA', 'UBER', 'TAXI', 'DELIVER',
                       'USAFIRI']),
        ('AIRTIME & DATA', ['AIRTIME', 'BUNDLE', 'DATA', 'WIFI',
                            'INTERNET']),
        ('LICENSES & TAXES', ['LICEN', 'KRA', 'COUNTY', 'PERMIT', 'TAX',
                              'CESS', 'SBP']),
        ('SECURITY', ['SECURITY', 'ASKARI', 'GUARD', 'ULINZI', 'POLICE']),
        ('WATER', ['WATER', 'MAJI']),
        ('REPAIRS & MAINTENANCE', ['REPAIR', 'FIX', 'MAINTEN', 'FUNDI']),
        ('CLEANING', ['CLEAN', 'SOAP', 'DETERGENT', 'JIK', 'USAFI']),
        ('MEALS & TEA', ['LUNCH', 'MEAL', 'FOOD', 'CHAI', 'TEA',
                         'BREAKFAST', 'CHAKULA']),
        ('GAS & CHARCOAL', ['GAS', 'CHARCOAL', 'MKAA', 'FIREWOOD']),
        ('ICE & PACKAGING', ['ICE', 'PACKAG', 'CARRIER']),
        ('BANK & M-PESA CHARGES', ['CHARGE', 'WITHDRAW', 'BANK',
                                   'COMMISSION']),
        ('LOANS & DEBT', ['LOAN', 'DEBT', 'FULIZA', 'MKOPO']),
        ('SUBSCRIPTIONS & ENTERTAINMENT', ['DSTV', 'STARTIMES', 'ZUKU',
                                           'MUSIC', 'DJ', 'TV']),
    ]

    VAGUE_WORDS = ['MISC', 'OTHER', 'VARIOU', 'GENERAL', 'SUNDRY',
                   'MATUMIZI', 'EXPENSE', 'TEST', 'UNNAMED', 'ITEM']

    def __init__(self, expenses_service):
        # Reuses Expenses.fetch for the previous period
        self.service = expenses_service

    # ---------- small helpers ----------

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
    def _normalize(name):
        text = re.sub(r'[^A-Z0-9]+', ' ', str(name or '').upper())
        tokens = [t for t in text.split() if not t.isdigit()]
        return ' '.join(tokens)

    @staticmethod
    def _word_match(token, keyword):
        if len(keyword) < 4:
            return token == keyword
        return token.startswith(keyword)

    # ---------- grouping free-text names ----------

    def _category(self, norm):
        tokens = norm.split()

        for label, keywords in self.CATEGORIES:
            for token in tokens:
                for keyword in keywords:
                    if self._word_match(token, keyword):
                        return label

        if not tokens or all(
            any(self._word_match(t, k) for k in self.VAGUE_WORDS)
            for t in tokens
        ):
            return self.VAGUE

        return None

    @staticmethod
    def _similar(a, b):
        if a == b:
            return True
        ta, tb = set(a.split()), set(b.split())
        short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
        if short and short <= long_ and len(' '.join(short)) >= 4:
            return True
        return SequenceMatcher(None, a, b).ratio() >= 0.86

    def _group_map(self, weights):
        """
        weights: {normalized name: total amount}.
        Returns {normalized name: group label}.
        """
        mapping = {}
        reps = []
        for norm in sorted(weights, key=weights.get, reverse=True):
            category = self._category(norm)
            if category:
                mapping[norm] = category
                continue

            for rep in reps:
                if self._similar(norm, rep):
                    mapping[norm] = rep
                    break
            else:
                reps.append(norm)
                mapping[norm] = norm
        return mapping

    # ---------- data ----------

    def _rows(self, expenses):
        rows = []
        for e in expenses:
            d = self._to_date(e.date)
            amount = self._num(e.amount)
            if d is None or amount <= 0:
                continue
            rows.append({
                'date': d,
                'norm': self._normalize(e.name) or 'UNNAMED',
                'amount': amount,
            })
        return rows

    def _previous(self, start, end):
        span = (end - start).days + 1
        if span <= 0 or span > 366:
            return [], None, None

        prev_end = start - timedelta(days=1)
        prev_start = prev_end - timedelta(days=span - 1)
        rows = self._rows(self.service.fetch(
            prev_start.strftime('%Y-%m-%d'),
            prev_end.strftime('%Y-%m-%d')
        ))
        return rows, prev_start, prev_end

    @staticmethod
    def _group_totals(rows):
        groups = {}
        for r in rows:
            g = groups.setdefault(
                r['group'], {'amount': 0.0, 'count': 0, 'variants': {}}
            )
            g['amount'] += r['amount']
            g['count'] += 1
            g['variants'][r['norm']] = (
                g['variants'].get(r['norm'], 0) + r['amount']
            )
        return groups

    @staticmethod
    def _includes(name, variants, limit=3):
        ordered = sorted(variants, key=variants.get, reverse=True)
        return [v for v in ordered if v != name][:limit]

    # ---------- main ----------

    def build(self, from_date, to_date, expenses):
        rows = self._rows(expenses)
        if not rows:
            return None

        start = datetime.strptime(from_date, '%Y-%m-%d').date()
        end = datetime.strptime(to_date, '%Y-%m-%d').date()
        span = max((end - start).days + 1, 1)

        # Previous period of the same length
        prev_rows, prev_start, prev_end = [], None, None
        try:
            prev_rows, prev_start, prev_end = self._previous(start, end)
        except Exception as e:
            print(f"Expenses previous-period error: {e}")

        # Group names consistently across both periods
        weights = {}
        for r in rows + prev_rows:
            weights[r['norm']] = weights.get(r['norm'], 0) + r['amount']
        mapping = self._group_map(weights)
        for r in rows + prev_rows:
            r['group'] = mapping[r['norm']]

        total = sum(r['amount'] for r in rows)
        groups = self._group_totals(rows)

        result = {
            'total': round(total),
            'entries': len(rows),
            'days': len({r['date'] for r in rows}),
            'avg_per_day': round(total / span),
            'span': span,
            'prev': None,
            'top': [],
            'movers': [],
            'spikes': [],
            'avg_day': None,
            'large': [],
            'duplicates': [],
            'vague': None,
            'biggest': None,
        }

        # Previous period total
        prev_total = sum(r['amount'] for r in prev_rows)
        if prev_rows:
            result['prev'] = {
                'from': prev_start.strftime('%d %b'),
                'to': prev_end.strftime('%d %b'),
                'total': round(prev_total),
                'change_pct': (
                    round((total - prev_total) / prev_total * 100)
                    if prev_total > 0 else None
                ),
            }

        # Where the money went
        ranked = sorted(
            groups.items(), key=lambda kv: kv[1]['amount'], reverse=True
        )
        result['top'] = [
            {
                'name': name,
                'amount': round(g['amount']),
                'pct': self._pct(g['amount'], total),
                'count': g['count'],
                'includes': self._includes(name, g['variants']),
            }
            for name, g in ranked[:5]
        ]

        # What grew since the previous period
        if prev_rows and prev_total > 0:
            prev_groups = self._group_totals(prev_rows)
            movers = []
            for name, g in groups.items():
                before = prev_groups.get(name, {}).get('amount', 0.0)
                delta = g['amount'] - before
                if delta < 0.05 * total:
                    continue
                if before == 0:
                    movers.append({
                        'name': name,
                        'now': round(g['amount']),
                        'before': 0,
                        'pct': None,
                        'delta': round(delta),
                    })
                else:
                    pct = delta / before * 100
                    if pct >= 25:
                        movers.append({
                            'name': name,
                            'now': round(g['amount']),
                            'before': round(before),
                            'pct': round(pct),
                            'delta': round(delta),
                        })
            movers.sort(key=lambda m: m['delta'], reverse=True)
            result['movers'] = movers[:3]

        # Biggest single expense
        big = max(rows, key=lambda r: r['amount'])
        result['biggest'] = {
            'label': self._label(big['date']),
            'name': big['norm'],
            'amount': round(big['amount']),
        }

        # High expense days
        daily = {}
        top_entry = {}
        for r in rows:
            daily[r['date']] = daily.get(r['date'], 0) + r['amount']
            if (r['date'] not in top_entry
                    or r['amount'] > top_entry[r['date']]['amount']):
                top_entry[r['date']] = r

        if len(daily) >= 5:
            avg_day = mean(daily.values())
            result['avg_day'] = round(avg_day)
            spikes = sorted(
                [(d, v) for d, v in daily.items() if v >= 2 * avg_day],
                key=lambda x: x[1],
                reverse=True
            )[:3]
            result['spikes'] = [
                {
                    'label': self._label(d),
                    'amount': round(v),
                    'top_item': top_entry[d]['norm'],
                    'top_amount': round(top_entry[d]['amount']),
                }
                for d, v in spikes
            ]

        # Unusually large entries for their group
        by_group = {}
        for r in rows:
            by_group.setdefault(r['group'], []).append(r)

        large = []
        for name, entries in by_group.items():
            if len(entries) < 4 or name == self.VAGUE:
                continue
            usual = median(e['amount'] for e in entries)
            if usual <= 0:
                continue
            for e in entries:
                if e['amount'] >= 3 * usual:
                    large.append({
                        'label': self._label(e['date']),
                        'name': e['norm'],
                        'amount': round(e['amount']),
                        'usual': round(usual),
                    })
        large.sort(key=lambda x: x['amount'], reverse=True)
        result['large'] = large[:3]

        # Possible duplicates (same day, same group, same amount)
        seen = {}
        for r in rows:
            if r['group'] in (self.SALARIES, self.VAGUE):
                continue
            key = (r['date'], r['group'], round(r['amount'], 2))
            seen.setdefault(key, []).append(r)

        dupes = [
            {
                'label': self._label(key[0]),
                'name': entries[0]['norm'],
                'amount': round(key[2]),
                'times': len(entries),
            }
            for key, entries in seen.items()
            if len(entries) >= 2
        ]
        dupes.sort(key=lambda d: d['amount'] * d['times'], reverse=True)
        result['duplicates'] = dupes[:3]

        # Unclear names
        vague = groups.get(self.VAGUE)
        if vague:
            share = self._pct(vague['amount'], total)
            if share >= 15:
                result['vague'] = {
                    'pct': share,
                    'amount': round(vague['amount']),
                    'examples': self._includes(
                        '', vague['variants'], limit=3
                    ),
                }

        return result