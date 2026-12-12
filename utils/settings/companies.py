import time

from flask import redirect, render_template, request, url_for
from flask_login import current_user

from utils.helper import Helper
from utils.our_packages import OurPackages
from utils.settings.company_shops import CompanyShops
from utils.settings.my_shops import MyShops

class Company():
    def __init__(self, id, name, phone, created_at, license_id, license_key, expires_at, package, validity, color, agent_name=None, agent_code=None):
        self.id = id
        self.name = name
        self.phone = phone
        self.created_at = created_at
        self.license_id = license_id
        self.license_key = license_key
        self.expires_at = expires_at
        self.package = package
        self.validity = validity
        self.color = color
        self.agent_name = agent_name
        self.agent_code = agent_code
        
class Companies():
    def __init__(self, db): 
        self.db = db
            
    def fetch(self):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cursor:
            query = """
            SELECT 
               c.id as company_id, 
               c.name as company, 
               u.phone, 
               DATE(c.created_at),
               l.id as license_id, 
               l.key, 
               DATE(l.expires_at), 
               p.name as package,
              EXTRACT(DAY FROM (l.expires_at - CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Nairobi')) as validity,
               p.color,
               ag.name as agent_name,
               ag.referral_code as agent_code
            FROM companies c
            LEFT JOIN users u ON u.id = c.created_by
            JOIN licenses l ON l.id = c.license_id
            JOIN packages p ON p.id = l.package_id
            LEFT JOIN agent_referrals ar ON ar.company_id = c.id
            LEFT JOIN agents ag ON ag.id = ar.agent_id
            ORDER BY c.name
            """
            #params = [current_user.company.id]
            
            cursor.execute(query)
            data = cursor.fetchall()
            companies = []
            for datum in data:   
                companies.append(Company(datum[0], datum[1], datum[2], datum[3], datum[4], datum[5], datum[6], datum[7], datum[8], datum[9], datum[10], datum[11]))

            return companies 
       
    def update(self, id, name):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cursor:
            query = """
            UPDATE companies 
            SET name = %s, updated_at=CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Nairobi', updated_by = %s 
            WHERE id = %s       
            """
            cursor.execute(query, (name.upper(), current_user.id, id))
            self.db.conn.commit()
            
    def access_shop(self, shop_id):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cursor:
            query = """
            UPDATE users
            SET shop_id = %s
            WHERE id = %s
            """
            cursor.execute(query, (shop_id,current_user.id))
            self.db.conn.commit()
                
    def delete(self, id):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cursor:
            query = "DELETE FROM companies WHERE id = %s"
            cursor.execute(query, (id,))
            self.db.conn.commit()
            
            query = "DELETE FROM licenses WHERE id = (SELECT license_id FROM companies WHERE id = %s)"
            cursor.execute(query, (id,))
            self.db.conn.commit()
            
            shops = CompanyShops(self.db).fetch_shops(id)
            for shop in shops:
                MyShops(self.db).delete(shop.id)
                    
    def __call__(self):   
        toastr_message = None             
        toastr_error = None
        if request.method == 'POST':       
            if request.form['action'] == 'edit':  
                id = request.form['id']
                name = request.form['name'] 
                
                self.update(id, name)
                toastr_message = f'{name} Updated Successfully'

                # Optional: credit (or re-credit) the company to a referral agent
                referral_code = self.db.clean_referral_code(request.form.get('referral_code'))
                current = self.db._fetch_one("SELECT referral_code FROM agent_referrals WHERE company_id = %s", (id,))
                if referral_code and not (current and current[0].upper() == referral_code):   # unchanged -> nothing to do
                    agent = self.db.set_company_referral(id, referral_code)
                    if agent:
                        toastr_message += f'. Referred by {agent[1]} ({agent[2]})'
                    else:
                        toastr_error = f'Referral code {referral_code} was not found or the agent is not active. Referral not changed.'
                                
            elif request.form['action'] == 'renew':
                id = request.form['id']
                package_id = request.form['package_id']
                self.db.update_license(id, package_id)
                toastr_message = 'License Renewed Successfully'

                # Payment received -> log it so the referring agent (if any) earns commission
                if request.form.get('record_payment'):
                    try:
                        package = self.db.get_package_by_id(package_id)
                        company_id = self.db.get_company_id_by_license(id)
                        reference = request.form.get('payment_ref', '').strip().upper() or f'MANUAL-{id}-{int(time.time())}'
                        if package and company_id and package.pay and package.pay > 0:
                            recorded = self.db.record_subscription_payment(company_id, id, package.id, package.pay, reference)
                            if recorded is None:
                                toastr_error = f'Payment code {reference} was already recorded, so no new payment was logged.'
                    except Exception as e:
                        print(f'record payment error: {e}')
                        toastr_error = 'License renewed, but the payment could not be logged for agent commission.'
                                
            elif request.form['action'] == 'access':
                shop_id = request.form['id']
                self.access_shop(shop_id)
                return redirect(url_for('dashboard'))
                    
            elif request.form['action'] == 'delete':
                company_id = request.form['company_id']
                self.delete(company_id)
                toastr_message = 'Company Deleted Successfully'
        
        companies = self.fetch() 
        packages = OurPackages(self.db).fetch_packages()
            
        return render_template('settings/companies.html', page_title='Companies', helper=Helper(),
                               companies=companies, packages=packages, toastr_message=toastr_message,
                               toastr_error=toastr_error )
