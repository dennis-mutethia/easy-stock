import json
import logging
import os
import uuid

from dotenv import load_dotenv
from flask import request, jsonify
import psycopg2

from utils.db import Db

load_dotenv()

# Configure logging for debugging and monitoring
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

'''
{
  "event": "stkpush.success",
  "delivery_id": 12,
  "attempt": 1,
  "sent_at": "2026-09-24T00:31:02+03:00",
  "data": {
    "transaction_request_id": "TRX260924LH9GZ2DQFR",
    "status": "success",
    "result_code": "0",
    "result_desc": "The service request is processed successfully.",
    "amount": 100,
    "reference": "INV-1001",
    "mpesa_receipt": "TIN4ABC123",
    "transaction_date": "2026-09-24T00:31:00+03:00"
  },
  "safaricom": { "Body": { "stkCallback": { "...": "exactly what Safaricom sent" } } }
}
'''

def stock_hero(reference):
    try:
        if request.method == 'POST':
            payload = request.get_json()
            logger.info(payload)

            event = payload.get("event", None)
            data = payload.get("data", {})
                        
            transaction_request_id = data.get("transaction_request_id")
            status = data.get("status")    
            mpesa_receipt = data.get("mpesa_receipt", None)
            
            db.update_transaction(
                ref_id=transaction_id,
                status='completed' if status=='success' else status, 
                phone=phone,
                confirmation_code=reference
            )     

            return jsonify({
                'status': 'success',
                'code': 200,
                'message': 'Webhook received and processed successfully'
            }), 200

        elif request.method == 'GET':
            return jsonify({
                'status': 'fail',
                'code': 500,
                'message': 'Not Supported'
            }), 500

    except Exception as e:
        # Handle any errors
        logger.exception(e)
        return jsonify({
            'status': 'error',
            'code': 500,
            'message': f'An error occurred: {str(e)}'
        }), 501     