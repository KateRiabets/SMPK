import uuid
import asyncio
from contextlib import asynccontextmanager
import httpx
import psycopg
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from datetime import datetime
from typing import Optional, Literal
from dotenv import load_dotenv
import os
import uvicorn
from fastapi.middleware.cors import CORSMiddleware

load_dotenv()

PG_HOST                  = os.getenv("PG_HOST")
PG_PORT                  = int(os.getenv("PG_PORT"))
PG_USER                  = os.getenv("PG_USER")
PG_PASSWORD              = os.getenv("PG_PASSWORD")
TARGET_DB                = os.getenv("CONSULTATIONS_DB")
IDENTITY_SERVICE_URL     = os.getenv("IDENTITY_SERVICE_URL")
AVAILABILITY_SERVICE_URL = os.getenv("AVAILABILITY_SERVICE_URL")
INTEGRATION_SERVICE_URL  = os.getenv("INTEGRATION_SERVICE_URL", "http://localhost:8004")
EVENT_URL                = os.getenv("EVENT_SERVICE_URL",        "http://localhost:8005")
INTEGRATION_URL          = os.getenv("INTEGRATION_SERVICE_URL",  "http://localhost:8004")
NOTIFICATION_URL         = os.getenv("NOTIFICATION_SERVICE_URL", "http://localhost:8006")


# =========================
# ХЕЛПЕР — ВІДПРАВКА НОТИФІКАЦІЙ
# =========================
async def sync_to_google(user_id, internal_type, internal_id, title, description, start, end):
    try:
        r = await _http_client.post(
            f"{INTEGRATION_URL}/api/v1/google/calendar/sync/event",
            json={"user_id": user_id, "internal_type": internal_type,
                  "internal_id": internal_id, "title": title,
                  "description": description or "",
                  "start": start.isoformat() if hasattr(start,"isoformat") else str(start),
                  "end":   end.isoformat()   if hasattr(end,  "isoformat") else str(end)})
        print(f"[GOOGLE] {internal_type} {internal_id}: {r.status_code}")
    except Exception as e:
        print(f"[GOOGLE] error: {e}")

async def push_notification(user_id: str, type: str, title: str, body: str,
                             link_type: str = None, link_id: str = None):
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            await client.post(f"{NOTIFICATION_URL}/notifications", json={
                "user_id": user_id, "type": type, "title": title,
                "body": body, "link_type": link_type, "link_id": link_id,
            })
    except Exception as e:
        print(f"[NOTIF] Помилка: {e}")

# =========================
# СХЕМИ
# =========================
class CreateSlotRequest(BaseModel):
    teacher_user_id: str
    start_time: datetime
    end_time: datetime
    format: Literal["offline", "online"] = "offline"
    location: Optional[str] = None
    slot_type: Optional[str] = None


class CreateRequestRequest(BaseModel):
    student_user_id:   str
    slot_id:           str
    topic:             Optional[str] = None
    comment:           Optional[str] = None
    participant_ids:   list[str] = Field(default_factory=list)
    with_group:        bool = False
    group_name:        Optional[str] = None
    student_full_name: Optional[str] = None
    force:             bool = False


class ReviewRequestRequest(BaseModel):
    request_id: str
    teacher_user_id: str
    action: str   # APPROVE | REJECT
    comment: Optional[str] = None


class CancelRequestRequest(BaseModel):
    request_id: str
    student_user_id: str


class CancelConsultationRequest(BaseModel):
    consultation_id: str
    user_id: str


class StatusUpdate(BaseModel):
    status: str


# =========================
# APP
# =========================


_http_client: httpx.AsyncClient = None
_db_pool = None

@asynccontextmanager
async def lifespan(app):
    global _http_client, _db_pool
    from psycopg_pool import AsyncConnectionPool
    _http_client = httpx.AsyncClient(timeout=8.0,
        limits=httpx.Limits(max_keepalive_connections=10, max_connections=30))
    _db_pool = AsyncConnectionPool(
        f"host={PG_HOST} port={PG_PORT} user={PG_USER} password={PG_PASSWORD} dbname={TARGET_DB}",
        min_size=2, max_size=10, open=False)
    await _db_pool.open()
    yield
    await _http_client.aclose()
    await _db_pool.close()
