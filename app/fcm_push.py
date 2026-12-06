"""Send FCM push notifications when Firebase Admin credentials are configured."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

_logger = logging.getLogger(__name__)
_init_attempted = False


def _ensure_firebase() -> bool:
    global _init_attempted
    if _init_attempted:
        try:
            import firebase_admin  # noqa: PLC0415

            return bool(firebase_admin._apps)
        except Exception:
            return False
    _init_attempted = True
    path = (os.getenv("FIREBASE_CREDENTIALS_PATH") or "").strip()
    raw_json = (os.getenv("FIREBASE_CREDENTIALS_JSON") or "").strip()
    try:
        import firebase_admin  # noqa: PLC0415
        from firebase_admin import credentials  # noqa: PLC0415

        if firebase_admin._apps:
            return True
        if raw_json:
            cred = credentials.Certificate(json.loads(raw_json))
        elif path and Path(path).is_file():
            cred = credentials.Certificate(path)
        else:
            return False
        firebase_admin.initialize_app(cred)
        return True
    except Exception as exc:
        _logger.warning("FCM not configured: %s", exc)
        return False


def send_to_tokens(tokens: list[str], title: str, body: str, data: dict | None = None) -> int:
    if not tokens or not _ensure_firebase():
        return 0
    from firebase_admin import messaging  # noqa: PLC0415

    payload = messaging.MulticastMessage(
        notification=messaging.Notification(title=title, body=body),
        data={k: str(v) for k, v in (data or {}).items()},
        tokens=tokens,
    )
    try:
        result = messaging.send_each_for_multicast(payload)
        return result.success_count
    except Exception as exc:
        _logger.warning("FCM send failed: %s", exc)
        return 0


def notify_clinic(
    clinic_id: int,
    title: str,
    body: str,
    data: dict | None = None,
) -> int:
    from app import push_tokens

    tokens = push_tokens.list_tokens_for_clinic(clinic_id)
    return send_to_tokens(tokens, title, body, data)