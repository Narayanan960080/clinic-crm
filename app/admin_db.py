import re
import secrets

from app.auth import hash_password
from app.db import db_conn

DEFAULT_CLINIC_NAME = "Quantamloop Demo Clinic"
LEGACY_DEMO_USERNAMES = frozenset({"lakhmi", "dr.name@clinic.com"})

# Seeded on startup if missing (shown in admin “Clinic users”).
BUILTIN_CLINIC_USERS = (
    {"username": "lakshmi", "name": "Lakshmi", "password": "123456", "phone": "9845010000"},
    # Google Play review login — also accept username `999999999` (9 digits).
    {
        "username": "999999999",
        "name": "Play Store Reviewer",
        "password": "123456",
        "phone": "9999999999",
        "clinic_name": "Play Store Demo Clinic",
        "sync_credentials": True,
    },
)


def make_clinic_code(clinic_id: int, clinic_name: str) -> str:
    letters = re.sub(r"[^A-Za-z]", "", clinic_name or "").upper()
    if len(letters) < 4:
        letters = (letters + "CLIN")[:4]
    else:
        letters = letters[:4]
    return f"{letters}{int(clinic_id):04d}"


def backfill_clinic_codes(cur=None) -> None:
    def run(c) -> None:
        c.execute("SELECT id, name, clinic_code FROM clinics")
        for row in c.fetchall():
            code = (row.get("clinic_code") or "").strip().upper()
            if len(code) == 8 and code[:4].isalpha() and code[4:].isdigit():
                continue
            new_code = make_clinic_code(int(row["id"]), row["name"] or "")
            c.execute("UPDATE clinics SET clinic_code = %s WHERE id = %s", (new_code, row["id"]))

    if cur is not None:
        run(cur)
        return
    with db_conn() as conn:
        with conn.cursor() as c:
            run(c)


