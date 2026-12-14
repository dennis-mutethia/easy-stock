import logging
import os

from dotenv import load_dotenv
from flask import request, jsonify

load_dotenv()

# Configure logging for debugging and monitoring
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def mpesa(db):
    try:
        if request.method == 'POST':
            payload = request.get_json()
            logger.info(payload)
           
            data = payload.get("data", {})                                 
            status = data.get("status", None)               
            
            if status and status == "success":
                amount = data.get("amount")
                mpesa_receipt = data.get("mpesa_receipt")
                reference = data.get("reference").split("-")
                company_id = reference[0]
                license_id = reference[1]
                package_id = reference[2]
                              
                db.update_license(license_id, package_id)
                db.record_subscription_payment(company_id, license_id, package_id, amount, mpesa_receipt)

            return jsonify({
                'status': 'success',
                'code': 200,
                'message': 'Webhook received and processed successfully'
            }), 200

        elif request.method == 'GET':
            return jsonify({
                'status': 'fail',
                'code': 405,
                'message': 'Not Supported'
            }), 405

    except Exception as e:
        # Handle any errors
        logger.error(e)
        return jsonify({
            'status': 'error',
            'code': 500,
            'message': f'An error occurred: {str(e)}'
        }), 500    


