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

