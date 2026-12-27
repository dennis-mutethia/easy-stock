import random
import pytz
import secrets

from datetime import datetime
from flask import make_response, redirect, render_template, request, url_for
from flask_jwt_extended import (
    create_access_token,
    create_refresh_token,
    set_access_cookies,
    set_refresh_cookies
)
from flask_login import login_user

from daily_stock_loader import DailyStockLoader
from utils.settings.my_shops import MyShops
from utils.settings.system_users import SystemUsers
from utils.waha import WAHA


PLAY_STORE_URL = (
    'https://play.google.com/store/apps/details?id=co.median.android.zejpmj'
)
WALKTHROUGH_URL = 'https://youtu.be/21iwK5S2hV0'


class Login():

    def __init__(self, db):
        self.db = db

    def _normalize_phone(self, phone):
        """Normalize Kenyan phone numbers to 07XXXXXXXX."""
        digits = ''.join(filter(str.isdigit, str(phone or '')))

        if len(digits) < 9:
            return None

        return '0' + digits[-9:]

    def _redirect_with_jwt(self, user, endpoint):
        access_token = create_access_token(identity=str(user.id))
        refresh_token = create_refresh_token(identity=str(user.id))

        response = make_response(redirect(url_for(endpoint)))
        set_access_cookies(response, access_token)
        set_refresh_cookies(response, refresh_token)

        return response

    def login(self):
        phone = self._normalize_phone(request.form.get('phone'))
        password = request.form['password']

        if not phone:
            return self._render('login', error='Please enter a valid phone number.')

        user = SystemUsers(self.db).authenticate(phone, password)

        if user:
            login_user(user)

            endpoint = (
                'dashboard'
                if user.user_level.id in [0, 1]
                else 'stockTake'
            )

            return self._redirect_with_jwt(user, endpoint)

        return self._render(
            'login',
            error='Login failed! Phone & Password do not match or Phone does not exist.'
        )

    def _render(self, tab='login', error=None, message=None, **extra):
        shop_types = MyShops(self.db).fetch_shop_types()

        return render_template(
            'login.html',
            shop=None,
            shop_types=shop_types,
            error=error,
            message=message,
            tab=tab,
            **extra
        )

    def _send_welcome(self, name, phone, shop_name):
        """Send a WhatsApp welcome. A failure never blocks registration."""
        message = (
            f"*Welcome to EasyStock, {name.strip()}!* 🎉\n\n"
            f"*{shop_name.strip()}* is now set up.\n\n"
            "With EasyStock you can:\n"
            "✅ Do daily stock takes\n"
            "✅ Track sales, purchases and expenses\n"
            "✅ Follow up on bills\n"
            "✅ See your profit and reports with AI Insights\n\n"
            "📲 *Get the Android app:*\n"
            f"{PLAY_STORE_URL}\n\n"
            "▶️ *Watch how it works:*\n"
            f"{WALKTHROUGH_URL}\n\n"
            f"Log in with your phone number *{phone}* "
            "and the password you created.\n\n"
            "Need help? Call 0105 56 55 32 or email info@easystock.co.ke"
        )

        try:
            WAHA().send_text(f"254{phone[-9:]}", message)
        except Exception as e:
            print(f"Welcome message error: {e}")

    def register_page(self):
        """Stand-alone registration page."""
        if request.method == 'POST':
            return self.register()

        return self._render(
            'register',
            ref=self.db.clean_referral_code(request.args.get('ref'))
        )

    def register(self):
        form = request.form

        current_date = datetime.now(
            pytz.timezone("Africa/Nairobi")
        ).strftime('%Y-%m-%d')

        ref_code = self.db.clean_referral_code(
            form.get('referral_code')
        )

        error = None

        user_phone = self._normalize_phone(form.get('user_phone'))

        if not user_phone:
            error = 'Please enter a valid phone number.'

        elif len(form['user_password']) < 4:
            error = 'Password must be at least 4 characters.'

        elif (
            'confirm_password' in form
            and form['confirm_password'] != form['user_password']
        ):
            error = 'Passwords do not match.'

        elif self.db._fetch_one(
            "SELECT 1 FROM users WHERE phone = %s",
            (user_phone,)
        ):
            error = (
                'That phone number is already registered. '
                'Please log in, or use Forgot password.'
            )

        elif ref_code and not self.db.get_agent_by_code(ref_code):
            error = (
                f'Referral code {ref_code} was not found. '
                'Check it with your agent, or leave it blank.'
            )

        if error:
            return self._render(
                'register',
                error=error,
                ref=ref_code,
                form=form
            )

        # Create company structure
        package = self.db.get_package_by_id(1)
        payment_id = self.db.save_payment(0, 0, 4)
        license_id = self.db.save_license(package, payment_id)

        company_id = self.db.save_company(
            form['company_name'],
            license_id,
            user_phone
        )

        shop_id = MyShops(self.db).add(
            form['shop_name'],
            form['shop_type_id'],
            company_id,
            form['shop_location'],
            created_by=0
        )

        # Attach referring agent
        if ref_code:
            self.db.attach_referral(company_id, ref_code)

        # Create or update user
        system_users = SystemUsers(self.db)
        user = system_users.get_by_phone(user_phone)

        if user is None:
            user_id = system_users.add(
                form['user_name'],
                user_phone,
                1,
                shop_id,
                form['user_password']
            )

            user = system_users.get_by_id(user_id)

        else:
            system_users.update(
                user.id,
                form['user_name'],
                user_phone,
                1,
                shop_id,
                password=form['user_password']
            )

            user = system_users.get_by_id(user.id)

        # Seed shop data
        login_user(user)

        self.db.import_product_categories_template_data(
            shop_id,
            form['shop_type_id']
        )

        self.db.import_products_template_data(
            shop_id,
            form['shop_type_id']
        )

        DailyStockLoader().load(
            current_date,
            shop_id=shop_id
        )

        # Welcome the new user on WhatsApp
        self._send_welcome(
            form['user_name'],
            user_phone,
            form['shop_name']
        )

        return self._redirect_with_jwt(user, 'dashboard')

    def reset_password(self):
        phone = self._normalize_phone(request.form.get('phone'))

        if not phone:
            return self._render(
                'login',
                error='Please enter a valid phone number.'
            )

        # Check whether this phone number is registered
        user_exists = self.db._fetch_one(
            "SELECT 1 FROM users WHERE phone = %s",
            (phone,)
        )

        if not user_exists:
            return self._render(
                'login',
                error='No EasyStock account was found with that phone number.'
            )

        # Generate a temporary 4-digit password
        password = str(secrets.randbelow(9000) + 1000)

        message = (
            "*EasyStock Password Reset*\n\n"

            "Log in to your EasyStock account using this password.\n\n"
            f"Phone: *{phone}*\n"
            f"Password: *{password}*\n\n"
            "Once logged in, go to Account Profile and change your password.\n\n"
            "If you did not request this reset, please contact EasyStock support."
        )

        try:
            # Update the password using the existing hashing mechanism
            SystemUsers(self.db).reset_password(
                phone,
                password,
                0
            )

            # Send temporary password through WhatsApp
            WAHA().send_text(
                f"254{phone[-9:]}",
                message
            )

            return self._render(
                'login',
                message=(
                    'Your temporary password has been sent to your '
                    'WhatsApp number. Please check your WhatsApp.'
                )
            )

        except Exception as e:
            print(f"Password reset error: {e}")

            return self._render(
                'login',
                error=(
                    'We could not complete your password reset. '
                    'Please try again or contact EasyStock support.'
                )
            )

    def __call__(self):

        if request.method == 'POST':

            action = request.form.get('action')

            if action == 'register':
                return self.register()

            elif action == 'login':
                return self.login()

            elif action == 'reset_password':
                return self.reset_password()

        return self._render('login')
