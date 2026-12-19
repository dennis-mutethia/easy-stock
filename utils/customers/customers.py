import re

from flask import render_template, request, flash
from flask_login import current_user
from psycopg2 import errors

from utils.helper import Helper
from utils.entities import Customer


class DuplicatePhoneError(Exception):
    pass


def normalize_phone(phone):
    """Store phones as 07XXXXXXXX / 01XXXXXXXX."""
    digits = re.sub(r'\D', '', str(phone))
    if digits.startswith('254'):
        digits = '0' + digits[3:]
    elif not digits.startswith('0'):
        digits = '0' + digits
    return digits


class Customers():
    def __init__(self, db):
        self.db = db

    def fetch(self):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, name, phone
                FROM customers
                WHERE shop_id = %s
                ORDER BY name
                """,
                (current_user.shop.id,)
            )
            return [Customer(*row) for row in cursor.fetchall()]

    def fetch_by_id(self, id):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, name, phone
                FROM customers
                WHERE id = %s AND shop_id = %s
                """,
                (id, current_user.shop.id)
            )
            row = cursor.fetchone()
            return Customer(*row) if row else None

    def add(self, name, phone):
        phone = normalize_phone(phone)
        self.db.ensure_connection()
        try:
            with self.db.conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO customers(name, phone, shop_id, created_at, created_by)
                    VALUES(%s, %s, %s, CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Nairobi', %s)
                    RETURNING id
                    """,
                    (name.upper(), phone, current_user.shop.id, current_user.id)
                )
                new_id = cursor.fetchone()[0]
            self.db.conn.commit()
            return new_id
        except errors.UniqueViolation:
            self.db.conn.rollback()
            raise DuplicatePhoneError(f"A customer with phone {phone} already exists.")
        except Exception:
            self.db.conn.rollback()
            raise

    def update(self, id, name, phone):
        phone = normalize_phone(phone)
        self.db.ensure_connection()
        try:
            with self.db.conn.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE customers
                    SET name = %s, phone = %s,
                        updated_at = CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Nairobi',
                        updated_by = %s
                    WHERE id = %s AND shop_id = %s
                    """,
                    (name.upper(), phone, current_user.id, id, current_user.shop.id)
                )
            self.db.conn.commit()
        except errors.UniqueViolation:
            self.db.conn.rollback()
            raise DuplicatePhoneError(f"Another customer already uses phone {phone}.")
        except Exception:
            self.db.conn.rollback()
            raise

    def delete(self, id):
        self.db.ensure_connection()
        try:
            with self.db.conn.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM bills WHERE customer_id = %s AND shop_id = %s",
                    (id, current_user.shop.id)
                )
                cursor.execute(
                    "DELETE FROM customers WHERE id = %s AND shop_id = %s",
                    (id, current_user.shop.id)
                )
            self.db.conn.commit()
        except Exception:
            self.db.conn.rollback()
            raise

    def __call__(self):
        if request.method == 'POST':
            action = request.form.get('action')
            try:
                if action == 'add':
                    self.add(request.form['name'], request.form['phone'])
                    flash('Customer added', 'success')
                elif action == 'edit':
                    self.update(request.form['id'], request.form['name'], request.form['phone'])
                    flash('Customer updated', 'success')
                elif action == 'delete':
                    self.delete(request.form['customer_id'])
                    flash('Customer deleted', 'success')
            except DuplicatePhoneError as e:
                flash(str(e), 'error')

        return render_template(
            'customers/index.html',
            helper=Helper(),
            customers=self.fetch(),
            page_title='Customers'
        )