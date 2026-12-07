"""JSON API for Clinic CRM mobile app."""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

import app.admin_db as admin_db
import app.clinic_db as clinic_db
import app.fcm_push as fcm_push
import app.push_tokens as push_tokens
from app.api_auth import issue_api_token, verify_api_token
from app.auth import AUTH_CLINIC
from app.db import db_ping
from app.mobile_app_config import get_mobile_app_config

router = APIRouter(prefix="/api/v1", tags=["api"])


class LoginIn(BaseModel):
    username: str = ""
    password: str = ""
    device: dict | None = None


class SignupIn(BaseModel):
    clinic_name: str = ""
    clinic_phone: str = ""
    clinic_address: str = ""
    name: str = Field(description="Your full name")
    username: str = ""
    phone: str = Field(description="10-digit mobile for login")
    password: str = ""
    email: str = ""
    device: dict | None = None


def _client_ip(request: Request) -> str:
    forwarded = (request.headers.get("x-forwarded-for") or "").strip()
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    if request.client and request.client.host:
        return request.client.host[:64]
    return ""


def _audit_login(request: Request, user: dict, event: str, device: dict | None) -> None:
    """Persists device_json including optional nested `utm` from the mobile app."""
    try:
        clinic_db.record_auth_audit(
            clinic_user_id=int(user.get("id") or 0),
            clinic_id=int(user.get("clinic_id") or 0),
            event=event,
            ip_address=_client_ip(request),
            user_agent=(request.headers.get("user-agent") or "")[:500],
            device=device or {},
        )
    except Exception:
        pass


class BookAppointmentIn(BaseModel):
    patient_name: str
    date: str = Field(description="DD / MM / YYYY")
    time: str = Field(description="e.g. 10:30 AM")
    doctor: str = "Dr. Name"
    reason: str = ""
    payment: str = "pending"


class UpdateAppointmentIn(BaseModel):
    attended: bool | None = None
    status: str | None = Field(
        default=None, description="confirmed, cancelled, or completed (attended)"
    )
    payment_status: str | None = Field(default=None, description="paid, pending, or unpaid")
    amount: float | None = None
    payment_notes: str | None = None


class UpdateProfileIn(BaseModel):
    name: str = ""
    email: str = ""
    address: str = ""
    pincode: str = ""
    state: str = ""


class PushTokenIn(BaseModel):
    token: str = ""
    platform: str = "android"


class DeleteAccountIn(BaseModel):
    phone: str = Field(description="Registered mobile (10 digits) or username")
    password: str = ""


class CreatePatientIn(BaseModel):
    full_name: str
    dob: str = Field(description="DD / MM / YYYY")
    phone: str
    email: str = ""
    address: str = ""
    notes: str = ""


class VisitNoteIn(BaseModel):
    title: str
    date: str = Field(description="DD / MM / YYYY")
    notes: str


class PrescriptionIn(BaseModel):
    date: str = Field(description="DD / MM / YYYY")
    medication: str
    dosage: str
    instructions: str = ""


