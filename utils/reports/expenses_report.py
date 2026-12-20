import pytz
from datetime import datetime
from flask import render_template, request

from utils.expenses import Expenses
from utils.helper import Helper
from utils.reports.expenses_insights import ExpensesInsights

class ExpensesReport():
    def __init__(self, db): 
        self.db = db


    def __call__(self):
        current_date = datetime.now(pytz.timezone("Africa/Nairobi")).strftime('%Y-%m-%d')
        from_date = datetime.now(pytz.timezone("Africa/Nairobi")).replace(day=1).strftime('%Y-%m-%d')
        to_date = current_date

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

        expenses_service = Expenses(self.db)
        expenses = expenses_service.fetch(from_date, to_date) 

        # Insights must never break the report.
        try:
            insights = ExpensesInsights(expenses_service).build(
                from_date,
                to_date,
                expenses
            )
        except Exception as e:
            print(f"Expenses insights error: {e}")
            insights = None

        return render_template(
            'reports/expenses-report.html',
            page_title='Reports > Expenses',
            helper=Helper(), menu='reports',
            sub_menu='expenses_report',
            expenses=expenses, 
            insights=insights,
            from_date=from_date, 
            to_date=to_date, 
            current_date=current_date                               
        )