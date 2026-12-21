import pytz
from datetime import datetime, timedelta
from flask import render_template, request
from flask_login import current_user

from utils.entities import Profit
from utils.helper import Helper
from utils.reports.profit_insights import ProfitInsights

class ProfitReport():
    def __init__(self, db): 
        self.db = db

    def fetch(self, from_date, to_date):
        self.db.ensure_connection()
        with self.db.conn.cursor() as cursor:
            query = """                       
            WITH all_stock AS (
                SELECT 
                    s.stock_date, 
                    s.product_id, 
                    CASE 
                        WHEN s.opening = 'Nan' THEN 0 
                        ELSE s.opening 
                    END AS opening,
                    CASE 
                        WHEN s.additions = 'Nan' THEN 0 
                        ELSE s.additions 
                    END AS additions,
                    s.purchase_price,
                    s.selling_price
                FROM stock s
                INNER JOIN products p 
                    ON p.id=s.product_id
                WHERE s.shop_id = %s 
                    AND DATE(stock_date) BETWEEN DATE(%s) AND DATE(%s) + 1
            ),
            sales AS(
                SELECT 
                    today.stock_date AS report_date, 
                    today.purchase_price,
                    today.selling_price,
                    (today.opening + today.additions - tomorrow.opening) AS sold
                FROM all_stock AS today
                INNER JOIN all_stock AS tomorrow 
                    ON tomorrow.product_id = today.product_id
                    AND DATE(tomorrow.stock_date) = DATE(today.stock_date) + 1
            ),
            totals AS(
                SELECT 
                    report_date, 
                    SUM(sold*selling_price) AS total_sales, 
                    SUM(sold*purchase_price) AS total_cost
                FROM sales  
                GROUP BY report_date
            ),
            exp AS(
                SELECT date, SUM(amount) total_expenses
                FROM expenses
                WHERE shop_id = %s
                GROUP BY date
            )
            SELECT COALESCE(report_date, date), COALESCE(total_sales,0), COALESCE(total_cost,0), COALESCE(total_expenses,0) AS total_expenses
            FROM totals
            LEFT JOIN exp ON exp.date=totals.report_date   
            WHERE total_sales > 0 OR total_expenses>0
            ORDER BY report_date     
            """
            params = [current_user.shop.id, from_date, to_date, current_user.shop.id]

            cursor.execute(query, tuple(params))
            data = cursor.fetchall()
            profits = []
            for datum in data:                
                profits.append(Profit(datum[0], datum[1], datum[2], datum[3]))

            return profits 

    def __call__(self):        
        yesterday = datetime.now(pytz.timezone("Africa/Nairobi")) - timedelta(days=1)
        max_date = yesterday.strftime('%Y-%m-%d')
        from_date = datetime.now(pytz.timezone("Africa/Nairobi")).replace(day=1).strftime('%Y-%m-%d')
        to_date = max_date

        if request.method == 'GET':   
            try:    
                from_date = request.args.get('from_date', from_date)
                to_date = request.args.get('to_date', to_date)
            except Exception as e:
                print(f"An error occurred: {e}")               

        # Validate dates.
        try:
            datetime.strptime(from_date, '%Y-%m-%d')
            datetime.strptime(to_date, '%Y-%m-%d')
        except (ValueError, TypeError):
            return "Invalid date", 400

        profits = self.fetch(from_date, to_date) 

        # Insights must never break the report.
        try:
            insights = ProfitInsights(self).build(
                from_date,
                to_date,
                profits
            )
        except Exception as e:
            print(f"Profit insights error: {e}")
            insights = None

        return render_template('reports/profit-report.html', page_title='Reports > Profit & Loss', helper=Helper(), menu='reports', sub_menu='profit_report',
                               profits=profits, insights=insights, from_date=from_date, to_date=to_date, max_date=max_date
                               )