app = FastAPI(title="Consultation Service")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# =========================
# СЕРВІС
# =========================
class ConsultationService:
    def __init__(self, identity_url: str, availability_url: str):
        self.conninfo = (
            f"host={PG_HOST} port={PG_PORT} "
            f"user={PG_USER} password={PG_PASSWORD} "
            f"dbname={TARGET_DB}"
        )
        self.identity_url = identity_url
        self.availability_url = availability_url

    async def connect(self):
        return await psycopg.AsyncConnection.connect(self.conninfo, autocommit=False)

    # =========================
    # ПЕРЕВІРКА РОЛІ
    # =========================
    async def check_user_role(self, user_id: str, expected_role: str):
        try:
            async with httpx.AsyncClient() as client:
                r = await client.get(
                    f"{self.identity_url}/users/{user_id}/role",
                    timeout=5.0,
                )
        except httpx.ConnectError:
            raise HTTPException(status_code=503, detail="Identity сервіс недоступний.")

        if r.status_code == 404:
            raise HTTPException(status_code=404, detail="Користувача не знайдено.")
        if r.status_code == 403:
            raise HTTPException(status_code=403, detail="Акаунт деактивовано.")
        if r.status_code != 200:
            raise HTTPException(status_code=502, detail="Помилка перевірки користувача.")

        if expected_role not in r.json().get("roles", []):
            raise HTTPException(
                status_code=403,
                detail=f"Користувач не має ролі '{expected_role}'.",
            )

    # =========================
    # AVAILABILITY — РЕЗЕРВУВАННЯ
    # =========================
    async def availability_reserve(
        self,
        request_id: str,
        resource_type: str,
        resource_id: str,
        start_time: datetime,
        end_time: datetime,
        purpose: str,
    ):
        try:
            async with httpx.AsyncClient() as client:
                r = await client.post(
                    f"{self.availability_url}/reserve",
                    json={
                        "request_id": request_id,
                        "resource_type": resource_type,
                        "resource_id": resource_id,
                        "start_time": start_time.isoformat(),
                        "end_time": end_time.isoformat(),
                        "purpose": purpose,
                    },
                    timeout=5.0,
                )
        except httpx.ConnectError:
            raise HTTPException(status_code=503, detail="Availability сервіс недоступний.")

        if r.status_code == 409:
            raise HTTPException(status_code=409, detail="Ресурс вже зайнятий в цей час.")
        if r.status_code != 200:
            raise HTTPException(status_code=502, detail="Помилка резервування.")

    # =========================
    # AVAILABILITY — ПІДТВЕРДЖЕННЯ
    # =========================
    async def availability_confirm(self, request_id: str, source: str, source_ref: str):
        try:
            async with httpx.AsyncClient() as client:
                r = await client.post(
                    f"{self.availability_url}/confirm",
                    json={"request_id": request_id, "source": source, "source_ref": source_ref},
                    timeout=5.0,
                )
        except httpx.ConnectError:
            raise HTTPException(status_code=503, detail="Availability сервіс недоступний.")

        if r.status_code != 200:
            raise HTTPException(status_code=502, detail="Помилка підтвердження резервування.")

    # =========================
    # AVAILABILITY — ЗВІЛЬНЕННЯ
    # =========================
    async def availability_release(self, source: str, source_ref: str):
        try:
            async with httpx.AsyncClient() as client:
                r = await client.post(
                    f"{self.availability_url}/release",
                    json={"source": source, "source_ref": source_ref},
                    timeout=5.0,
                )
        except httpx.ConnectError:
            raise HTTPException(status_code=503, detail="Availability сервіс недоступний.")

        if r.status_code != 200:
            raise HTTPException(status_code=502, detail="Помилка звільнення ресурсу.")

    # =========================
    # СЛОТИ — СТВОРИТИ
    # =========================
    async def create_slot(self, data: CreateSlotRequest) -> dict:
        await self.check_user_role(data.teacher_user_id, "TEA")

        if data.end_time <= data.start_time:
            raise HTTPException(status_code=400, detail="Час закінчення має бути пізніше початку.")
        if (data.end_time - data.start_time).total_seconds() < 900:
            raise HTTPException(status_code=400, detail="Мінімальна тривалість слоту — 15 хвилин.")

        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT 1
                    FROM slots
                    WHERE teacher_user_id = %s
                      AND start_time < %s
                      AND end_time > %s
                    """,
                    (data.teacher_user_id, data.end_time, data.start_time),
                )
                if await cur.fetchone():
                    raise HTTPException(
                        status_code=409,
                        detail="Цей час перекривається з існуючим слотом консультації.",
                    )

                slot_id = str(uuid.uuid4())
                await cur.execute(
                    """
                    INSERT INTO slots (
                        id_slot,
                        teacher_user_id,
                        start_time,
                        end_time,
                        is_available,
                        format,
                        location,
                        slot_type
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        slot_id,
                        data.teacher_user_id,
                        data.start_time,
                        data.end_time,
                        True,
                        data.format,
                        data.location,
                        data.slot_type,
                    ),
                )
            await conn.commit()

        return {"slot_id": slot_id}

    # =========================
    # СЛОТИ — ВИДАЛИТИ
    # =========================
    async def delete_slot(self, slot_id: str) -> dict:
        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT id_slot FROM slots WHERE id_slot = %s",
                    (slot_id,),
                )
                if not await cur.fetchone():
                    raise HTTPException(status_code=404, detail="Слот не знайдено.")

                await cur.execute(
                    "SELECT 1 FROM requests WHERE slot_id = %s AND status IN ('PENDING', 'APPROVED')",
                    (slot_id,),
                )
                if await cur.fetchone():
                    raise HTTPException(
                        status_code=409,
                        detail="На цей слот є активні заявки. Спочатку скасуйте їх.",
                    )

                await cur.execute("DELETE FROM slots WHERE id_slot = %s", (slot_id,))
            await conn.commit()

        return {"slot_id": slot_id, "status": "deleted"}

    # =========================
    # СЛОТИ — ОТРИМАТИ ОДИН
    # =========================
    async def get_slot(self, slot_id: str) -> dict:
        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id_slot, teacher_user_id, start_time, end_time, is_available,
                           format, location, slot_type
                    FROM slots
                    WHERE id_slot = %s
                    """,
                    (slot_id,),
                )
                row = await cur.fetchone()

        if not row:
            raise HTTPException(status_code=404, detail="Слот не знайдено.")

        return {
            "slot_id": str(row[0]),
            "teacher_user_id": str(row[1]),
            "start_time": row[2].isoformat(),
            "end_time": row[3].isoformat(),
            "is_available": row[4],
            "format": row[5] or "offline",
            "location": row[6],
            "slot_type": row[7],
        }

    # =========================
    # СЛОТИ — СПИСОК ВИКЛАДАЧА
    # =========================
    async def get_teacher_slots(self, teacher_user_id: str) -> list:
        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id_slot, teacher_user_id, start_time, end_time, is_available,
                           format, location, slot_type
                    FROM slots
                    WHERE teacher_user_id = %s
                    ORDER BY start_time
                    """,
                    (teacher_user_id,),
                )
                rows = await cur.fetchall()

        return [
            {
                "slot_id": str(r[0]),
                "teacher_user_id": str(r[1]),
                "start_time": r[2].isoformat(),
                "end_time": r[3].isoformat(),
                "is_available": r[4],
                "format": r[5] or "offline",
                "location": r[6],
                "slot_type": r[7],
            }
            for r in rows
        ]

    # =========================
    # ЗАЯВКИ — СТВОРИТИ
    # =========================
    # =========================
    # НАДСИЛАННЯ НОТИФІКАЦІЙ
    # =========================
    async def _notify(self, user_id: str, type_: str, title: str,
                      body: str = None, link_type: str = None, link_id: str = None):
        try:
            async with httpx.AsyncClient(timeout=3) as client:
                await client.post(f"{NOTIFICATION_URL}/notifications", json={
                    "user_id": user_id, "type": type_, "title": title,
                    "body": body, "link_type": link_type, "link_id": link_id,
                })
        except Exception as e:
            print(f"[NOTIFY] Помилка: {e}")

    # =========================
    # ПЕРЕВІРКА НАКЛАДОК СТУДЕНТА
    # =========================
    async def check_student_schedule_conflict(
        self, student_user_id: str, start_time: datetime, end_time: datetime
    ) -> dict:
        """
        Перевіряє чи є у студента пари КПІ в цей час.
        Кроки: 1) group_name з Identity, 2) group_id з КПІ, 3) розклад групи
        """
        from datetime import timedelta as tdelta

        # 1. group_name з Identity
        group_name = None
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                r = await client.get(f"{IDENTITY_SERVICE_URL}/users/{student_user_id}/profile")
                if r.status_code == 200:
                    group_name = r.json().get("group_name")
        except Exception as e:
            print(f"[CONFLICT] Профіль: {e}")

        if not group_name:
            print(f"[CONFLICT] group_name не знайдено для {student_user_id}")
            return {"has_conflict": False, "reason": None}

        print(f"[CONFLICT] Перевіряємо group={group_name} time={start_time}")

        # 2. Знаходимо KPI group_id по назві
        kpi_group_id = None
        try:
            async with httpx.AsyncClient(timeout=8) as client:
                r = await client.get(f"{INTEGRATION_SERVICE_URL}/api/v1/kpi/groups")
                if r.status_code == 200:
                    found = next(
                        (g for g in r.json() if g.get("name","").lower() == group_name.lower()),
                        None
                    )
                    if found:
                        kpi_group_id = found.get("id")
                    print(f"[CONFLICT] Шукаємо '{group_name}' → found={found}")
        except Exception as e:
            print(f"[CONFLICT] Групи КПІ: {e}")

        if not kpi_group_id:
            return {"has_conflict": False, "reason": None}

        # 3. Розклад і перевірка
        weekday_uk  = ["Пн","Вт","Ср","Чт","Пт","Сб","Нд"][start_time.weekday()]
        date_str    = start_time.date().isoformat()
        days_to_mon = start_time.weekday()
        week_start  = (start_time - tdelta(days=days_to_mon)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        try:
            async with httpx.AsyncClient(timeout=8) as client:
                r = await client.get(
                    f"{INTEGRATION_SERVICE_URL}/api/v1/kpi/schedule/group/{kpi_group_id}",
                    params={"week_start": week_start.isoformat()}
                )
                if r.status_code != 200:
                    return {"has_conflict": False, "reason": None}
                sched = r.json()

            for week_key in ("scheduleFirstWeek", "scheduleSecondWeek"):
                for day in sched.get(week_key, []):
                    if day.get("day") != weekday_uk:
                        continue
                    for pair in day.get("pairs", []):
                        t = pair.get("time", "")
                        if not t:
                            continue
                        dates = pair.get("dates") or []
                        if dates and date_str not in dates:
                            continue
                        h, m = map(int, t.split(":")[:2])
                        from datetime import time as dtime
                        pair_start = datetime.combine(start_time.date(), dtime(h, m))
                        pair_end   = pair_start + tdelta(minutes=95)
                        # Порівнюємо без timezone
                        st = start_time.replace(tzinfo=None)
                        en = end_time.replace(tzinfo=None)
                        if st < pair_end and en > pair_start:
                            reason = f"{pair.get('name', 'Пара')} о {h:02d}:{m:02d}"
                            print(f"[CONFLICT] Знайдено: {reason}")
                            return {"has_conflict": True, "reason": reason}
        except Exception as e:
            print(f"[CONFLICT] Розклад: {e}")

        return {"has_conflict": False, "reason": None}

    async def create_request(self, data: CreateRequestRequest) -> dict:
        await self.check_user_role(data.student_user_id, "STU")
        for pid in data.participant_ids:
            await self.check_user_role(pid, "STU")

        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT id_slot, is_available, teacher_user_id, start_time, end_time FROM slots WHERE id_slot = %s",
                    (data.slot_id,),
                )
                slot = await cur.fetchone()

                if not slot:
                    raise HTTPException(status_code=404, detail="Слот не знайдено.")
                if not slot[1]:
                    raise HTTPException(status_code=409, detail="Слот вже зайнятий.")

                slot_id, _, teacher_user_id, start_time, end_time = slot
                request_id = str(uuid.uuid4())

                # Перевірка накладок студента з КПІ розкладом
                conflict = await self.check_student_schedule_conflict(
                    data.student_user_id, start_time, end_time
                )

                # Якщо є накладка і студент не підтвердив — повертаємо попередження без збереження
                if conflict.get("has_conflict") and not data.force:
                    raise HTTPException(
                        status_code=409,
                        detail={"type": "schedule_conflict", "reason": conflict["reason"]}
                    )

                await self.availability_reserve(
                    request_id=request_id,
                    resource_type="teacher",
                    resource_id=str(teacher_user_id),
                    start_time=start_time,
                    end_time=end_time,
                    purpose="consultation",
                )

                await cur.execute(
                    """
                    INSERT INTO requests (
                        id_request,
                        student_user_id,
                        teacher_user_id,
                        slot_id,
                        topic,
                        comment,
                        status,
                        with_group,
                        group_name
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        request_id,
                        data.student_user_id,
                        teacher_user_id,
                        data.slot_id,
                        data.topic,
                        data.comment,
                        "PENDING",
                        data.with_group,
                        data.group_name,
                    ),
                )

                all_participants = [data.student_user_id] + data.participant_ids
                for pid in all_participants:
                    await cur.execute(
                        "INSERT INTO request_participants (id, request_id, student_user_id) VALUES (%s, %s, %s)",
                        (str(uuid.uuid4()), request_id, pid),
                    )

                await cur.execute(
                    "UPDATE slots SET is_available = FALSE WHERE id_slot = %s",
                    (data.slot_id,),
                )
            await conn.commit()

        # Нотифікуємо викладача про новий запит
        student_name = data.student_full_name or "Студент"
        await self._notify(
            user_id   = str(teacher_user_id),
            type_     = "consultation_request",
            title     = "Новий запит на консультацію",
            body      = f"{student_name}: {data.topic or 'без теми'}",
            link_type = "consultation_request",
            link_id   = request_id,
        )

        return {
            "request_id": request_id,
            "status": "PENDING",
            "participants_count": len(all_participants),
        }

    # =========================
    # НАДСИЛАННЯ НОТИФІКАЦІЙ
    # =========================
    async def review_request(self, data: ReviewRequestRequest) -> dict:
        await self.check_user_role(data.teacher_user_id, "TEA")

        if data.action not in ("APPROVE", "REJECT"):
            raise HTTPException(status_code=400, detail="action має бути APPROVE або REJECT.")

        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT id_request, status, slot_id, student_user_id FROM requests WHERE id_request = %s AND teacher_user_id = %s",
                    (data.request_id, data.teacher_user_id),
                )
                req = await cur.fetchone()

                if not req:
                    raise HTTPException(status_code=404, detail="Заявку не знайдено або ви не є викладачем.")
                if req[1] != "PENDING":
                    raise HTTPException(status_code=409, detail=f"Заявка вже оброблена зі статусом '{req[1]}'.")

                request_id, _, slot_id, student_user_id = req
                consultation_id = None

                if data.action == "APPROVE":
                    await cur.execute(
                        "UPDATE requests SET status = 'APPROVED', comment = %s WHERE id_request = %s",
                        (data.comment, request_id),
                    )
                    await cur.execute("SELECT start_time FROM slots WHERE id_slot = %s", (slot_id,))
                    slot = await cur.fetchone()

                    consultation_id = str(uuid.uuid4())
                    await cur.execute(
                        """
                        INSERT INTO consultations (id_consultation, id_request, date_time, duration_minutes, status)
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        (consultation_id, request_id, slot[0], None, "SCHEDULED"),
                    )
                    await self.availability_confirm(
                        request_id=str(request_id),
                        source="consultation",
                        source_ref=str(consultation_id),
                    )

                elif data.action == "REJECT":
                    await cur.execute(
                        "UPDATE requests SET status = 'REJECTED', comment = %s WHERE id_request = %s",
                        (data.comment, request_id),
                    )
                    await cur.execute("UPDATE slots SET is_available = TRUE WHERE id_slot = %s", (slot_id,))
                    await self.availability_release(source="consultation", source_ref=str(request_id))

            await conn.commit()

        result = {"request_id": request_id, "action": data.action}
        if consultation_id:
            result["consultation_id"] = consultation_id
        return result

    # =========================
    # ЗАЯВКИ — СКАСУВАТИ (студент)
    # =========================
    async def cancel_request(self, data: CancelRequestRequest) -> dict:
        await self.check_user_role(data.student_user_id, "STU")

        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT id_request, status, slot_id FROM requests WHERE id_request = %s AND student_user_id = %s",
                    (data.request_id, data.student_user_id),
                )
                req = await cur.fetchone()

                if not req:
                    raise HTTPException(status_code=404, detail="Заявку не знайдено або ви не є автором.")
                if req[1] != "PENDING":
                    raise HTTPException(status_code=409, detail=f"Неможливо скасувати заявку зі статусом '{req[1]}'.")

                request_id, _, slot_id = req
                await cur.execute("UPDATE requests SET status = 'CANCELLED' WHERE id_request = %s", (request_id,))
                await cur.execute("UPDATE slots SET is_available = TRUE WHERE id_slot = %s", (slot_id,))
            await conn.commit()

        await self.availability_release(source="consultation", source_ref=str(request_id))
        return {"request_id": request_id, "status": "CANCELLED"}

    # =========================
    # КОНСУЛЬТАЦІЇ — СКАСУВАТИ
    # =========================
    async def cancel_consultation(self, data: CancelConsultationRequest) -> dict:
        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT c.id_consultation, c.status, c.id_request,
                           r.student_user_id, r.teacher_user_id, r.slot_id
                    FROM consultations c
                    JOIN requests r ON r.id_request = c.id_request
                    WHERE c.id_consultation = %s
                    """,
                    (data.consultation_id,),
                )
                row = await cur.fetchone()

                if not row:
                    raise HTTPException(status_code=404, detail="Консультацію не знайдено.")

                consultation_id, status, request_id, student_user_id, teacher_user_id, slot_id = row

                if data.user_id not in (str(student_user_id), str(teacher_user_id)):
                    raise HTTPException(status_code=403, detail="Ви не є учасником цієї консультації.")
                if status != "SCHEDULED":
                    raise HTTPException(status_code=409, detail=f"Неможливо скасувати консультацію зі статусом '{status}'.")

                await cur.execute(
                    "UPDATE consultations SET status = 'CANCELLED' WHERE id_consultation = %s",
                    (consultation_id,),
                )
                await cur.execute(
                    "UPDATE requests SET status = 'CANCELLED' WHERE id_request = %s",
                    (request_id,),
                )
                await cur.execute(
                    "UPDATE slots SET is_available = TRUE WHERE id_slot = %s",
                    (slot_id,),
                )
            await conn.commit()

        await self.availability_release(source="consultation", source_ref=str(consultation_id))
        return {"consultation_id": consultation_id, "status": "CANCELLED"}

    # =========================
    # КОНСУЛЬТАЦІЇ — ОТРИМАТИ
    # =========================
    async def get_consultation(self, consultation_id: str) -> dict:
        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT c.id_consultation, c.date_time, c.duration_minutes,
                           c.status, r.student_user_id, r.teacher_user_id, r.topic, r.comment
                    FROM consultations c
                    JOIN requests r ON r.id_request = c.id_request
                    WHERE c.id_consultation = %s
                    """,
                    (consultation_id,),
                )
                row = await cur.fetchone()

        if not row:
            raise HTTPException(status_code=404, detail="Консультацію не знайдено.")

        return {
            "consultation_id": str(row[0]),
            "date_time": row[1].isoformat(),
            "duration_minutes": row[2],
            "status": row[3],
            "student_user_id": str(row[4]),
            "teacher_user_id": str(row[5]),
            "topic": row[6],
            "comment": row[7],
        }

    # =========================
    # СТАТУС ЗАЯВКИ
    # =========================
    async def update_request_status(self, request_id: str, status: str, user_id: str) -> dict:
        if status not in ("APPROVED", "REJECTED", "CANCELLED"):
            raise HTTPException(status_code=400, detail="Невірний статус")

        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT teacher_user_id, student_user_id, slot_id FROM requests WHERE id_request=%s",
                    (request_id,),
                )
                row = await cur.fetchone()
                if not row:
                    raise HTTPException(status_code=404, detail="Заявку не знайдено")

                teacher_id, student_id, slot_id = row

                slot_row = None  # ініціалізуємо

                if status in ("APPROVED", "REJECTED") and str(teacher_id) != user_id:
                    raise HTTPException(status_code=403, detail="Тільки викладач може підтвердити або відхилити")

                await cur.execute(
                    "UPDATE requests SET status=%s WHERE id_request=%s",
                    (status, request_id),
                )

                if status == "APPROVED":
                    await cur.execute(
                        "UPDATE slots SET is_available=FALSE WHERE id_slot=%s",
                        (slot_id,),
                    )
                    # Отримуємо деталі слоту і заявки для події
                    await cur.execute(
                        """SELECT s.start_time, s.end_time, s.format, s.location,
                                  r.topic, r.with_group, r.group_name
                           FROM slots s JOIN requests r ON r.slot_id = s.id_slot
                           WHERE r.id_request = %s""",
                        (request_id,),
                    )
                    slot_row = await cur.fetchone()
            await conn.commit()

        # Створюємо подію в event_service після commit
        if status == "APPROVED" and slot_row:
            s_start, s_end, s_format, s_location, topic, with_group, group_name = slot_row

            # Якщо локація не задана і формат online — пробуємо взяти загальне посилання викладача
            resolved_location = s_location
            if not resolved_location and s_format == "online":
                try:
                    async with httpx.AsyncClient(timeout=5) as client:
                        r = await client.get(
                            f"{IDENTITY_SERVICE_URL}/teachers/{teacher_id}/subject-links/resolve",
                            params={"subject": "", "group_name": "", "lesson_type": ""},
                        )
                        if r.status_code == 200:
                            resolved_location = r.json().get("url")
                except Exception:
                    pass

            desc = "[CONSULTATION] " + (topic or "Консультація")
            if with_group and group_name:
                desc += f" з групою {group_name}"
            try:
                async with httpx.AsyncClient(timeout=10) as client:
                    resp = await client.post(f"{EVENT_URL}/events", json={
                        "title":       topic or "Консультація",
                        "description": desc,
                        "event_type":  "PERSONAL",
                        "format":      s_format or "offline",
                        "start_time":  s_start.isoformat(),
                        "end_time":    s_end.isoformat(),
                        "location":    resolved_location,
                        "created_by":  str(teacher_id),
                        "invite": {
                            "user_ids":    [str(student_id)],
                            "groups":      [],
                            "departments": [],
                        },
                    })
                    print(f"[APPROVE] event created: {resp.status_code} {resp.text[:100]}")
            except Exception as e:
                print(f"[APPROVE][ERROR] {e}")
            # Синхронізуємо в Google Calendar
            asyncio.create_task(sync_to_google(str(teacher_id), "consultation", request_id,
                topic or "Консультація", f"[CONSULTATION] {topic or 'Консультація'}", s_start, s_end))
            asyncio.create_task(sync_to_google(str(student_id), "consultation", request_id,
                topic or "Консультація", f"[CONSULTATION] {topic or 'Консультація'}", s_start, s_end))
            # Нотифікація студенту про підтвердження
            await push_notification(
                user_id   = str(student_id),
                type      = "consultation_approved",
                title     = "Консультацію підтверджено!",
                body      = f"Ваш запит підтверджено. {s_start.strftime('%d.%m %H:%M')}",
                link_type = "calendar",
                link_id   = request_id,
            )

            # Сповіщення студенту
            try:
                async with httpx.AsyncClient(timeout=5) as client:
                    await client.post(f"{EVENT_URL}/notifications/create", json={
                        "user_id": str(student_id),
                        "type":    "CONSULTATION_APPROVED",
                        "title":   "Консультацію підтверджено! ✅",
                        "message": f"Тема: {topic or 'Консультація'}",
                        "payload": {"request_id": request_id, "action": "open_calendar"},
                    })
            except Exception as e:
                print(f"[NOTIF] {e}")

        # Нотифікуємо студента про результат
        if status == "APPROVED":
            await self._notify(
                user_id   = str(student_id),
                type_     = "consultation_approved",
                title     = "Консультацію підтверджено",
                body      = f"Викладач підтвердив вашу заявку",
                link_type = "consultation_approved",
                link_id   = request_id,
            )
        elif status == "REJECTED":
            await self._notify(
                user_id   = str(student_id),
                type_     = "consultation_rejected",
                title     = "Консультацію відхилено",
                body      = f"Викладач відхилив вашу заявку",
                link_type = "consultation_request",
                link_id   = request_id,
            )

        return {"status": status, "request_id": request_id}

    # =========================
    # ЗАЯВКИ — СПИСОК ВИКЛАДАЧА
    # =========================
    async def get_teacher_requests(self, teacher_user_id: str) -> list:
        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT r.id_request, r.student_user_id, r.teacher_user_id,
                           r.slot_id, r.topic, r.comment, r.status, r.date_request,
                           r.with_group, r.group_name,
                           s.start_time, s.end_time, s.format, s.location, s.slot_type,
                           r.student_full_name
                    FROM requests r
                    JOIN slots s ON s.id_slot = r.slot_id
                    WHERE r.teacher_user_id = %s
                    ORDER BY r.date_request DESC
                    """,
                    (teacher_user_id,),
                )
                rows = await cur.fetchall()

        # Батч-запит імен студентів до Identity
        # Беремо тільки тих у кого немає student_full_name в заявці
        needs_name = {str(r[1]) for r in rows if not r[15]}
        name_map = {}
        if needs_name:
            try:
                async with httpx.AsyncClient(timeout=5) as client:
                    r = await client.post(
                        f"{IDENTITY_SERVICE_URL}/users/batch-names",
                        json=list(needs_name),
                    )
                    if r.status_code == 200:
                        name_map = r.json()  # {user_id: full_name}
            except Exception as e:
                print(f"[WARN] Не вдалось отримати імена студентів: {e}")

        return [
            {
                "request_id":        str(r[0]),
                "teacher_user_id":   str(r[2]),
                "slot_id":           str(r[3]),
                "topic":             r[4],
                "comment":           r[5],
                "status":            r[6],
                "date_request":      r[7].isoformat(),
                "with_group":        r[8],
                "group_name":        r[9],
                "slot_start":        r[10].isoformat(),
                "slot_end":          r[11].isoformat(),
                "slot_format":       r[12] or "offline",
                "slot_location":     r[13],
                "slot_type":         r[14],
                "student_full_name": r[15] or name_map.get(str(r[1]), "Невідомий студент"),
            }
            for r in rows
        ]

    # =========================
    # ЗАЯВКИ — СПИСОК КОРИСТУВАЧА
    # =========================
    async def get_user_requests(self, user_id: str) -> list:
        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id_request, student_user_id, teacher_user_id,
                           slot_id, topic, comment, status, date_request
                    FROM requests
                    WHERE student_user_id = %s OR teacher_user_id = %s
                    ORDER BY date_request DESC
                    """,
                    (user_id, user_id),
                )
                rows = await cur.fetchall()

        return [
            {
                "request_id": str(r[0]),
                "student_user_id": str(r[1]),
                "teacher_user_id": str(r[2]),
                "slot_id": str(r[3]),
                "topic": r[4],
                "comment": r[5],
                "status": r[6],
                "date_request": r[7].isoformat(),
            }
            for r in rows
        ]


