import logging
import os
from dotenv import load_dotenv
import requests

# Configure logging for debugging and monitoring
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

load_dotenv()   

class StackHero():
    def __init__(self):
        self.base_url = os.getenv("STACKHERO_BASE_URL")
        self.callback_url = os.getenv("STACKHERO_CALLBACK_URL")
        self.account_id = os.getenv("STACKHERO_ACCOUNT_ID")
        self.secret_key = os.getenv("STACKHERO_SECRET_KEY")
        self.headers = {
            'Content-Type': 'application/json'
        }   
       

    def stk_push(self, phone, amount, reference):
        url = f'{self.base_url}/stkpush'

        data={ 
            "account_id": self.account_id, 
            "secret_key": self.secret_key, 
            "phone": f"0{phone[-9:]}",
            "amount": amount,         
            "reference": reference,
            "callback_url": self.callback_url
        }

        logger.info(data)

        try:
            # Make the POST request
            response = requests.post(url, headers=self.headers, json=data)

            response_json = response.json()
            logger.info(response_json)
            return response_json

        except Exception as e:
            logger.error(e)
            return None