def get_clinic_user_profile(user_id: int) -> dict | None:
    if user_id <= 0:
        return None
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT u.id, u.clinic_id, u.username, u.name, u.email, u.phone,
                       c.name AS clinic_name, c.address, c.pincode, c.state, c.clinic_code
                FROM clinic_users u
                JOIN clinics c ON c.id = u.clinic_id
                WHERE u.id = %s
                LIMIT 1
                """,
                (user_id,),
            )
            row = cur.fetchone()
            if not row:
                return None
            code = (row.get("clinic_code") or "").strip().upper()
            if len(code) != 8:
                code = make_clinic_code(int(row["clinic_id"]), row["clinic_name"])
            return {
                "username": row["username"],
                "name": row["name"] or "",
                "email": row["email"] or "",
                "phone": row["phone"] or "",
                "clinic_id": int(row["clinic_id"]),
                "clinic_name": row["clinic_name"] or "",
                "clinic_code": code,
                "address": row["address"] or "",
                "pincode": row["pincode"] or "",
                "state": row["state"] or "",
            }


def update_clinic_user_profile(
    user_id: int,
    name: str,
    email: str,
    address: str,
    pincode: str = "",
    state: str = "",
) -> dict:
    from app.validation import validate_profile_update

    err = validate_profile_update(name, email, address, pincode, state)
    if err:
        raise ValueError(err)
    pin_digits = re.sub(r"\D", "", pincode or "")
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT clinic_id FROM clinic_users WHERE id = %s LIMIT 1", (user_id,))
            row = cur.fetchone()
            if not row:
                raise ValueError("User not found.")
            clinic_id = int(row["clinic_id"])
            cur.execute(
                "UPDATE clinic_users SET name = %s, email = %s WHERE id = %s",
                (name.strip(), email.strip(), user_id),
            )
            cur.execute(
                "UPDATE clinics SET address = %s, pincode = %s, state = %s WHERE id = %s",
                (
                    address.strip() or None,
                    pin_digits or None,
                    (state or "").strip() or None,
                    clinic_id,
                ),
            )
    profile = get_clinic_user_profile(user_id)
    if not profile:
        raise ValueError("User not found.")
    return profile


def ensure_clinic_named(name: str) -> dict:
    name = (name or DEFAULT_CLINIC_NAME).strip()
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, name, is_active FROM clinics WHERE name = %s LIMIT 1",
                (name,),
            )
            row = cur.fetchone()
            if row:
                return {
                    "id": row["id"],
                    "name": row["name"],
                    "is_active": bool(row.get("is_active", 1)),
                }
            cur.execute(
                "INSERT INTO clinics (name, phone, address) VALUES (%s, NULL, NULL)",
                (name,),
            )
            return {"id": cur.lastrowid, "name": name, "is_active": True}


def ensure_default_clinic() -> int:
    return ensure_clinic_named(DEFAULT_CLINIC_NAME)["id"]


def legacy_demo_clinic() -> dict:
    return ensure_clinic_named(DEFAULT_CLINIC_NAME)


def ensure_builtin_clinic_users() -> None:
    with db_conn() as conn:
        with conn.cursor() as cur:
            for spec in BUILTIN_CLINIC_USERS:
                clinic_name = (spec.get("clinic_name") or DEFAULT_CLINIC_NAME).strip()
                clinic = ensure_clinic_named(clinic_name)
                clinic_id = clinic["id"]
                username = spec["username"].strip()
                demo_phone = (spec.get("phone") or "").strip()
                password_digest = hash_password(spec["password"])
                cur.execute(
                    "SELECT id, phone FROM clinic_users WHERE username = %s LIMIT 1",
                    (username,),
                )
                existing = cur.fetchone()
                if existing:
                    if spec.get("sync_credentials"):
                        cur.execute(
                            """
                            UPDATE clinic_users
                            SET password_hash = %s, phone = %s, name = %s, is_active = 1
                            WHERE id = %s
                            """,
                            (password_digest, demo_phone, spec["name"].strip(), existing["id"]),
                        )
                    elif demo_phone and not (existing.get("phone") or "").strip():
                        cur.execute(
                            "UPDATE clinic_users SET phone = %s WHERE id = %s",
                            (demo_phone, existing["id"]),
                        )
                    continue
                cur.execute(
                    """
                    INSERT INTO clinic_users (clinic_id, name, username, email, phone, password_hash, role)
                    VALUES (%s, %s, %s, '', %s, %s, 'admin')
                    """,
                    (
                        clinic_id,
                        spec["name"].strip(),
                        username,
                        demo_phone,
                        password_digest,
                    ),
                )


def clinic_phone_taken(phone: str, exclude_clinic_id: int = 0) -> bool:
    from app.validation import normalize_phone_digits

    digits = normalize_phone_digits(phone)
    if not digits:
        return False
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, phone FROM clinics
                WHERE is_active = 1 AND phone IS NOT NULL AND phone != ''
                """
            )
            for row in cur.fetchall():
                if row["id"] == exclude_clinic_id:
                    continue
                if normalize_phone_digits(row["phone"]) == digits:
                    return True
    return False


