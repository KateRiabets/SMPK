"""
Aggregator / BFF — єдина точка входу для фронтенду.
Порт: 8003
"""
import httpx
from contextlib import asynccontextmanager
import uvicorn
from fastapi import FastAPI, HTTPException, Query, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional
from datetime import datetime
from dotenv import load_dotenv
import os
from pathlib import Path

load_dotenv(Path(__file__).resolve().parent / ".env")

IDENTITY_URL     = os.getenv("IDENTITY_SERVICE_URL",     "http://localhost:8000")
CONSULTATION_URL = os.getenv("CONSULTATION_SERVICE_URL", "http://localhost:8001")
AVAILABILITY_URL = os.getenv("AVAILABILITY_SERVICE_URL", "http://localhost:8002")
INTEGRATION_URL  = os.getenv("INTEGRATION_SERVICE_URL",  "http://localhost:8004")
EVENT_URL        = os.getenv("EVENT_SERVICE_URL",        "http://localhost:8005")
KPI_API_BASE     = os.getenv("KPI_API_BASE", "https://api.campus.kpi.ua")

# ── Event Schemas ────────────────────────────────────────────────────────────

class InviteTarget(BaseModel):
    user_ids:    list[str] = []
    groups:      list[str] = []
    departments: list[str] = []

class CreateEventRequest(BaseModel):
    title:       str
    description: Optional[str] = None
    event_type:  str
    start_time:  datetime
    end_time:    Optional[datetime] = None
    location:    Optional[str] = None
    created_by:  str
    invite:      InviteTarget = InviteTarget()

class UpdateEventRequest(BaseModel):
    title:       Optional[str] = None
    description: Optional[str] = None
    event_type:  Optional[str] = None
    start_time:  Optional[datetime] = None
    end_time:    Optional[datetime] = None
    location:    Optional[str] = None

class RsvpRequest(BaseModel):
    user_id: str
    status:  str

# ── Admin Schemas ────────────────────────────────────────────────────────────

class UpdateUserRequest(BaseModel):
    full_name:  Optional[str]  = None
    email:      Optional[str]  = None
    is_active:  Optional[bool] = None

class UpdateStudentRequest(BaseModel):
    group_name: Optional[str] = None

class UpdateTeacherRequest(BaseModel):
    department:      Optional[str] = None
    position:        Optional[str] = None
    kpi_lecturer_id: Optional[str] = None

# ── Schemas ───────────────────────────────────────────────────────────────────

class LoginRequest(BaseModel):
    email: str
    password: str

class RegisterRequest(BaseModel):
    full_name: str
    email: str
    password: str
    role_code: str
    group_name: Optional[str] = None
    department: Optional[str] = None
    position: Optional[str] = None

class CreateSlotRequest(BaseModel):
    teacher_user_id: str
    start_time: datetime
    end_time:   datetime
    format:     str = "offline"
    location:   Optional[str] = None
    slot_type:  Optional[str] = None

class CreateRequestRequest(BaseModel):
    student_user_id:   str
    slot_id:           str
    topic:             Optional[str] = None
    comment:           Optional[str] = None
    participant_ids:   list[str] = []
    with_group:        bool = False
    group_name:        Optional[str] = None
    student_full_name: Optional[str] = None
    force:             bool = False

class ReviewRequestRequest(BaseModel):
    request_id: str
    teacher_user_id: str
    action: str
    comment: Optional[str] = None

class CancelRequestRequest(BaseModel):
    request_id: str
    student_user_id: str

class CancelConsultationRequest(BaseModel):
    consultation_id: str
    user_id: str

class LinkKpiRequest(BaseModel):
    user_id: str
    kpi_lecturer_id: str

# ── App ───────────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app):
    global _http_client
    limits = httpx.Limits(max_keepalive_connections=20, max_connections=50)
    _http_client = httpx.AsyncClient(timeout=10.0, limits=limits)
    yield
    if _http_client:
        await _http_client.aclose()

app = FastAPI(title="Aggregator / BFF", version="1.0.0", lifespan=lifespan)

# Один persistent HTTP client — keep-alive з'єднання, не створюємо нове TCP кожного разу
_http_client: httpx.AsyncClient = None

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Helpers ───────────────────────────────────────────────────────────────────