# =========================
# SINGLETON
# =========================
service = ConsultationService(
    identity_url=IDENTITY_SERVICE_URL,
    availability_url=AVAILABILITY_SERVICE_URL,
)


# =========================
# ЕНДПОІНТИ
# =========================
@app.get("/health")
async def health():
    return {"status": "ok"}


# ── Слоти ────────────────────────────────────────────
@app.post("/slots/create")
async def create_slot(data: CreateSlotRequest):
    result = await service.create_slot(data)
    return {"message": "Слот створено.", **result}


@app.delete("/slots/{slot_id}")
async def delete_slot(slot_id: str):
    result = await service.delete_slot(slot_id)
    return {"message": "Слот видалено.", **result}


@app.get("/slots/{slot_id}")
async def get_slot(slot_id: str):
    return await service.get_slot(slot_id)


@app.get("/slots/teacher/{teacher_user_id}")
async def get_teacher_slots(teacher_user_id: str):
    return await service.get_teacher_slots(teacher_user_id)


# ── Заявки ────────────────────────────────────────────
@app.post("/requests/create")
async def create_request(data: CreateRequestRequest):
    result = await service.create_request(data)
    return {"message": "Заявку створено.", **result}


@app.post("/requests/review")
async def review_request(data: ReviewRequestRequest):
    result = await service.review_request(data)
    return {"message": f"Заявку {data.action}.", **result}