def list_clinics() -> list[dict]:
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT c.id, c.name, c.phone, c.address, c.created_at, c.is_active,
                       (SELECT COUNT(*) FROM clinic_users u WHERE u.clinic_id = c.id) AS user_count,
                       (SELECT COUNT(*) FROM patients p WHERE p.clinic_id = c.id) AS patient_count
                FROM clinics c
                ORDER BY c.name ASC
                """
            )
            rows = cur.fetchall()
            return [
                {
                    "id": row["id"],
                    "name": row["name"],
                    "phone": row["phone"] or "",
                    "address": row["address"] or "",
                    "user_count": row["user_count"],
                    "patient_count": row.get("patient_count") or 0,
                    "is_active": bool(row.get("is_active", 1)),
                }
                for row in rows
            ]


def create_clinic(name: str, phone: str = "", address: str = "") -> int:
    from app.validation import validate_clinic_fields

    name = name.strip()
    err = validate_clinic_fields(name, phone, address)
    if err:
        raise ValueError(err)
    if clinic_phone_taken(phone):
        raise ValueError("A clinic with this mobile number already exists.")
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM clinics WHERE name = %s LIMIT 1", (name,))
            if cur.fetchone():
                raise ValueError("A clinic with this name already exists.")
            cur.execute(
                "INSERT INTO clinics (name, phone, address) VALUES (%s, %s, %s)",
                (name, phone.strip() or None, address.strip() or None),
            )
            return cur.lastrowid


def list_clinic_users() -> list[dict]:
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT u.id, u.clinic_id, u.name, u.username, u.email, u.phone, u.role,
                       u.is_active, c.name AS clinic_name, c.is_active AS clinic_is_active
                FROM clinic_users u
                JOIN clinics c ON c.id = u.clinic_id
                ORDER BY c.name ASC, u.username ASC
                """
            )
            return [
                {
                    "id": row["id"],
                    "clinic_id": row["clinic_id"],
                    "name": row["name"],
                    "username": row["username"],
                    "email": row["email"] or "",
                    "phone": row["phone"] or "",
                    "role": row["role"],
                    "clinic_name": row["clinic_name"],
                    "is_active": bool(row.get("is_active", 1)),
                    "clinic_is_active": bool(row.get("clinic_is_active", 1)),
                }
                for row in cur.fetchall()
            ]


def set_clinic_active(clinic_id: int, active: bool) -> None:
    if clinic_id <= 0:
        raise ValueError("Invalid clinic.")
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM clinics WHERE id = %s LIMIT 1", (clinic_id,))
            if not cur.fetchone():
                raise ValueError("Clinic not found.")
            cur.execute(
                "UPDATE clinics SET is_active = %s WHERE id = %s",
                (1 if active else 0, clinic_id),
            )


def set_clinic_user_active(user_id: int, active: bool) -> None:
    if user_id <= 0:
        raise ValueError("Invalid user.")
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM clinic_users WHERE id = %s LIMIT 1", (user_id,))
            if not cur.fetchone():
                raise ValueError("User not found.")
            cur.execute(
                "UPDATE clinic_users SET is_active = %s WHERE id = %s",
                (1 if active else 0, user_id),
            )


def platform_overview() -> dict:
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM clinics")
            clinics_total = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM clinics WHERE is_active = 1")
            clinics_active = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM clinic_users")
            users_total = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM clinic_users WHERE is_active = 1")
            users_active = cur.fetchone()["c"]
            cur.execute("SHOW TABLES LIKE 'patients'")
            has_patients = cur.fetchone()
            if has_patients:
                cur.execute("SELECT COUNT(*) AS c FROM patients")
                patients_total = cur.fetchone()["c"]
            else:
                patients_total = 0
            if has_patients:
                cur.execute(
                    """
                    SELECT c.name, COUNT(p.id) AS patient_count
                    FROM clinics c
                    LEFT JOIN patients p ON p.clinic_id = c.id
                    GROUP BY c.id, c.name
                    ORDER BY patient_count DESC, c.name ASC
                    LIMIT 8
                    """
                )
                rows = cur.fetchall()
            else:
                cur.execute(
                    "SELECT name, 0 AS patient_count FROM clinics ORDER BY name ASC LIMIT 8"
                )
                rows = cur.fetchall()
    counts = [int(row["patient_count"] or 0) for row in rows]
    peak = max(counts) if counts else 0
    chart = []
    for row in rows:
        count = int(row["patient_count"] or 0)
        pct = round((count / peak) * 100) if peak else 0
        chart.append({"label": row["name"], "count": count, "pct": pct})
    return {
        "clinics_total": clinics_total,
        "clinics_active": clinics_active,
        "users_total": users_total,
        "users_active": users_active,
        "patients_total": patients_total,
        "chart": chart,
    }


