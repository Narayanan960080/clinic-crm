from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.auth import session_secret

TOKEN_MAX_AGE = 60 * 60 * 24 * 7
SERIALIZER = URLSafeTimedSerializer(session_secret(), salt="clinic-crm-api-v1")


def issue_api_token(payload: dict) -> str:
    return SERIALIZER.dumps(payload)


def verify_api_token(token: str) -> dict | None:
    if not token:
        return None
    try:
        data = SERIALIZER.loads(token, max_age=TOKEN_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None
    if not isinstance(data, dict):
        return None
    return data