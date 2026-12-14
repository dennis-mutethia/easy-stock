import time
from flask import jsonify, render_template, request
from flask_login import current_user

from utils.entities import Package
from utils.helper import Helper
from utils.stack_hero import StackHero


class OurPackages():
    def __init__(self, db): 
        self.db = db
    
    def fetch_packages(self):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, name, amount, description, color, validity, pay, offer
                FROM packages
                ORDER BY id
                """
            )
            return [Package(*row) for row in cursor.fetchall()]
        
                                     
    def record_payment(self, license_id, package_id, amount, reference):
        """Log the subscription so the referring agent (if any) earns commission.
        Never lets a logging problem undo a licence the customer has already paid for."""
        try:
            company_id = self.db.get_company_id_by_license(license_id)
            if company_id:
                self.db.record_subscription_payment(company_id, license_id, package_id, amount, reference)
        except Exception as e:
            print(f"record_payment error: {e}")

    def __call__(self):    
        if request.method == 'POST' and request.form.get('action') == 'pay':
            # Never trust the browser for money: price the package and pick the licence on the server.
            chosen_pkg = self.db.get_package_by_id(request.form['package_id'])
            if not chosen_pkg or not chosen_pkg.pay or chosen_pkg.pay <= 0:
                return jsonify({"success": False}), 200
            
            phone = request.form['phone']
            amount = int(chosen_pkg.pay)
            reference = f"{current_user.company.id}-{current_user.license.id}-{chosen_pkg.id}-{current_user.company.name}"
            StackHero().stk_push(phone, amount, reference)

            return jsonify({"success": True}), 200
                
        package  = self.db.get_package_by_id(current_user.license.package_id)
        packages = self.fetch_packages()
            
        return render_template(
            'packages.html',
            page_title='Our Packages',
            helper=Helper(),
            package=package,
            packages=packages
        )