def clinic_user_phone_taken(phone: str, exclude_user_id: int = 0) -> bool:
    from app.validation import normalize_phone_digits

    digits = normalize_phone_digits(phone)
    if not digits:
        return False
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, phone FROM clinic_users
                WHERE is_active = 1 AND phone IS NOT NULL AND phone != ''
                """
            )
            for row in cur.fetchall():
                if row["id"] == exclude_user_id:
                    continue
                if normalize_phone_digits(row["phone"]) == digits:
                    return True
    return False


def create_clinic_user(
    clinic_id: int,
    name: str,
    username: str,
    password: str,
    email: str = "",
    phone: str = "",
) -> int:
    name = name.strip()
    username = username.strip()
    if clinic_id <= 0:
        raise ValueError("Choose a clinic.")
    from app.validation import validate_clinic_user_fields

    from app.validation import validate_username

    err = validate_clinic_user_fields(name, phone, email)
    if err:
        raise ValueError(err)
    err = validate_username(username)
    if err:
        raise ValueError(err)
    if len(password) < 6:
        raise ValueError("Password must be at least 6 characters.")
    from app.validation import normalize_phone_digits

    phone_digits = normalize_phone_digits(phone)
    if clinic_user_phone_taken(phone_digits):
        raise ValueError("That mobile number is already registered to a clinic user.")
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM clinics WHERE id = %s LIMIT 1", (clinic_id,))
            if not cur.fetchone():
                raise ValueError("Clinic not found.")
            cur.execute("SELECT id FROM clinic_users WHERE username = %s LIMIT 1", (username,))
            if cur.fetchone():
                raise ValueError("That username is already in use.")
            cur.execute(
                """
                INSERT INTO clinic_users (clinic_id, name, username, email, phone, password_hash, role)
                VALUES (%s, %s, %s, %s, %s, %s, 'admin')
                """,
                (
                    clinic_id,
                    name,
                    username,
                    email.strip() or "",
                    phone_digits,
                    hash_password(password),
                ),
            )
            return cur.lastrowid


def _clinic_user_session(row: dict) -> dict:
    return {
        "id": row["id"],
        "clinic_id": row["clinic_id"],
        "username": row["username"],
        "name": row["name"],
        "clinic_name": row["clinic_name"],
    }


def _login_active_error(row: dict) -> str | None:
    if not bool(row.get("is_active", 1)):
        return "inactive_user"
    if not bool(row.get("clinic_is_active", 1)):
        return "inactive_clinic"
    return None


def verify_clinic_login(username: str, password: str) -> tuple[dict | None, str | None]:
    """Return (session_user, error_code). error_code: inactive_user | inactive_clinic."""
    from app.validation import normalize_phone_digits

    identifier = (username or "").strip()
    if not identifier:
        return None, None
    digest = hash_password(password)
    user_cols = """
                u.id, u.clinic_id, u.username, u.name, u.phone, u.is_active,
                c.name AS clinic_name, c.is_active AS clinic_is_active
    """
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {user_cols}
                FROM clinic_users u
                JOIN clinics c ON c.id = u.clinic_id
                WHERE u.username = %s AND u.password_hash = %s
                LIMIT 1
                """,
                (identifier, digest),
            )
            row = cur.fetchone()
            if row:
                blocked = _login_active_error(row)
                if blocked:
                    return None, blocked
                return _clinic_user_session(row), None
            digits = normalize_phone_digits(identifier)
            if len(digits) != 10:
                return None, None
            cur.execute(
                f"""
                SELECT {user_cols}
                FROM clinic_users u
                JOIN clinics c ON c.id = u.clinic_id
                WHERE u.password_hash = %s
                """,
                (digest,),
            )
            for row in cur.fetchall():
                if normalize_phone_digits(row.get("phone") or "") == digits:
                    blocked = _login_active_error(row)
                    if blocked:
                        return None, blocked
                    return _clinic_user_session(row), None
    return None, None


def credentials_match_user(user_id: int, login_id: str, password: str) -> bool:
    """True when login_id + password match the given clinic user (mobile or username)."""
    if user_id <= 0:
        return False
    user, block = verify_clinic_login(login_id, password)
    if block or not user:
        return False
    return int(user["id"]) == int(user_id)


def legacy_clinic_login_ok(username: str, password: str) -> tuple[bool, str | None]:
    name = username.strip().lower()
    if name not in LEGACY_DEMO_USERNAMES or password != "123456":
        return False, None
    clinic = legacy_demo_clinic()
    if not clinic.get("is_active", True):
        return False, "inactive_clinic"
    return True, None


