"""Store FCM device tokens per clinic user."""

from app.db import db_conn


def upsert_push_token(
    clinic_user_id: int,
    clinic_id: int,
    token: str,
    platform: str = "android",
) -> None:
    token = (token or "").strip()
    if clinic_user_id <= 0 or clinic_id <= 0 or len(token) < 20:
        raise ValueError("Invalid device token.")
    platform = (platform or "android").strip().lower()[:16]
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO push_device_tokens (clinic_user_id, clinic_id, token, platform)
                VALUES (%s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                  clinic_user_id = VALUES(clinic_user_id),
                  clinic_id = VALUES(clinic_id),
                  platform = VALUES(platform),
                  updated_at = CURRENT_TIMESTAMP
                """,
                (clinic_user_id, clinic_id, token, platform),
            )


def delete_push_token(clinic_user_id: int, token: str) -> None:
    token = (token or "").strip()
    if clinic_user_id <= 0 or not token:
        return
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM push_device_tokens WHERE clinic_user_id = %s AND token = %s",
                (clinic_user_id, token),
            )


def delete_tokens_for_user(clinic_user_id: int) -> None:
    if clinic_user_id <= 0:
        return
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM push_device_tokens WHERE clinic_user_id = %s",
                (clinic_user_id,),
            )


def list_tokens_for_user(clinic_user_id: int) -> list[dict]:
    if clinic_user_id <= 0:
        return []
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, token, platform, clinic_id, updated_at
                FROM push_device_tokens
                WHERE clinic_user_id = %s
                ORDER BY updated_at DESC
                """,
                (clinic_user_id,),
            )
            rows = cur.fetchall()
            return [
                {
                    "id": row["id"],
                    "token": row["token"],
                    "platform": row["platform"],
                    "clinic_id": row["clinic_id"],
                    "updated_at": row["updated_at"].isoformat(sep=" ", timespec="seconds")
                    if row.get("updated_at")
                    else "",
                }
                for row in rows
            ]


def list_tokens_for_clinic(clinic_id: int) -> list[str]:
    if clinic_id <= 0:
        return []
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT token FROM push_device_tokens
                WHERE clinic_id = %s
                ORDER BY updated_at DESC
                """,
                (clinic_id,),
            )
            return [row["token"] for row in cur.fetchall() if row.get("token")]