@app.post("/requests/cancel")
async def cancel_request(data: CancelRequestRequest):
    result = await service.cancel_request(data)
    return {"message": "Заявку скасовано.", **result}


@app.patch("/requests/{request_id}/status")
async def update_request_status(request_id: str, body: StatusUpdate, user_id: str = None):
    return await service.update_request_status(request_id, body.status, user_id)


@app.get("/requests/teacher/{teacher_user_id}")
async def get_teacher_requests(teacher_user_id: str):
    return await service.get_teacher_requests(teacher_user_id)


@app.get("/requests/user/{user_id}")
async def get_user_requests(user_id: str):
    return await service.get_user_requests(user_id)


# ── Консультації ─────────────────────────────────────
@app.post("/consultations/cancel")
async def cancel_consultation(data: CancelConsultationRequest):
    result = await service.cancel_consultation(data)
    return {"message": "Консультацію скасовано.", **result}


@app.get("/consultations/{consultation_id}")
async def get_consultation(consultation_id: str):
    return await service.get_consultation(consultation_id)


# =========================
# ТОЧКА ВХОДУ
# =========================
@app.get("/requests/student/{student_user_id}")
async def get_student_requests(student_user_id: str):
    async with await service.connect() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """SELECT r.id_request, r.status, r.topic, r.comment, r.date_request,
                          s.start_time, s.end_time, s.format, s.location, r.teacher_user_id
                   FROM requests r JOIN slots s ON s.id_slot = r.slot_id
                   WHERE r.student_user_id = %s ORDER BY r.date_request DESC""",
                (student_user_id,),
            )
            rows = await cur.fetchall()
    teacher_ids = list({str(r[9]) for r in rows})
    name_map = {}
    if teacher_ids:
        try:
            client = _http_client or httpx.AsyncClient(timeout=5)
            res = await client.post(
                f"{IDENTITY_SERVICE_URL}/users/batch-names", json=teacher_ids)
            if res.status_code == 200:
                name_map = res.json()
        except Exception as e:
            print(f"[STUDENT_REQ] batch-names error: {e}")
    return [{"request_id": str(r[0]), "status": r[1], "topic": r[2], "comment": r[3],
             "date_request": r[4].isoformat(), "slot_start": r[5].isoformat(),
             "slot_end": r[6].isoformat(), "slot_format": r[7] or "offline",
             "slot_location": r[8], "teacher_name": name_map.get(str(r[9]), "Викладач")}
            for r in rows]

if __name__ == "__main__":
    uvicorn.run("consultation_service:app", host="0.0.0.0", port=8001, reload=True)