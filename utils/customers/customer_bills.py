
import pytz
from datetime import datetime, timedelta
from decimal import Decimal

from flask import render_template, request, flash
from flask_login import current_user

from utils.entities import CustomerBillReport
from utils.helper import Helper
from utils.customers.customers import Customers
from utils.customers.customers import DuplicatePhoneError
from utils.customers.payments import Payments


class CustomerBills():
    def __init__(self, db):
        self.db = db
        self.customers = Customers(self.db)

    def fetch(self, from_date, to_date, bill_status, customer_id=0,
              customers=None, payment_modes=None):

        self.db.ensure_connection()

        end_date = (
            datetime.strptime(to_date, "%Y-%m-%d") + timedelta(days=1)
        ).strftime("%Y-%m-%d")

        query = """
            WITH filtered_bills AS (
                SELECT b.*
                FROM bills b
                WHERE
                    b.created_at >= %s
                    AND b.created_at < %s
                    AND b.shop_id = %s
                    AND b.total != 'Nan'
        """

        params = [from_date, end_date, current_user.shop.id]

        if bill_status == 1:
            query += " AND b.paid >= b.total"

        elif bill_status == 2:
            query += " AND b.paid < b.total"

        if customer_id > 0:
            query += " AND b.customer_id = %s"
            params.append(customer_id)

        query += """
            ),

            payment_summary AS (
                SELECT
                    p.bill_id,

                    SUM(p.amount) FILTER (
                        WHERE pm.name = 'CASH'
                    ) AS cash,

                    SUM(p.amount) FILTER (
                        WHERE pm.name = 'MPESA'
                    ) AS mpesa,

                    ARRAY_AGG(
                        DISTINCT DATE(p.created_at)
                        ORDER BY DATE(p.created_at)
                    ) AS payment_dates

                FROM payments p

                INNER JOIN payment_modes pm
                    ON pm.id = p.payment_mode_id

                INNER JOIN filtered_bills fb
                    ON fb.id = p.bill_id

                GROUP BY p.bill_id
            )

            SELECT
                b.id,
                b.total,
                b.paid,
                DATE(b.created_at) AS created_at,

                b.customer_id,
                c.name AS customer_name,
                c.phone AS customer_phone,

                b.created_by,
                u.name AS user_name,

                COALESCE(ps.cash, 0) AS cash,
                COALESCE(ps.mpesa, 0) AS mpesa,

                COALESCE(
                    ps.payment_dates,
                    ARRAY[]::date[]
                ) AS date_paid

            FROM filtered_bills b

            LEFT JOIN customers c
                ON c.id = b.customer_id

            LEFT JOIN users u
                ON u.id = b.created_by

            LEFT JOIN payment_summary ps
                ON ps.bill_id = b.id

            ORDER BY b.created_at DESC
        """

        with self.db.conn.cursor() as cursor:
            cursor.execute(query, tuple(params))
            data = cursor.fetchall()

        return [
            CustomerBillReport(
                row[0],   # id
                row[1],   # total
                row[2],   # paid
                row[3],   # created_at
                row[4],   # customer_id
                row[5],   # customer_name
                row[6],   # customer_phone
                row[7],   # user_id
                row[8],   # user_name
                row[9],   # cash
                row[10],  # mpesa
                row[11]   # date_paid
            )
            for row in data
        ]

    def get_bills_to_pay(self, customer_id, paid, lock=False):
        self.db.ensure_connection()

        paid = Decimal(str(paid))

        query = """
            SELECT id, total - paid AS bal
            FROM bills
            WHERE total != 'Nan'
              AND total > paid
              AND customer_id = %s
              AND shop_id = %s
            ORDER BY id
        """

        if lock:
            query += " FOR UPDATE"

        with self.db.conn.cursor() as cursor:
            cursor.execute(
                query,
                (customer_id, current_user.shop.id)
            )
            data = cursor.fetchall()

        bills = []

        for row in data:
            if paid <= 0:
                break

            balance = Decimal(str(row[1]))
            pay_amount = min(balance, paid)

            if pay_amount > 0:
                bills.append({
                    'id': row[0],
                    'pay_amount': pay_amount
                })

                paid -= pay_amount

        return bills

    def get_total_unpaid_bills(self, report_date):
        self.db.ensure_connection()

        with self.db.conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT COALESCE(SUM(total - paid), 0)
                FROM bills
                WHERE shop_id = %s
                  AND total != 'Nan'
                  AND DATE(created_at) <= %s
                """,
                (current_user.shop.id, report_date)
            )

            return cursor.fetchone()[0]

    def add(self, customer_id, bill_amount, bill_date):
        self.db.ensure_connection()

        try:
            with self.db.conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO bills(
                        customer_id,
                        total,
                        paid,
                        shop_id,
                        created_at,
                        created_by
                    )
                    VALUES(%s, %s, 0, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        customer_id,
                        bill_amount,
                        current_user.shop.id,
                        bill_date,
                        current_user.id
                    )
                )

                new_id = cursor.fetchone()[0]

            self.db.conn.commit()
            return new_id

        except Exception:
            self.db.conn.rollback()
            raise

    def update(self, id, customer_id, bill_amount):
        self.db.ensure_connection()

        try:
            with self.db.conn.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE bills
                    SET customer_id = %s,
                        total = %s,
                        updated_at = CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Nairobi',
                        updated_by = %s
                    WHERE id = %s
                      AND shop_id = %s
                    """,
                    (
                        customer_id,
                        bill_amount,
                        current_user.id,
                        id,
                        current_user.shop.id
                    )
                )

                if cursor.rowcount != 1:
                    raise ValueError("Bill not found.")

            self.db.conn.commit()

        except Exception:
            self.db.conn.rollback()
            raise

    def pay(self, id, paid, commit=True):
        self.db.ensure_connection()

        try:
            paid = Decimal(str(paid))

            with self.db.conn.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE bills
                    SET paid = paid + %s,
                        updated_at = CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Nairobi',
                        updated_by = %s
                    WHERE id = %s
                      AND shop_id = %s
                      AND total != 'Nan'
                      AND total >= paid + %s
                    """,
                    (
                        paid,
                        current_user.id,
                        id,
                        current_user.shop.id,
                        paid
                    )
                )

                if cursor.rowcount != 1:
                    raise ValueError(
                        f"Bill {id} not found or payment exceeds outstanding balance."
                    )

            if commit:
                self.db.conn.commit()

        except Exception:
            self.db.conn.rollback()
            raise

    def allocate_customer_payment(
        self,
        customer_id,
        amount_paid,
        payment_mode_id,
        date_paid
    ):
        self.db.ensure_connection()

        amount_paid = Decimal(str(amount_paid))

        if amount_paid <= 0:
            raise ValueError(
                "Payment amount must be greater than zero."
            )

        try:
            # Lock outstanding bills until transaction completes.
            bills = self.get_bills_to_pay(
                customer_id,
                amount_paid,
                lock=True
            )

            if not bills:
                raise ValueError(
                    "No outstanding bills found."
                )

            # Calculate total outstanding balance.
            total_balance = sum(
                (bill['pay_amount'] for bill in bills),
                Decimal('0')
            )

            if amount_paid > total_balance:
                raise ValueError(
                    f"Payment exceeds outstanding balance. "
                    f"Unallocated amount: {amount_paid - total_balance}"
                )

            payments = Payments(self.db)

            for bill in bills:

                # Insert payment without committing.
                payments.add(
                    bill['id'],
                    bill['pay_amount'],
                    payment_mode_id,
                    date_paid,
                    commit=False
                )

                # Update bill without committing.
                self.pay(
                    bill['id'],
                    bill['pay_amount'],
                    commit=False
                )

            # Commit everything together.
            self.db.conn.commit()

            return len(bills)

        except Exception:
            self.db.conn.rollback()
            raise

    def __call__(self):
        nairobi = pytz.timezone("Africa/Nairobi")
        now = datetime.now(nairobi)

        current_date = now.strftime('%Y-%m-%d')
        from_date = (now - timedelta(days=365)).strftime('%Y-%m-%d')
        to_date = current_date

        bill_status = 2
        customer_id = 0

        if request.method == 'POST':
            action = request.form.get('action')

            if action == 'assign_customer_bill':
                bill_id = int(request.form['bill_id'])
                bill_amount = int(request.form['bill_amount'])
                customer_id = int(request.form['customer_id'])
                bill_date = request.form['bill_date']

                if bill_id == 0:
                    self.add(
                        customer_id,
                        bill_amount,
                        bill_date
                    )
                else:
                    self.update(
                        bill_id,
                        customer_id,
                        bill_amount
                    )

            elif action == 'submit_payment':
                bill_id = int(request.form['bill_id'])

                amount_paid = Decimal(
                    request.form['amount_paid']
                )

                payment_mode_id = int(
                    request.form['payment_mode_id']
                )

                date_paid = request.form['date_paid']

                payments = Payments(self.db)

                try:
                    if bill_id > 0:

                        # Single bill payment.
                        # Both operations share one transaction.
                        payments.add(
                            bill_id,
                            amount_paid,
                            payment_mode_id,
                            date_paid,
                            commit=False
                        )

                        self.pay(
                            bill_id,
                            amount_paid,
                            commit=False
                        )

                        self.db.conn.commit()

                    else:

                        # Allocate payment across customer bills.
                        customer_id = int(
                            request.args.get(
                                'customer_id',
                                customer_id
                            )
                        )

                        self.allocate_customer_payment(
                            customer_id,
                            amount_paid,
                            payment_mode_id,
                            date_paid
                        )

                    flash(
                        'Payment recorded successfully.',
                        'success'
                    )

                except Exception as e:
                    self.db.conn.rollback()

                    print(
                        f"Customer payment error: {e}"
                    )

                    flash(
                        'Could not record payment. '
                        'No changes were saved.',
                        'error'
                    )

            elif action == 'add_new_customer':
                try:
                    self.customers.add(
                        request.form['name'],
                        request.form['phone']
                    )

                    flash(
                        'Customer added',
                        'success'
                    )

                except DuplicatePhoneError as e:
                    flash(str(e), 'error')

                except Exception as e:
                    print(
                        f"Error adding customer: {e}"
                    )

                    flash(
                        'Could not add customer. Please try again.',
                        'error'
                    )

        elif request.method == 'GET':
            try:
                from_date = request.args.get(
                    'from_date',
                    from_date
                )

                to_date = request.args.get(
                    'to_date',
                    to_date
                )

                bill_status = int(
                    request.args.get(
                        'bill_status',
                        bill_status
                    )
                )

                customer_id = int(
                    request.args.get(
                        'customer_id',
                        customer_id
                    )
                )

            except ValueError as e:
                print(
                    f"Error parsing query params: {e}"
                )

        customers = self.customers.fetch()
        payment_modes = self.db.fetch_payment_modes()

        bills = self.fetch(
            from_date,
            to_date,
            bill_status,
            customer_id,
            customers,
            payment_modes
        )

        grand_total = sum(
            (b.total for b in bills),
            Decimal('0')
        )

        grand_paid = sum(
            (b.paid for b in bills),
            Decimal('0')
        )

        cash_total = sum(
            (b.cash for b in bills),
            Decimal('0')
        )

        mpesa_total = sum(
            (b.mpesa for b in bills),
            Decimal('0')
        )

        return render_template(
            'customers/bills.html',
            page_title='Customer > Debts',
            helper=Helper(),
            menu='customers',
            sub_menu='customer_debts',
            customers=customers,
            payment_modes=payment_modes,
            bills=bills,
            current_date=current_date,
            bill_status=bill_status,
            from_date=from_date,
            to_date=to_date,
            customer_id=customer_id,
            grand_total=grand_total,
            grand_paid=grand_paid,
            cash_total=cash_total,
            mpesa_total=mpesa_total
        )
