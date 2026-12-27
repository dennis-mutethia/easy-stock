from flask import render_template, request
from flask_login import current_user

from utils.entities import User, UserLevel
from utils.helper import Helper
from utils.settings.my_shops import MyShops
from utils.waha import WAHA


PLAY_STORE_URL = (
    'https://play.google.com/store/apps/details?id=co.median.android.zejpmj'
)
WALKTHROUGH_URL = 'https://youtu.be/21iwK5S2hV0'
SUPPORT_LINE = 'Need help? Call 0105 56 55 32 or email info@easystock.co.ke'


class SystemUsers():
    def __init__(self, db):
        self.db = db

    def _build_user(self, data):
        user_level = self.get_user_level_id(data[3])
        shop = MyShops(self.db).get_by_id(data[4])
        company = self.db.get_company_by_id(shop.company_id)
        license = self.db.get_license_by_id(company.license_id)
        return User(data[0], data[1], data[2], user_level, shop, company, license)

    def fetch(self):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cursor:
            query = """
            SELECT id, name, phone, user_level_id, shop_id
            FROM users
            WHERE shop_id IN(
                SELECT id FROM shops WHERE company_id = %s
            )
            """
            cursor.execute(query, (current_user.company.id,))
            data = cursor.fetchall()
            return [self._build_user(datum) for datum in data]

    def get_by_id(self, id):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cursor:
            query = """
            SELECT id, name, phone, user_level_id, shop_id
            FROM users
            WHERE id = %s
            """
            cursor.execute(query, (id,))
            data = cursor.fetchone()
            return self._build_user(data) if data else None

    def get_by_phone(self, phone):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cursor:
            query = """
            SELECT id, name, phone, user_level_id, shop_id
            FROM users
            WHERE phone = %s
            """
            cursor.execute(query, (phone,))
            data = cursor.fetchone()
            return self._build_user(data) if data else None

    def authenticate(self, phone, password):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cursor:
            query = """
            SELECT id, name, phone, user_level_id, shop_id
            FROM users
            WHERE phone = %s AND password = %s
            """
            cursor.execute(query, (phone, Helper().hash_password(password)))
            data = cursor.fetchone()
            return self._build_user(data) if data else None

    def add(self, name, phone, user_level_id, shop_id, password):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cursor:
            query = """
            INSERT INTO users(name, phone, user_level_id, shop_id, password, created_at, created_by)
            VALUES(%s, %s, %s, %s, %s, NOW(), 0)
            ON CONFLICT (phone)
                DO UPDATE SET
                    name=%s,
                    user_level_id=%s,
                    shop_id=%s,
                    updated_at=NOW()
            RETURNING id
            """
            cursor.execute(query, (name.upper(), phone, user_level_id, shop_id, Helper().hash_password(password), name.upper(), user_level_id, shop_id))
            user_id = cursor.fetchone()[0]
            self.db.conn.commit()
            return user_id

    def update(self, user_id, name, phone, user_level_id, shop_id, password):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cursor:
            query = """
            UPDATE users
            SET name = %s, phone = %s, user_level_id = %s, shop_id = %s, updated_by = %s, updated_at=NOW()
            """
            params = [name.upper(), phone, user_level_id, shop_id, current_user.id]
            if password is not None:
                query = query + ", password = %s"
                params.append(Helper().hash_password(password))

            query = query + " WHERE id=%s"
            params.append(user_id)

            cursor.execute(query, tuple(params))
            self.db.conn.commit()

    def reset_password(self, phone, password, updated_by):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cursor:
            query = """
            UPDATE users
            SET password = %s, updated_by = %s, updated_at=NOW()
            WHERE phone = %s
            """
            params = [Helper().hash_password(password), updated_by, phone]
            cursor.execute(query, tuple(params))
            self.db.conn.commit()

    def delete(self, id):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cursor:
            query = """
            DELETE FROM users
            WHERE id=%s
            """
            cursor.execute(query, (id,))
            self.db.conn.commit()

    def fetch_user_levels(self):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cursor:
            query = """
            SELECT id, name, level, description
            FROM user_levels
            ORDER BY id
            """
            cursor.execute(query)
            data = cursor.fetchall()
            return [UserLevel(d[0], d[1], d[2], d[3]) for d in data]

    def get_user_level_id(self, id):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cursor:
            query = """
            SELECT id, name, level, description
            FROM user_levels
            WHERE id = %s
            """
            cursor.execute(query, (id,))
            data = cursor.fetchone()
            if data:
                return UserLevel(data[0], data[1], data[2], data[3])
            return None

    # ---------- Helpers ----------

    def _normalize_phone(self, phone):
        """Normalize Kenyan phone numbers to 07XXXXXXXX (same as login)."""
        digits = ''.join(filter(str.isdigit, str(phone or '')))

        if len(digits) < 9:
            return None

        return '0' + digits[-9:]

    def _company_owns_shop(self, shop_id):
        return bool(self.db._fetch_one(
            "SELECT 1 FROM shops WHERE id = %s AND company_id = %s",
            (shop_id, current_user.company.id)
        ))

    def _company_user(self, column, value):
        """Return the user only if they belong to the admin's company."""
        # column is only ever 'id' or 'phone', set in this file
        user = (
            self.get_by_id(value) if column == 'id'
            else self.get_by_phone(value)
        )

        if user and user.company.id == current_user.company.id:
            return user

        return None

    # ---------- WhatsApp notifications ----------

    def _send_whatsapp(self, phone, message):
        """Send a WhatsApp message. A failure never blocks the action."""
        try:
            WAHA().send_text(f"254{phone[-9:]}", message)
            return True
        except Exception as e:
            print(f"User notification error: {e}")
            return False

    def _send_new_user_message(self, name, phone):
        company_name = current_user.company.name

        message = (
            f"*Welcome to EasyStock, {name.strip()}!* 🎉\n\n"
            f"*{current_user.name}*, the admin of *{company_name}*, "
            "has added you as a user.\n\n"
            "🔐 *Your login details:*\n"
            f"Phone: *{phone}*\n"
            f"Password: *{phone}*\n\n"
            "Your password is your phone number. Please change it in "
            "Account Profile after your first login.\n\n"
            "📲 *Get the Android app:*\n"
            f"{PLAY_STORE_URL}\n\n"
            "▶️ *Watch how it works:*\n"
            f"{WALKTHROUGH_URL}\n\n"
            f"{SUPPORT_LINE}"
        )

        return self._send_whatsapp(phone, message)

    def _send_password_reset_message(self, name, phone):
        company_name = current_user.company.name

        message = (
            "*EasyStock Password Reset*\n\n"
            f"Hello {name}, your password was reset by "
            f"*{current_user.name}* of *{company_name}*.\n\n"
            "🔐 *Your new login details:*\n"
            f"Phone: *{phone}*\n"
            f"Password: *{phone}*\n\n"
            "Please change it in Account Profile after you log in.\n\n"
            "📲 *Android app:*\n"
            f"{PLAY_STORE_URL}\n\n"
            f"{SUPPORT_LINE}"
        )

        return self._send_whatsapp(phone, message)

    # ---------- Admin actions ----------

    def _handle_add(self):
        name = request.form['name'].strip()
        phone = self._normalize_phone(request.form['phone'])
        user_level_id = request.form['user_level_id']
        shop_id = request.form['shop_id']

        if not phone:
            return 'Please enter a valid phone number.', None

        if not self._company_owns_shop(shop_id):
            return 'Please select one of your shops.', None

        # Stops an existing account being silently moved to this shop
        if self.db._fetch_one("SELECT 1 FROM users WHERE phone = %s", (phone,)):
            return 'That phone number is already registered.', None

        self.add(name, phone, user_level_id, shop_id, password=phone)

        if self._send_new_user_message(name, phone):
            return None, 'User added and login details sent on WhatsApp.'

        return None, (
            'User added, but the WhatsApp message failed. '
            'Please share the login details with them.'
        )

    def _handle_edit(self):
        user_id = request.form['id']
        name = request.form['name'].strip()
        phone = self._normalize_phone(request.form['phone'])
        user_level_id = request.form['user_level_id']
        shop_id = request.form['shop_id']

        if not phone:
            return 'Please enter a valid phone number.', None

        if not self._company_user('id', user_id) or not self._company_owns_shop(shop_id):
            return 'User or shop not found.', None

        if self.db._fetch_one(
            "SELECT 1 FROM users WHERE phone = %s AND id <> %s",
            (phone, user_id)
        ):
            return 'That phone number belongs to another user.', None

        self.update(user_id, name, phone, user_level_id, shop_id, password=None)
        return None, 'User updated.'

    def _handle_reset_password(self):
        stored_phone = request.form['phone']
        user = self._company_user('phone', stored_phone)

        if not user:
            return 'User not found.', None

        phone = self._normalize_phone(stored_phone)

        if phone != stored_phone:
            return (
                "Edit this user to correct their phone number, "
                "then reset the password."
            ), None

        self.reset_password(phone, phone, current_user.id)

        if self._send_password_reset_message(user.name, phone):
            return None, 'Password reset and the user notified on WhatsApp.'

        return None, (
            'Password reset to their phone number, but the WhatsApp '
            'message failed. Please tell them.'
        )

    def _handle_delete(self):
        user_id = request.form['id']

        if not self._company_user('id', user_id):
            return 'User not found.', None

        self.delete(user_id)
        return None, 'User deleted.'

    def __call__(self):
        error = None
        message = None

        if request.method == 'POST':
            handlers = {
                'add': self._handle_add,
                'edit': self._handle_edit,
                'reset_password': self._handle_reset_password,
                'delete': self._handle_delete
            }
            handler = handlers.get(request.form.get('action'))

            if handler:
                error, message = handler()

        users = self.fetch()
        user_levels = self.fetch_user_levels()
        company_shops = self.db.get_company_shops()

        return render_template(
            'settings/system-users.html',
            page_title='System Users',
            helper=Helper(),
            users=users,
            user_levels=user_levels,
            company_shops=company_shops,
            error=error,
            message=message
        )
