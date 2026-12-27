
import pytz, os, uuid, psycopg2, time
from datetime import datetime, timedelta
from threading import local

from flask import g, has_app_context
from dotenv import load_dotenv
from flask_login import current_user

from utils.entities import Company, License, Package, PaymentMode, Shop

# Load once at module level, not per instantiation
load_dotenv()


class Db:
    PING_EVERY = 20
    CONNECT_TIMEOUT = 10

    def __init__(self):
        self.database_url = os.getenv('DATABASE_URL')
        self._local = local()
        self._state_key = f"db_connection_{id(self)}"

    def _connection_state(self, create=True):
        """Get a connection state isolated to this Flask context or thread."""
        if has_app_context():
            states = getattr(g, "_easystock_db_connections", None)

            if states is None:
                if not create:
                    return None
                states = {}
                g._easystock_db_connections = states

            if create:
                return states.setdefault(
                    self._state_key,
                    {"conn": None, "last_ok": 0.0}
                )

            return states.get(self._state_key)

        # Background scripts: use thread-local connections.
        states = getattr(self._local, "connections", None)

        if states is None:
            if not create:
                return None
            states = {}
            self._local.connections = states

        if create:
            return states.setdefault(
                self._state_key,
                {"conn": None, "last_ok": 0.0}
            )

        return states.get(self._state_key)

    @property
    def conn(self):
        """Backward-compatible connection accessor."""
        self.ensure_connection()
        return self._connection_state()["conn"]

    def _connect(self):
        state = self._connection_state()
        old_conn = state.get("conn")

        if old_conn is not None:
            try:
                old_conn.close()
            except Exception:
                pass

        if not self.database_url:
            raise RuntimeError(
                "DATABASE_URL environment variable is not configured"
            )

        conn = psycopg2.connect(
            self.database_url,
            connect_timeout=self.CONNECT_TIMEOUT
        )

        # Preserve existing behaviour in Step 1.
        conn.autocommit = True

        state["conn"] = conn
        state["last_ok"] = time.monotonic()

        return conn

    def ensure_connection(self):
        state = self._connection_state()
        conn = state.get("conn")

        if conn is None or conn.closed:
            self._connect()
            return

        if time.monotonic() - state["last_ok"] < self.PING_EVERY:
            return

        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")

            state["last_ok"] = time.monotonic()

        except psycopg2.Error:
            try:
                conn.close()
            except Exception:
                pass

            state["conn"] = None
            self._connect()

    def close_connection(self):
        """Close the current context's or thread's connection."""
        state = self._connection_state(create=False)

        if not state:
            return

        conn = state.get("conn")

        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

        state["conn"] = None
        state["last_ok"] = 0.0

        if has_app_context():
            states = getattr(g, "_easystock_db_connections", {})
            states.pop(self._state_key, None)
        else:
            states = getattr(self._local, "connections", {})
            states.pop(self._state_key, None)

    close = close_connection
    

    def _execute_write(self, query, params):
        """Execute INSERT/UPDATE and return the first column of the first row."""
        self.ensure_connection()
        with self.conn.cursor() as cursor:
            try:
                cursor.execute(query, params)
                self.conn.commit()
                row = cursor.fetchone()
                return row[0] if row else None
            except Exception as e:
                self.conn.rollback()
                print(f"Write error: {e}")
                raise

    def migration(self):
        self.ensure_connection()
        for filename in ("db_schema.sql", "db_data.sql"):
            with open(filename, "r") as f:
                sql_script = f.read()
            try:
                with self.conn.cursor() as cursor:
                    cursor.execute(sql_script)
                    self.conn.commit()
            except psycopg2.Error as e:
                self.conn.rollback()
                print(f"Error executing {filename}: {e}")
                raise

    def save_payment(self, bill_id, amount, payment_mode_id):
        return self._execute_write(
            """
            INSERT INTO payments(bill_id, amount, payment_mode_id, created_at, created_by)
            VALUES(%s, %s, %s, CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Nairobi', 0)
            RETURNING id
            """,
            (bill_id, amount, payment_mode_id)
        )

    def save_license(self, package, payment_id):
        return self._execute_write(
            """
            INSERT INTO licenses(key, package_id, payment_id, expires_at, created_at, created_by)
            VALUES(%s, %s, %s, CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Nairobi' + INTERVAL %s,
                   CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Nairobi', 0)
            RETURNING id
            """,
            (str(uuid.uuid4()), package.id, payment_id, f'+{package.validity} DAYS')
        )

    def _notify_license_renewal_admins(self, license_id, package):
        """
        Notify administrators belonging to shops under the renewed license.
        Best-effort: notification failures never affect the renewal.
        """
        try:
            admins = self._fetch_all(
                """
                SELECT DISTINCT u.phone, c.name
                FROM users u
                JOIN shops s ON s.id = u.shop_id
                JOIN companies c ON c.id = s.company_id
                WHERE c.license_id = %s
                  AND u.user_level_id <= 1
                  AND u.phone IS NOT NULL
                """,
                (license_id,)
            )

            if not admins:
                print(f"No administrators found for license {license_id}")
                return

            from utils.waha import WAHA
            waha = WAHA()

            for admin in admins:
                try:
                    raw_phone = str(admin[0])
                    phone = ''.join(filter(str.isdigit, raw_phone))

                    if len(phone) < 9:
                        print(f"Skipping invalid admin phone: {raw_phone}")
                        continue

                    recipient = f"254{phone[-9:]}"

                    message = (
                        "*EasyStock License Renewal Successful* 🎉\n\n"
                        "Your EasyStock subscription has been renewed successfully.\n\n"
                        f"*Company:* {admin[1]}\n"
                        f"*Package:* {package.name}\n"
                        f"*Validity:* {package.validity} days\n\n"
                        "Thank you for continuing to use EasyStock.\n"
                        "Keep managing your business with confidence!"
                    )

                    waha.send_text(recipient, message)

                    print(f"License renewal notification sent to {recipient}")

                except Exception as e:
                    print(
                        f"Failed to notify admin {admin[0]} "
                        f"about license {license_id}: {e}"
                    )

        except Exception as e:
            print(
                f"License renewal notification failed "
                f"for license {license_id}: {e}"
            )

    def update_license(self, license_id, package_id):
        """
        Legacy direct license update.
        Payment webhooks should use process_subscription_payment instead.
        """
        package = self.get_package_by_id(package_id)

        if not package:
            raise ValueError(f"Package {package_id} not found")

        updated_id = self._execute_write(
            """
            UPDATE licenses
            SET
                package_id = %s,
                expires_at = CASE
                    WHEN expires_at > CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Nairobi'
                    THEN expires_at + INTERVAL %s
                    ELSE CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Nairobi' + INTERVAL %s
                END,
                updated_at = CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Nairobi'
            WHERE id = %s
            RETURNING id
            """,
            (
                package_id,
                f'+{package.validity} DAYS',
                f'+{package.validity} DAYS',
                license_id
            )
        )

        if updated_id:
            self._notify_license_renewal_admins(license_id, package)

        return updated_id

    def process_subscription_payment(
        self, company_id, license_id, package_id, amount, reference
    ):
        """
        Atomically:
        1. Record the subscription payment.
        2. Run the existing commission trigger.
        3. Renew the license.

        Duplicate payment references do not renew the license.
        Admin notifications happen after the transaction commits.
        """
        package = self.get_package_by_id(package_id)

        if not package:
            raise ValueError(f"Package {package_id} not found")

        self.ensure_connection()

        with self.conn.cursor() as cursor:
            try:
                # Explicit transaction because this connection uses autocommit.
                cursor.execute("BEGIN")

                # Insert payment. Existing trigger awards the agent commission.
                cursor.execute(
                    """
                    INSERT INTO subscription_payments
                        (company_id, license_id, package_id, amount, reference)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (reference) DO NOTHING
                    RETURNING id
                    """,
                    (company_id, license_id, package_id, amount, reference)
                )

                payment_row = cursor.fetchone()

                # Duplicate receipt: no renewal and no commission.
                if not payment_row:
                    cursor.execute("COMMIT")
                    print(f"Duplicate subscription payment ignored: {reference}")
                    return None

                payment_id = payment_row[0]

                # Renew only after a new payment has been inserted.
                cursor.execute(
                    """
                    UPDATE licenses
                    SET
                        package_id = %s,
                        expires_at = CASE
                            WHEN expires_at > CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Nairobi'
                            THEN expires_at + INTERVAL %s
                            ELSE CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Nairobi' + INTERVAL %s
                        END,
                        updated_at = CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Nairobi'
                    WHERE id = %s
                    RETURNING id
                    """,
                    (
                        package_id,
                        f'+{package.validity} DAYS',
                        f'+{package.validity} DAYS',
                        license_id
                    )
                )

                updated_license = cursor.fetchone()

                if not updated_license:
                    raise ValueError(
                        f"License {license_id} not found. "
                        "Payment transaction cancelled."
                    )

                # Commit payment, commission trigger and license renewal together.
                cursor.execute("COMMIT")

            except Exception as e:
                try:
                    cursor.execute("ROLLBACK")
                except Exception:
                    pass

                print(f"Subscription payment processing error: {e}")
                raise

        # Notify admins only after successful commit.
        self._notify_license_renewal_admins(license_id, package)

        return payment_id

    def save_company(self, name, license_id, phone):
        return self._execute_write(
            """
            INSERT INTO companies(name, license_id, phone, created_at, created_by)
            VALUES(%s, %s, %s, CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Nairobi', 0)
            RETURNING id
            """,
            (name.upper(), license_id, phone)
        )

    def _fetch_one(self, query, params=()):
        """DRY helper for SELECT queries returning a single row."""
        self.ensure_connection()
        with self.conn.cursor() as cursor:
            cursor.execute(query, params)
            return cursor.fetchone()

    def _fetch_all(self, query, params=()):
        """DRY helper for SELECT queries returning multiple rows."""
        self.ensure_connection()
        with self.conn.cursor() as cursor:
            cursor.execute(query, params)
            return cursor.fetchall()

    def get_license_by_id(self, id):
        row = self._fetch_one(
            """
            SELECT id, key, package_id, DATE(expires_at),
                   expires_at > NOW(),
                   EXTRACT(DAY FROM (expires_at - NOW()))
            FROM licenses WHERE id = %s
            """,
            (id,)
        )
        return License(*row) if row else None

    def get_company_by_id(self, id):
        row = self._fetch_one(
            "SELECT id, name, license_id FROM companies WHERE id = %s",
            (id,)
        )
        return Company(*row) if row else None

    def get_company_shops(self):
        rows = self._fetch_all(
            """
            SELECT id, name, shop_type_id, company_id, location,
                   phone_1, phone_2, paybill, account_no, till_no
            FROM shops WHERE company_id = %s
            """,
            (current_user.company.id,)
        )
        return [Shop(*row) for row in rows]

    def get_package_by_id(self, id):
        row = self._fetch_one(
            """
            SELECT id, name, amount, description, color, validity, pay
            FROM packages WHERE id = %s
            """,
            (id,)
        )
        return Package(*row) if row else None

    def fetch_payment_modes(self):
        rows = self._fetch_all("SELECT id, name FROM payment_modes")
        return [PaymentMode(*row) for row in rows]

    def get_payment_mode_by_id(self, id):
        row = self._fetch_one(
            "SELECT id, name FROM payment_modes WHERE id = %s",
            (id,)
        )
        return PaymentMode(*row) if row else None

    def import_product_categories_template_data(self, shop_id, shop_type_id):
        self.ensure_connection()
        with self.conn.cursor() as cursor:
            query = """
            WITH source AS (
                SELECT name FROM product_categories WHERE shop_id = %s
            )
            INSERT INTO product_categories(name, shop_id, created_at, created_by)
            SELECT name, %s, CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Nairobi', %s
            FROM source
            """
            params = [0 - int(shop_type_id), shop_id, current_user.id]

            try:
                cursor.execute(query, tuple(params))
                self.conn.commit()
            except Exception as e:
                self.conn.rollback()
                print(f"Error loading product categories: {e}")

    def import_products_template_data(self, shop_id, shop_type_id):
        self.ensure_connection()
        with self.conn.cursor() as cursor:
            query = """
            WITH pc AS (
                SELECT id, name, shop_id FROM product_categories
            ),
            source AS (
                SELECT products.name, products.purchase_price, products.selling_price, pc_2.id AS category_id
                FROM products
                JOIN pc AS pc_1 ON pc_1.id = products.category_id
                JOIN pc AS pc_2 ON pc_2.name = pc_1.name AND pc_2.shop_id = %s
                WHERE products.shop_id = %s
            )
            INSERT INTO products(name, purchase_price, selling_price, category_id, shop_id, created_at, created_by)
            SELECT name, purchase_price, selling_price, category_id, %s,
                   CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Nairobi', %s
            FROM source
            """
            params = [shop_id, 0 - int(shop_type_id), shop_id, current_user.id]

            try:
                cursor.execute(query, tuple(params))
                self.conn.commit()
            except Exception as e:
                self.conn.rollback()
                print(f"Error loading products: {e}")

    # ------------------------------------------------------------------
    # Agents / referral programme
    # ------------------------------------------------------------------

    @staticmethod
    def clean_referral_code(code):
        """Referral codes are stored upper case."""
        return (code or '').strip().upper()

    def get_agent_by_code(self, code):
        """Returns (id, name, referral_code) of the ACTIVE agent owning the code, else None."""
        code = self.clean_referral_code(code)
        if not code:
            return None
        try:
            return self._fetch_one(
                """
                SELECT id, name, referral_code
                FROM agents
                WHERE UPPER(referral_code) = %s AND status = 'ACTIVE'
                """,
                (code,)
            )
        except Exception as e:
            print(f"get_agent_by_code error: {e}")
            return None

    def attach_referral(self, company_id, code):
        """Link a NEW company to the agent who referred it (first referral wins)."""
        agent = self.get_agent_by_code(code)
        if not agent:
            return None
        try:
            return self._execute_write(
                """
                INSERT INTO agent_referrals (agent_id, company_id, referral_code)
                VALUES (%s, %s, %s)
                ON CONFLICT (company_id) DO NOTHING
                RETURNING id
                """,
                (agent[0], company_id, agent[2])
            )
        except Exception as e:
            print(f"attach_referral error: {e}")
            return None

    def set_company_referral(self, company_id, code):
        """Admin: set or change the agent a company is credited to."""
        agent = self.get_agent_by_code(code)
        if not agent:
            return None
        self._execute_write(
            """
            INSERT INTO agent_referrals (agent_id, company_id, referral_code)
            VALUES (%s, %s, %s)
            ON CONFLICT (company_id)
            DO UPDATE SET agent_id = EXCLUDED.agent_id,
                          referral_code = EXCLUDED.referral_code
            RETURNING id
            """,
            (agent[0], company_id, agent[2])
        )
        return agent

    def get_company_id_by_license(self, license_id):
        row = self._fetch_one(
            "SELECT id FROM companies WHERE license_id = %s",
            (license_id,)
        )
        return row[0] if row else None

    def record_subscription_payment(self, company_id, license_id, package_id, amount, reference):
        """Record one payment. Existing trigger handles agent commission."""
        return self._execute_write(
            """
            INSERT INTO subscription_payments
                (company_id, license_id, package_id, amount, reference)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (reference) DO NOTHING
            RETURNING id
            """,
            (company_id, license_id, package_id, amount, reference)
        )

    def create_current_month_partition(self):
        self.ensure_connection()
        nairobi = pytz.timezone("Africa/Nairobi")
        current_date = datetime.now(nairobi).replace(day=1)
        next_month = (current_date + timedelta(days=31)).replace(day=1)
        partition_name = f"stock_{current_date.year}_{current_date.month:02d}"

        query = f"""
            CREATE TABLE IF NOT EXISTS {partition_name} PARTITION OF stock
            FOR VALUES FROM ('{current_date.strftime("%Y-%m-%d")}')
            TO ('{next_month.strftime("%Y-%m-%d")}');
        """
        with self.conn.cursor() as cursor:
            cursor.execute(query)
            self.conn.commit()
            print(f"Partition {partition_name} created.")