def _bearer_token(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header.")
    return authorization[7:].strip()


def require_clinic_token(authorization: str | None = Header(default=None)) -> dict:
    if not db_ping():
        raise HTTPException(status_code=503, detail="Database unavailable.")
    payload = verify_api_token(_bearer_token(authorization))
    if not payload or payload.get("auth") != AUTH_CLINIC:
        raise HTTPException(status_code=401, detail="Invalid or expired token.")
    clinic_id = int(payload.get("clinic_id") or 0)
    if clinic_id <= 0:
        raise HTTPException(status_code=401, detail="Clinic not set.")
    return payload


@router.get("/health")
def api_health():
    return {"ok": True, "db": db_ping()}


@router.get("/app/config")
def api_app_config():
    """Public mobile app config (splash: maintenance + minimum version)."""
    return get_mobile_app_config()


@router.post("/auth/login")
def api_login(body: LoginIn, request: Request):
    if not db_ping():
        raise HTTPException(status_code=503, detail="Database unavailable.")
    username = body.username.strip()
    password = body.password
    if not username or not password:
        raise HTTPException(status_code=400, detail="Enter mobile or username and password.")
    user, block = admin_db.verify_clinic_login(username, password)
    if block == "inactive_user":
        raise HTTPException(status_code=403, detail="This account is inactive.")
    if block == "inactive_clinic":
        raise HTTPException(status_code=403, detail="This clinic is inactive.")
    if not user:
        ok, legacy_block = admin_db.legacy_clinic_login_ok(username, password)
        if legacy_block:
            raise HTTPException(status_code=403, detail="This clinic is inactive.")
        if not ok:
            raise HTTPException(status_code=401, detail="That mobile, username or password does not match.")
        demo = admin_db.legacy_demo_clinic()
        user = {
            "id": 0,
            "clinic_id": demo["id"],
            "username": username,
            "name": username,
            "clinic_name": demo["name"],
        }
    _audit_login(request, user, "login", body.device)
    return _login_response_for_user(user)


def _login_response_for_user(user: dict) -> dict:
    token = issue_api_token(
        {
            "auth": AUTH_CLINIC,
            "user_id": user["id"],
            "clinic_id": user["clinic_id"],
            "clinic_name": user["clinic_name"],
            "username": user["username"],
            "name": user["name"],
        }
    )
    return {
        "token": token,
        "user": {
            "username": user["username"],
            "name": user["name"],
            "clinic_id": user["clinic_id"],
            "clinic_name": user["clinic_name"],
        },
    }


@router.post("/auth/signup")
def api_signup(body: SignupIn, request: Request):
    if not db_ping():
        raise HTTPException(status_code=503, detail="Database unavailable.")
    if not body.clinic_name.strip() or not body.name.strip():
        raise HTTPException(status_code=400, detail="Enter clinic name and your name.")
    if not body.username.strip() or not body.password:
        raise HTTPException(status_code=400, detail="Choose a username and password.")
    if not body.phone.strip():
        raise HTTPException(status_code=400, detail="Enter your mobile number.")
    try:
        user = admin_db.signup_new_clinic(
            body.clinic_name,
            body.clinic_phone,
            body.clinic_address,
            body.name,
            body.username,
            body.phone,
            body.password,
            body.email,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _audit_login(request, user, "signup", body.device)
    return _login_response_for_user(user)


@router.delete("/me/account")
def api_delete_account(body: DeleteAccountIn, session: dict = Depends(require_clinic_token)):
    user_id = int(session.get("user_id") or 0)
    login_id = body.phone.strip()
    if not login_id or not body.password:
        raise HTTPException(status_code=400, detail="Enter your mobile and password.")
    if not admin_db.credentials_match_user(user_id, login_id, body.password):
        raise HTTPException(status_code=401, detail="Mobile or password does not match.")
    try:
        admin_db.delete_clinic_user_account(user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "message": "Your account was deleted and you have been signed out."}


@router.post("/auth/delete-account")
def api_delete_account_public(body: DeleteAccountIn, request: Request):
    """Public account deletion (web /delete-account). Requires registered mobile or username + password."""
    if not db_ping():
        raise HTTPException(status_code=503, detail="Database unavailable.")
    login_id = body.phone.strip()
    if not login_id or not body.password:
        raise HTTPException(status_code=400, detail="Enter your mobile and password.")
    user, block = admin_db.verify_clinic_login(login_id, body.password)
    if block == "inactive_user":
        raise HTTPException(status_code=403, detail="This account is inactive.")
    if block == "inactive_clinic":
        raise HTTPException(status_code=403, detail="This clinic is inactive.")
    if not user or int(user.get("id") or 0) <= 0:
        raise HTTPException(status_code=401, detail="Mobile or password does not match.")
    try:
        admin_db.delete_clinic_user_account(int(user["id"]))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "message": "Your account was deleted."}


def _profile_payload(session: dict) -> dict:
    user_id = int(session.get("user_id") or 0)
    if user_id > 0:
        profile = admin_db.get_clinic_user_profile(user_id)
        if profile:
            return profile
    clinic_id = int(session.get("clinic_id") or 0)
    clinic_name = session.get("clinic_name") or ""
    return {
        "username": session.get("username") or "",
        "name": session.get("name") or "",
        "email": "",
        "phone": "",
        "clinic_id": clinic_id,
        "clinic_name": clinic_name,
        "clinic_code": admin_db.make_clinic_code(clinic_id, clinic_name) if clinic_id else "",
        "address": "",
        "pincode": "",
        "state": "",
    }


@router.get("/me")
def api_me(session: dict = Depends(require_clinic_token)):
    return _profile_payload(session)


@router.patch("/me")
def api_update_me(body: UpdateProfileIn, session: dict = Depends(require_clinic_token)):
    user_id = int(session.get("user_id") or 0)
    if user_id <= 0:
        raise HTTPException(status_code=400, detail="This account cannot be edited from the app.")
    try:
        return admin_db.update_clinic_user_profile(
            user_id,
            body.name,
            body.email,
            body.address,
            body.pincode,
            body.state,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/me/push-token")
def api_register_push_token(body: PushTokenIn, session: dict = Depends(require_clinic_token)):
    user_id = int(session.get("user_id") or 0)
    clinic_id = int(session.get("clinic_id") or 0)
    if user_id <= 0:
        raise HTTPException(status_code=400, detail="This account cannot register for push.")
    try:
        push_tokens.upsert_push_token(user_id, clinic_id, body.token, body.platform)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    stored = push_tokens.list_tokens_for_user(user_id)
    return {"ok": True, "stored": True, "devices": len(stored)}


@router.delete("/me/push-token")
def api_delete_push_token(body: PushTokenIn, session: dict = Depends(require_clinic_token)):
    user_id = int(session.get("user_id") or 0)
    push_tokens.delete_push_token(user_id, body.token)
    return {"ok": True}


@router.get("/me/push-tokens")
def api_list_push_tokens(session: dict = Depends(require_clinic_token)):
    """List FCM tokens stored for the signed-in user (for debugging / settings)."""
    user_id = int(session.get("user_id") or 0)
    rows = push_tokens.list_tokens_for_user(user_id)
    return {
        "tokens": [
            {
                "platform": r["platform"],
                "updated_at": r["updated_at"],
                "token_suffix": (r["token"] or "")[-8:],
            }
            for r in rows
        ]
    }


@router.get("/dashboard/stats")
def api_stats(session: dict = Depends(require_clinic_token)):
    clinic_id = int(session["clinic_id"])
    return clinic_db.patient_stats(clinic_id)


@router.get("/payments/summary")
def api_payment_summary(session: dict = Depends(require_clinic_token)):
    clinic_id = int(session["clinic_id"])
    return clinic_db.payment_summary(clinic_id)


@router.get("/patients")
def api_patients(q: str = "", session: dict = Depends(require_clinic_token)):
    clinic_id = int(session["clinic_id"])
    return {"patients": clinic_db.list_patients(q, clinic_id)}


@router.post("/patients")
def api_create_patient(body: CreatePatientIn, session: dict = Depends(require_clinic_token)):
    clinic_id = int(session["clinic_id"])
    try:
        pid = clinic_db.create_patient(
            body.full_name,
            body.dob,
            body.phone,
            clinic_id,
            body.email,
            body.address,
            body.notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": pid}


@router.get("/patients/{patient_id}")
def api_patient_detail(patient_id: int, session: dict = Depends(require_clinic_token)):
    clinic_id = int(session["clinic_id"])
    record = clinic_db.find_patient_by_id(patient_id, clinic_id)
    if not record:
        raise HTTPException(status_code=404, detail="Patient not found.")
    return clinic_db.patient_detail_json(record)


@router.post("/patients/{patient_id}/visit-notes")
def api_add_visit_note(
    patient_id: int,
    body: VisitNoteIn,
    session: dict = Depends(require_clinic_token),
):
    clinic_id = int(session["clinic_id"])
    try:
        clinic_db.add_visit_note_by_id(
            patient_id,
            clinic_id,
            body.title,
            body.date,
            body.notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record = clinic_db.find_patient_by_id(patient_id, clinic_id)
    if not record:
        raise HTTPException(status_code=404, detail="Patient not found.")
    return clinic_db.patient_detail_json(record)


@router.post("/patients/{patient_id}/prescriptions")
def api_add_prescription(
    patient_id: int,
    body: PrescriptionIn,
    session: dict = Depends(require_clinic_token),
):
    clinic_id = int(session["clinic_id"])
    try:
        clinic_db.add_prescription_by_id(
            patient_id,
            clinic_id,
            body.date,
            body.medication,
            body.dosage,
            body.instructions,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record = clinic_db.find_patient_by_id(patient_id, clinic_id)
    if not record:
        raise HTTPException(status_code=404, detail="Patient not found.")
    return clinic_db.patient_detail_json(record)


@router.get("/appointments/today")
def api_appointments_today(session: dict = Depends(require_clinic_token)):
    clinic_id = int(session["clinic_id"])
    return {"appointments": clinic_db.list_today_appointments(clinic_id)}


@router.get("/appointments/week")
def api_appointments_week(session: dict = Depends(require_clinic_token)):
    clinic_id = int(session["clinic_id"])
    return {"appointments": clinic_db.list_week_appointments(clinic_id)}


@router.get("/appointments")
def api_appointments_range(
    from_date: str = "",
    to_date: str = "",
    session: dict = Depends(require_clinic_token),
):
    clinic_id = int(session["clinic_id"])
    if from_date and to_date:
        start = clinic_db.parse_display_date(from_date) or date.fromisoformat(from_date[:10])
        end = clinic_db.parse_display_date(to_date) or date.fromisoformat(to_date[:10])
    else:
        start, end = clinic_db.current_week_bounds()
    return {"appointments": clinic_db.list_appointments_range(start, end, clinic_id)}


@router.post("/appointments")
def api_book_appointment(body: BookAppointmentIn, session: dict = Depends(require_clinic_token)):
    clinic_id = int(session["clinic_id"])
    try:
        appt_id = clinic_db.book_appointment(
            body.patient_name,
            body.date,
            body.time,
            body.doctor,
            body.reason,
            body.payment,
            clinic_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    fcm_push.notify_clinic(
        clinic_id,
        "New appointment",
        f"{body.patient_name.strip()} · {body.date.strip()} {body.time.strip()}",
        data={"type": "appointment", "id": str(appt_id)},
    )
    return {"id": appt_id}


@router.patch("/appointments/{appointment_id}")
def api_update_appointment(
    appointment_id: int,
    body: UpdateAppointmentIn,
    session: dict = Depends(require_clinic_token),
):
    clinic_id = int(session["clinic_id"])
    try:
        item = clinic_db.update_appointment_clinic(
            appointment_id,
            clinic_id,
            attended=body.attended,
            status=body.status,
            payment_status=body.payment_status,
            amount=body.amount,
            payment_notes=body.payment_notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"appointment": item}