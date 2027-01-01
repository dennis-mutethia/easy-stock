
import logging
from dotenv import load_dotenv
from flask import request, jsonify

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def notify_referring_agent(db, company_id, package_id, amount):
    """
    Notify the referring agent after a successful subscription renewal.
    Best-effort: WhatsApp failures never affect payment processing.
    """
    try:
        agent = db._fetch_one(
            """
            SELECT a.id, a.name, a.phone
            FROM agents a
            JOIN agent_referrals ar ON ar.agent_id = a.id
            WHERE ar.company_id = %s
              AND a.phone IS NOT NULL
            LIMIT 1
            """,
            (company_id,)
        )

        if not agent:
            logger.info("No referring agent found for company %s", company_id)
            return

        agent_name = agent[1]
        raw_phone = str(agent[2])
        phone = ''.join(filter(str.isdigit, raw_phone))

        if len(phone) < 9:
            logger.warning("Invalid phone number for agent %s", agent_name)
            return

        recipient = f"254{phone[-9:]}"

        company = db.get_company_by_id(company_id)
        package = db.get_package_by_id(package_id)

        company_name = company.name if company else "Your referred customer"
        package_name = package.name if package else "EasyStock subscription"

        message = (
            "*EasyStock Agent Programme* 🚀\n\n"
            "🎉 *A customer you've referred has renewed!*\n\n"
            f"*Customer:* {company_name}\n"
            f"*Package:* {package_name}\n"
            f"*Payment:* KSh {float(amount):,.2f}\n\n"
            "Your agent account has been updated with the latest "
            "subscription activity.\n\n"
            "*View your commissions and request payout:*\n"
            "https://agents.easystock.co.ke\n\n"
            "Thank you for growing EasyStock! 🙌"
        )

        from utils.waha import WAHA

        WAHA().send_text(recipient, message)

        logger.info(
            "Renewal notification sent to agent %s (%s)",
            agent_name,
            recipient
        )

    except Exception:
        logger.exception(
            "Failed to notify referring agent for company %s",
            company_id
        )


def mpesa(db):
    try:
        if request.method == 'POST':
            payload = request.get_json(silent=True) or {}
            logger.info("M-PESA callback received")

            data = payload.get("data", {})
            status = data.get("status")

            if status == "success":
                amount = data.get("amount")
                mpesa_receipt = data.get("mpesa_receipt")
                reference_value = data.get("reference")

                if not mpesa_receipt or not reference_value:
                    logger.error("Missing M-PESA receipt or payment reference")
                    return jsonify({
                        'status': 'error',
                        'code': 400,
                        'message': 'Missing payment receipt or reference'
                    }), 400

                reference = str(reference_value).split("-")

                if len(reference) < 3:
                    logger.error("Invalid payment reference: %s", reference_value)
                    return jsonify({
                        'status': 'error',
                        'code': 400,
                        'message': 'Invalid payment reference'
                    }), 400

                company_id, license_id, package_id = reference[:3]

                # Atomically record payment, award commission and renew license.
                # Duplicate receipts return None and cannot renew again.
                payment_id = db.process_subscription_payment(
                    company_id,
                    license_id,
                    package_id,
                    amount,
                    mpesa_receipt
                )

                if payment_id:
                    logger.info(
                        "Payment %s recorded and license %s renewed",
                        payment_id,
                        license_id
                    )

                    # Admin notification is handled by db.py after commit.
                    # Notify the referring agent separately.
                    notify_referring_agent(
                        db,
                        company_id,
                        package_id,
                        amount
                    )

                else:
                    logger.info(
                        "Duplicate payment ignored: %s",
                        mpesa_receipt
                    )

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

        return jsonify({
            'status': 'fail',
            'code': 405,
            'message': 'Method not supported'
        }), 405

    except Exception:
        logger.exception("M-PESA webhook processing error")

        return jsonify({
            'status': 'error',
            'code': 500,
            'message': 'An error occurred while processing the payment'
        }), 500
