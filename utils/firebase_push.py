
import os
import json
import firebase_admin

from firebase_admin import credentials, messaging


def get_firebase_app():
    try:
        return firebase_admin.get_app()
    except ValueError:
        service_account = os.environ.get(
            "FIREBASE_SERVICE_ACCOUNT"
        )

        if not service_account:
            raise RuntimeError(
                "FIREBASE_SERVICE_ACCOUNT is missing"
            )

        credentials_data = json.loads(service_account)

        cred = credentials.Certificate(credentials_data)

        return firebase_admin.initialize_app(cred)


def send_push_notification(token, title, body, data=None):
    app = get_firebase_app()

    message = messaging.Message(
        notification=messaging.Notification(
            title=title,
            body=body
        ),
        data={
            str(k): str(v)
            for k, v in (data or {}).items()
        },
        token=token
    )

    return messaging.send(message, app=app)