async def proxy(method: str, url: str, **kwargs):
    """Проксі-запит до внутрішнього сервісу з перетворенням помилок."""
    # Серіалізуємо datetime в рядки якщо є в json
    if "json" in kwargs:
        import json as _json
        from datetime import datetime as _dt
        def _default(o):
            if isinstance(o, _dt): return o.isoformat()
            raise TypeError(f"Not serializable: {type(o)}")
        kwargs["content"] = _json.dumps(kwargs.pop("json"), default=_default).encode()
        kwargs.setdefault("headers", {})["Content-Type"] = "application/json"
    try:
        client = _http_client or httpx.AsyncClient(timeout=10.0)
        r = await client.request(method, url, **kwargs)
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", r.text)
            except Exception:
                detail = r.text
            raise HTTPException(status_code=r.status_code, detail=detail)
        return r.json()
    except httpx.ConnectError:
        raise HTTPException(status_code=503, detail=f"Сервіс недоступний: {url}")
    except HTTPException:
        raise
    except Exception as e:
        import traceback
        print(f"[PROXY ERROR] {method} {url}: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=502, detail=str(e))


async def find_kpi_lecturer_id(full_name: str) -> Optional[str]:
    """Шукає KPI ID викладача по ФІО."""
    try:
        r = await _http_client.get(f"{INTEGRATION_URL}/api/v1/kpi/teachers")
        if r.status_code != 200:
            return None
        teachers = r.json()
        if not isinstance(teachers, list):
            teachers = teachers.get("data", [])

        name_lower = full_name.lower().strip()
        for t in teachers:
            t_name = (t.get("name") or t.get("fullName") or "").lower().strip()
            if t_name == name_lower:
                return str(t.get("id") or t.get("lecturerId") or "")
        # Якщо точного збігу нема — спробуємо частковий
        for t in teachers:
            t_name = (t.get("name") or t.get("fullName") or "").lower().strip()
            if name_lower in t_name or t_name in name_lower:
                return str(t.get("id") or t.get("lecturerId") or "")
    except Exception:
        pass
    return None

# ── Health ────────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {"status": "ok", "service": "aggregator"}

# ── Auth ──────────────────────────────────────────────────────────────────────

@app.post("/auth/login")
async def login(data: LoginRequest):
    result = await proxy("POST", f"{IDENTITY_URL}/login", json=data.dict())

    user_id   = result.get("user_id")
    roles     = result.get("roles", [])
    full_name = result.get("full_name", "")

    # Завантажити профіль (group_name для студента, kpi_lecturer_id для викладача)
    profile = {}
    try:
        profile = await proxy("GET", f"{IDENTITY_URL}/users/{user_id}/profile")
    except Exception:
        pass

    # Якщо викладач і ще немає kpi_lecturer_id — спробувати автоприв'язку
    if "TEA" in roles and not profile.get("kpi_lecturer_id"):
        kpi_id = await find_kpi_lecturer_id(full_name)
        if kpi_id:
            try:
                await proxy(
                    "POST",
                    f"{IDENTITY_URL}/teachers/link-kpi",
                    json={"user_id": user_id, "kpi_lecturer_id": kpi_id},
                )
                profile["kpi_lecturer_id"] = kpi_id
            except Exception:
                pass

    return {
        **result,
        "group_name":      profile.get("group_name"),
        "department":      profile.get("department"),
        "position":        profile.get("position"),
        "kpi_lecturer_id": profile.get("kpi_lecturer_id"),
    }


@app.post("/auth/register")
async def register(data: RegisterRequest):
    result = await proxy("POST", f"{IDENTITY_URL}/register", json=data.dict())

    # Якщо викладач — одразу спробувати прив'язку KPI
    if data.role_code == "TEA":
        user_id = result.get("user_id")
        kpi_id  = await find_kpi_lecturer_id(data.full_name)
        if kpi_id and user_id:
            try:
                await proxy(
                    "POST",
                    f"{IDENTITY_URL}/teachers/link-kpi",
                    json={"user_id": user_id, "kpi_lecturer_id": kpi_id},
                )
                result["kpi_lecturer_id"] = kpi_id
            except Exception:
                pass

    return result


@app.get("/users/{user_id}/profile")
async def get_user_profile(user_id: str):
    """Публічний профіль будь-якого юзера (ФІО для відображення)."""
    return await proxy("GET", f"{IDENTITY_URL}/users/{user_id}/profile")

@app.get("/me/profile")
async def get_profile(user_id: str = Query(...)):
    return await proxy("GET", f"{IDENTITY_URL}/users/{user_id}/profile")

# ── KPI Schedule ──────────────────────────────────────────────────────────────

@app.get("/kpi/groups")
async def kpi_groups():
    return await proxy("GET", f"{INTEGRATION_URL}/api/v1/kpi/groups")


@app.get("/kpi/groups/search")
async def kpi_groups_search(q: str = Query(...)):
    return await proxy("GET", f"{INTEGRATION_URL}/api/v1/kpi/groups/search", params={"q": q})


@app.get("/kpi/teachers")
async def kpi_teachers():
    return await proxy("GET", f"{INTEGRATION_URL}/api/v1/kpi/teachers")


@app.get("/kpi/schedule/group/{group_id}")
async def kpi_group_schedule(group_id: str, week_start: str = Query(...)):
    return await proxy(
        "GET",
        f"{INTEGRATION_URL}/api/v1/kpi/schedule/group/{group_id}",
        params={"week_start": week_start},
    )


@app.get("/kpi/schedule/teacher/{teacher_id}")
async def kpi_teacher_schedule(teacher_id: str, week_start: str = Query(...)):
    return await proxy(
        "GET",
        f"{INTEGRATION_URL}/api/v1/kpi/schedule/teacher/{teacher_id}",
        params={"week_start": week_start},
    )

NOTIFICATION_URL = os.getenv("NOTIFICATION_SERVICE_URL", "http://localhost:8006")

# ── JWT Auth ──────────────────────────────────────────────────────────────────
import jwt as _pyjwt
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

_JWT_SECRET    = os.getenv("JWT_SECRET", "change-me-in-production-please")
_JWT_ALGORITHM = "HS256"
_bearer        = HTTPBearer(auto_error=False)

def get_current_user_id(
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
) -> str:
    if not credentials:
        raise HTTPException(status_code=401, detail="Необхідна авторизація")
    try:
        payload = _pyjwt.decode(credentials.credentials, _JWT_SECRET, algorithms=[_JWT_ALGORITHM])
        if payload.get("type") != "access":
            raise HTTPException(status_code=401, detail="Невірний тип токена")
        return payload["sub"]
    except _pyjwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Токен прострочений")
    except _pyjwt.InvalidTokenError as e:
        raise HTTPException(status_code=401, detail=f"Невірний токен: {e}")

# ── Google Calendar ───────────────────────────────────────────────────────────

@app.get("/google/status")
async def google_status(user_id: str = Depends(get_current_user_id)):
    return await proxy("GET", f"{INTEGRATION_URL}/api/v1/google/auth/status", params={"user_id": user_id})


@app.get("/google/connect")
async def google_connect(user_id: str = Query(...)):
    return await proxy("GET", f"{INTEGRATION_URL}/api/v1/google/auth/connect", params={"user_id": user_id})


@app.delete("/google/disconnect")
async def google_disconnect(user_id: str = Query(...)):
    return await proxy("DELETE", f"{INTEGRATION_URL}/api/v1/google/auth/disconnect", params={"user_id": user_id})


@app.get("/google/freebusy")
async def google_freebusy(
    user_id:  str = Query(...),
    time_min: str = Query(...),
    time_max: str = Query(...),
):
    return await proxy(
        "GET",
        f"{INTEGRATION_URL}/api/v1/google/calendar/freebusy",
        params={"user_id": user_id, "time_min": time_min, "time_max": time_max},
    )


@app.get("/google/calendars")
async def google_calendars(user_id: str = Query(...)):
    return await proxy("GET", f"{INTEGRATION_URL}/api/v1/google/calendar/calendars", params={"user_id": user_id})

# ── Consultations — Slots ─────────────────────────────────────────────────────

@app.get("/consultations/slots")
async def get_slots(teacher_id: str = Query(...)):
    """Слоти викладача за його user_id."""
    return await proxy("GET", f"{CONSULTATION_URL}/slots/teacher/{teacher_id}")


@app.post("/consultations/slots/create")
async def create_slot(data: CreateSlotRequest):
    return await proxy("POST", f"{CONSULTATION_URL}/slots/create", json=data.dict())


class ConsultStatusUpdate(BaseModel):
    status: str

@app.patch("/consultations/requests/{request_id}/status")
async def update_consultation_request_status(request_id: str, body: ConsultStatusUpdate, user_id: str = Query(...)):
    return await proxy("PATCH", f"{CONSULTATION_URL}/requests/{request_id}/status",
                       params={"user_id": user_id}, json={"status": body.status})

@app.get("/consultations/requests/teacher/{teacher_user_id}")
async def get_teacher_requests(teacher_user_id: str):
    return await proxy("GET", f"{CONSULTATION_URL}/requests/teacher/{teacher_user_id}")

@app.get("/consultations/slots/{slot_id}")
async def get_slot(slot_id: str):
    return await proxy("GET", f"{CONSULTATION_URL}/slots/{slot_id}")

@app.delete("/consultations/slots/{slot_id}")
async def delete_slot(slot_id: str):
    return await proxy("DELETE", f"{CONSULTATION_URL}/slots/{slot_id}")

# ── Consultations — Requests ──────────────────────────────────────────────────

@app.post("/consultations/request")
async def create_request(data: CreateRequestRequest):
    return await proxy("POST", f"{CONSULTATION_URL}/requests/create", json=data.dict())


@app.post("/consultations/review")
async def review_request(data: ReviewRequestRequest):
    return await proxy("POST", f"{CONSULTATION_URL}/requests/review", json=data.dict())


@app.post("/consultations/cancel/request")
async def cancel_request(data: CancelRequestRequest):
    return await proxy("POST", f"{CONSULTATION_URL}/requests/cancel", json=data.dict())


@app.get("/consultations/requests/{user_id}")
async def get_user_requests(user_id: str):
    return await proxy("GET", f"{CONSULTATION_URL}/requests/user/{user_id}")

# ── Consultations — Consultations ─────────────────────────────────────────────

@app.post("/consultations/cancel")
async def cancel_consultation(data: CancelConsultationRequest):
    return await proxy("POST", f"{CONSULTATION_URL}/consultations/cancel", json=data.dict())


@app.get("/consultations/{consultation_id}")
async def get_consultation(consultation_id: str):
    return await proxy("GET", f"{CONSULTATION_URL}/consultations/{consultation_id}")

# ── Teachers ──────────────────────────────────────────────────────────────────

# ── Нотифікації ──────────────────────────────────────────────────────────────
@app.get("/notifications")
async def get_notifications(unread_only: bool = False, user_id: str = Depends(get_current_user_id)):
    return await proxy("GET", f"{NOTIFICATION_URL}/notifications",
                       params={"user_id": user_id, "unread_only": unread_only})

@app.get("/notifications/unread-count")
async def get_unread_count(user_id: str = Depends(get_current_user_id)):
    return await proxy("GET", f"{NOTIFICATION_URL}/notifications/unread-count",
                       params={"user_id": user_id})

@app.patch("/notifications/{notification_id}/read")
async def mark_read(notification_id: str):
    return await proxy("PATCH", f"{NOTIFICATION_URL}/notifications/{notification_id}/read")

@app.patch("/notifications/read-all")
async def mark_all_read(user_id: str = Depends(get_current_user_id)):
    return await proxy("PATCH", f"{NOTIFICATION_URL}/notifications/read-all",
                       params={"user_id": user_id})

# ── Нотифікації ───────────────────────────────────────────────────────────────
@app.get("/notifications/unread")
async def get_unread_notifications(user_id: str = Depends(get_current_user_id)):
    return await proxy("GET", f"{NOTIFICATION_URL}/notifications/unread",
                       params={"user_id": user_id})

@app.get("/notifications/count")
async def get_notification_count(user_id: str = Depends(get_current_user_id)):
    return await proxy("GET", f"{NOTIFICATION_URL}/notifications/count",
                       params={"user_id": user_id})

@app.patch("/notifications/read")
async def mark_notifications_read(
    user_id: str = Depends(get_current_user_id),
    notification_id: Optional[str] = Query(None),
):
    return await proxy("PATCH", f"{NOTIFICATION_URL}/notifications/read",
                       params={"user_id": user_id, "notification_id": notification_id})

@app.get("/consultations/requests/student/{student_user_id}")
async def get_student_requests(student_user_id: str):
    return await proxy("GET", f"{CONSULTATION_URL}/requests/student/{student_user_id}")

# ── Теги ─────────────────────────────────────────────────────────────────────
@app.get("/tags")
async def get_all_tags():
    return await proxy("GET", f"{IDENTITY_URL}/tags")

@app.post("/tags")
async def create_tag(data: dict):
    return await proxy("POST", f"{IDENTITY_URL}/tags", json=data)

@app.delete("/tags/{tag_id}")
async def delete_tag(tag_id: str):
    return await proxy("DELETE", f"{IDENTITY_URL}/tags/{tag_id}")

@app.get("/teachers/{user_id}/tags")
async def get_teacher_tags(user_id: str):
    return await proxy("GET", f"{IDENTITY_URL}/teachers/{user_id}/tags")

@app.put("/teachers/{user_id}/tags")
async def assign_tags(user_id: str, data: dict):
    return await proxy("PUT", f"{IDENTITY_URL}/teachers/{user_id}/tags", json=data)

@app.get("/tags/{tag_id}/teachers")
async def search_teachers_by_tag(tag_id: str):
    return await proxy("GET", f"{IDENTITY_URL}/tags/{tag_id}/teachers")

# ── Посилання на предмети ─────────────────────────────────────────────────────
@app.get("/teachers/{teacher_id}/subject-links/resolve")
async def resolve_subject_link(teacher_id: str, subject: str = Query(...), group_name: str = Query(""), lesson_type: str = Query("")):
    return await proxy("GET", f"{IDENTITY_URL}/teachers/{teacher_id}/subject-links/resolve",
                       params={"subject": subject, "group_name": group_name, "lesson_type": lesson_type})

@app.get("/teachers/{teacher_id}/subject-links")
async def get_subject_links(teacher_id: str):
    return await proxy("GET", f"{IDENTITY_URL}/teachers/{teacher_id}/subject-links")

@app.put("/teachers/{teacher_id}/subject-links")
async def upsert_subject_link(teacher_id: str, body: dict):
    return await proxy("PUT", f"{IDENTITY_URL}/teachers/{teacher_id}/subject-links", json=body)

@app.delete("/teachers/{teacher_id}/subject-links/{link_id}")
async def delete_subject_link(teacher_id: str, link_id: str):
    return await proxy("DELETE", f"{IDENTITY_URL}/teachers/{teacher_id}/subject-links/{link_id}")

@app.post("/teachers/link-kpi")
async def link_kpi(data: LinkKpiRequest):
    return await proxy("POST", f"{IDENTITY_URL}/teachers/link-kpi", json=data.dict())


@app.get("/teachers/by-kpi/{kpi_lecturer_id}")
async def get_teacher_by_kpi(kpi_lecturer_id: str):
    return await proxy("GET", f"{IDENTITY_URL}/teachers/by-kpi/{kpi_lecturer_id}")

# ── Users search (для запрошень на події) ───────────────────────────────────

@app.post("/users/batch-names")
async def batch_user_names(user_ids: list[str]):
    return await proxy("POST", f"{IDENTITY_URL}/users/batch-names", json=user_ids)

@app.get("/users/search")
async def search_users(q: str = Query(...), user_id: str = Query(...)):
    """Пошук юзерів по ПІБ — доступний будь-якому авторизованому."""
    try:
        r = await _http_client.get(f"{IDENTITY_URL}/users/search", params={"q": q})
        if r.status_code >= 400:
            return []
        return r.json()
    except Exception:
        return []

# ── Admin ────────────────────────────────────────────────────────────────────

@app.get("/admin/users")
async def admin_get_users(admin_id: str = Query(...)):
    return await proxy("GET", f"{IDENTITY_URL}/admin/users", params={"admin_id": admin_id})

@app.patch("/admin/users/{user_id}")
async def admin_update_user(user_id: str, admin_id: str = Query(...), data: UpdateUserRequest = None):
    return await proxy("PATCH", f"{IDENTITY_URL}/admin/users/{user_id}",
                       params={"admin_id": admin_id}, json=data.dict(exclude_none=True))

@app.patch("/admin/students/{user_id}")
async def admin_update_student(user_id: str, admin_id: str = Query(...), data: UpdateStudentRequest = None):
    return await proxy("PATCH", f"{IDENTITY_URL}/admin/students/{user_id}",
                       params={"admin_id": admin_id}, json=data.dict(exclude_none=True))

@app.patch("/admin/teachers/{user_id}")
async def admin_update_teacher(user_id: str, admin_id: str = Query(...), data: UpdateTeacherRequest = None):
    return await proxy("PATCH", f"{IDENTITY_URL}/admin/teachers/{user_id}",
                       params={"admin_id": admin_id}, json=data.dict(exclude_none=True))

@app.delete("/admin/users/{user_id}")
async def admin_delete_user(user_id: str, admin_id: str = Query(...)):
    return await proxy("DELETE", f"{IDENTITY_URL}/admin/users/{user_id}",
                       params={"admin_id": admin_id})

# ── Events ───────────────────────────────────────────────────────────────────

@app.get("/events/my")
async def get_my_events(user_id: str = Depends(get_current_user_id)):
    return await proxy("GET", f"{EVENT_URL}/events/my", params={"user_id": user_id})

@app.get("/events")
async def get_events(
    date_from: Optional[str] = Query(None),
    date_to:   Optional[str] = Query(None),
    user_id:   str = Depends(get_current_user_id),
):
    return await proxy("GET", f"{EVENT_URL}/events",
                       params={"user_id": user_id, "date_from": date_from, "date_to": date_to})

@app.post("/events")
async def create_event(data: CreateEventRequest):
    return await proxy("POST", f"{EVENT_URL}/events", json=data.dict())

@app.patch("/events/{event_id}")
async def update_event(event_id: str, user_id: str = Query(...), data: UpdateEventRequest = None):
    return await proxy("PATCH", f"{EVENT_URL}/events/{event_id}",
                       params={"user_id": user_id}, json=data.dict(exclude_none=True))

@app.delete("/events/{event_id}")
async def delete_event(event_id: str, user_id: str = Query(...)):
    return await proxy("DELETE", f"{EVENT_URL}/events/{event_id}", params={"user_id": user_id})

@app.post("/events/{event_id}/rsvp")
async def rsvp(event_id: str, data: RsvpRequest):
    return await proxy("POST", f"{EVENT_URL}/events/{event_id}/rsvp", json=data.dict())

@app.get("/events/{event_id}/participants")
async def get_participants(event_id: str):
    return await proxy("GET", f"{EVENT_URL}/events/{event_id}/participants")

@app.get("/invitations/pending")
async def get_pending_invitations(user_id: str = Query(...)):
    return await proxy("GET", f"{EVENT_URL}/invitations/pending", params={"user_id": user_id})

# ── Time recommendation ──────────────────────────────────────────────────────

class RecommendRequest(BaseModel):
    date:             str           # "yyyy-MM-dd"
    duration:         int = 60      # хвилин
    organizer_id:     Optional[str] = None
    organizer_kpi_id: Optional[str] = None
    invitee_ids:      list[str] = []   # user_id запрошених
    invitee_kpi_ids:  list[str] = []   # kpi_lecturer_id запрошених викладачів
    groups:           list[str] = []

@app.post("/events/recommend-time")
async def recommend_time(data: RecommendRequest):
    """Проксі до availability_service — рекомендація часу."""
    # Більший таймаут — робить багато зовнішніх запитів до КПІ API
    try:
        r = await _http_client.request("POST", f"{AVAILABILITY_URL}/recommend",
                                        json=data.dict(), timeout=60.0)
        if r.status_code >= 400:
            try: detail = r.json().get("detail", r.text)
            except: detail = r.text
            raise HTTPException(status_code=r.status_code, detail=detail)
        return r.json()
    except httpx.ReadTimeout:
        raise HTTPException(status_code=504,
            detail="Рекомендація часу зайняла забагато часу. Спробуйте ще раз або зменшіть кількість запрошених.")


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    uvicorn.run("aggregator:app", host="0.0.0.0", port=8003, reload=True)