def signup_new_clinic(
    clinic_name: str,
    clinic_phone: str,
    clinic_address: str,
    owner_name: str,
    username: str,
    owner_phone: str,
    password: str,
    email: str = "",
) -> dict:
    """Create a clinic and its first admin user in one transaction."""
    from app.validation import (
        normalize_phone_digits,
        validate_clinic_fields,
        validate_clinic_user_fields,
        validate_username,
    )

    clinic_name = clinic_name.strip()
    owner_name = owner_name.strip()
    username = username.strip()
    err = validate_clinic_fields(clinic_name, clinic_phone, clinic_address)
    if err:
        raise ValueError(err)
    err = validate_clinic_user_fields(owner_name, owner_phone, email)
    if err:
        raise ValueError(err)
    err = validate_username(username)
    if err:
        raise ValueError(err)
    if len(password) < 6:
        raise ValueError("Password must be at least 6 characters.")
    phone_digits = normalize_phone_digits(owner_phone)
    if clinic_phone_taken(clinic_phone):
        raise ValueError("A clinic with this mobile number already exists.")
    if clinic_user_phone_taken(phone_digits):
        raise ValueError("That mobile number is already registered to a clinic user.")
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM clinics WHERE name = %s LIMIT 1", (clinic_name,))
            if cur.fetchone():
                raise ValueError("A clinic with this name already exists.")
            cur.execute("SELECT id FROM clinic_users WHERE username = %s LIMIT 1", (username,))
            if cur.fetchone():
                raise ValueError("That username is already in use.")
            cur.execute(
                "INSERT INTO clinics (name, phone, address) VALUES (%s, %s, %s)",
                (
                    clinic_name,
                    normalize_phone_digits(clinic_phone) or None,
                    clinic_address.strip() or None,
                ),
            )
            clinic_id = cur.lastrowid
            cur.execute(
                "UPDATE clinics SET clinic_code = %s WHERE id = %s",
                (make_clinic_code(clinic_id, clinic_name), clinic_id),
            )
            cur.execute(
                """
                INSERT INTO clinic_users (clinic_id, name, username, email, phone, password_hash, role)
                VALUES (%s, %s, %s, %s, %s, %s, 'admin')
                """,
                (
                    clinic_id,
                    owner_name,
                    username,
                    email.strip() or "",
                    phone_digits,
                    hash_password(password),
                ),
            )
            user_id = cur.lastrowid
    return {
        "id": user_id,
        "clinic_id": clinic_id,
        "username": username,
        "name": owner_name,
        "clinic_name": clinic_name,
    }


def delete_clinic_user_account(user_id: int) -> None:
    """Deactivate a user, scrub personal fields, and deactivate the clinic if no active users remain."""
    if user_id <= 0:
        raise ValueError("This account cannot be deleted from the app.")
    from app import push_tokens

    push_tokens.delete_tokens_for_user(user_id)
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, clinic_id FROM clinic_users WHERE id = %s LIMIT 1",
                (user_id,),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError("User not found.")
            clinic_id = int(row["clinic_id"])
            scrambled = secrets.token_hex(12)
            cur.execute(
                """
                UPDATE clinic_users
                SET is_active = 0,
                    name = %s,
                    username = %s,
                    email = %s,
                    phone = %s,
                    password_hash = %s
                WHERE id = %s
                """,
                (
                    "Deleted user",
                    f"deleted_{user_id}",
                    "",
                    "",
                    hash_password(scrambled),
                    user_id,
                ),
            )
            cur.execute(
                "SELECT COUNT(*) AS c FROM clinic_users WHERE clinic_id = %s AND is_active = 1",
                (clinic_id,),
            )
            if int(cur.fetchone()["c"]) == 0:
                cur.execute(
                    """
                    UPDATE clinics
                    SET is_active = 0, phone = NULL
                    WHERE id = %s
                    """,
                    (clinic_id,),
                )
