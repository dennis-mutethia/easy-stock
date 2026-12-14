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


def mpesa():
    try:
        if request.method == 'POST':
            payload = request.get_json()
            logger.info(payload)

            event = payload.get("event", None)
            data = payload.get("data", {})
                        
            transaction_request_id = data.get("transaction_request_id")
            status = data.get("status")    
            mpesa_receipt = data.get("mpesa_receipt", None)
            
            db.ensure_connection()
            try:
                with self.db.conn.cursor() as cursor:
                    cursor.execute(
                    """
UPDATE mpesa
SET status=%s, mpesa_receipt=%s
WHERE transaction_request_id=%s
                    """,
                    (status, mpesa_receipt, transaction_request_id)
                    )

                    if status == "success":
                        pass

                    self.db.conn.commit()
                
            except Exception as e:
                self.db.conn.rollback()             
                logger.error(e)
                raise 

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


