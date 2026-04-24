import uuid
import asyncio
import httpx
import psycopg
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel
from datetime import datetime
from dotenv import load_dotenv
from typing import Optional
import os
import uvicorn
from fastapi.middleware.cors import CORSMiddleware
load_dotenv()

NOTIFICATION_URL = os.getenv("NOTIFICATION_SERVICE_URL", "http://localhost:8006")

async def push_notification(user_id: str, type: str, title: str, body: str,
                             link_type: str = None, link_id: str = None):
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            await client.post(f"{NOTIFICATION_URL}/notifications", json={
                "user_id": user_id, "type": type, "title": title,
                "body": body, "link_type": link_type, "link_id": link_id,
            })
    except Exception as e:
        print(f"[NOTIF] {e}")

async def sync_to_google(user_id: str, internal_type: str, internal_id: str,
                          title: str, description: str, start, end,
                          attendee_emails: list = None):
    """Синхронізує подію в Google Calendar якщо підключено."""
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            r = await client.post(
                f"{INTEGRATION_URL}/api/v1/google/calendar/sync/event",
                json={
                    "user_id":         user_id,
                    "internal_type":   internal_type,
                    "internal_id":     internal_id,
                    "title":           title,
                    "description":     description or "",
                    "start":           start.isoformat() if hasattr(start, "isoformat") else str(start),
                    "end":             end.isoformat()   if hasattr(end,   "isoformat") else str(end),
                    "attendee_emails": attendee_emails or [],
                }
            )
            if r.status_code == 200:
                print(f"[GOOGLE] synced {internal_type} {internal_id} for {user_id}")
            else:
                print(f"[GOOGLE] sync failed {r.status_code}: {r.text[:100]}")
    except Exception as e:
        print(f"[GOOGLE] sync error: {e}")

PG_HOST     = os.getenv("PG_HOST")
PG_PORT     = int(os.getenv("PG_PORT"))
PG_USER     = os.getenv("PG_USER")
PG_PASSWORD = os.getenv("PG_PASSWORD")
TARGET_DB   = os.getenv("EVENTS_DB", "events_db")
IDENTITY_URL      = os.getenv("IDENTITY_SERVICE_URL",      "http://localhost:8000")
INTEGRATION_URL   = os.getenv("INTEGRATION_SERVICE_URL",  "http://localhost:8004")
AVAILABILITY_URL  = os.getenv("AVAILABILITY_SERVICE_URL",  "http://localhost:8002")


# =========================
# СХЕМИ
# =========================
class InviteTarget(BaseModel):
    user_ids:    list[str] = []   # конкретні user_id
    groups:      list[str] = []   # назви груп
    departments: list[str] = []   # назви кафедр

class CreateEventRequest(BaseModel):
    title:       str
    description: Optional[str] = None
    event_type:  str
    start_time:  datetime
    end_time:    Optional[datetime] = None
    format:      str = "offline"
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
    status:  str  # ACCEPTED | DECLINED

VALID_TYPES = {"MEETING","EXAM","ANNOUNCEMENT","PERSONAL","GUEST_LECTURE","MASTERCLASS","SEMINAR"}


# =========================
# APP
# =========================
app = FastAPI(title="Event Service")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"],
    allow_methods=["*"], allow_headers=["*"],
)


# =========================
# СЕРВІС
# =========================
class EventService:
    def __init__(self):
        self.conninfo = (
            f"host={PG_HOST} port={PG_PORT} "
            f"user={PG_USER} password={PG_PASSWORD} "
            f"dbname={TARGET_DB}"
        )

    async def connect(self):
        return await psycopg.AsyncConnection.connect(self.conninfo, autocommit=False)

    # =========================
    # IDENTITY — отримати юзерів по групі/кафедрі
    # =========================
    async def resolve_invitees(self, invite: InviteTarget, created_by: str) -> set[str]:
        user_ids = set(invite.user_ids)

        # Якщо є групи або кафедри — треба розгорнути їх в user_id
        if invite.groups or invite.departments:
            try:
                async with httpx.AsyncClient(timeout=15) as client:
                    # Використовуємо публічний ендпоінт /users/by-group
                    # замість адмінського /admin/users
                    r = await client.get(
                        f"{IDENTITY_URL}/users/by-group-or-dept",
                        params={
                            "groups":      ",".join(invite.groups or []),
                            "departments": ",".join(invite.departments or []),
                        },
                    )
                    if r.status_code == 200:
                        for u in r.json():
                            user_ids.add(u["user_id"])
            except Exception:
                pass

        # Прибираємо автора — він вже ACCEPTED
        user_ids.discard(created_by)
        return user_ids

    # =========================
    # СТВОРИТИ ПОДІЮ + ЗАПРОШЕННЯ
    # =========================
    async def create_event(self, data: CreateEventRequest) -> dict:
        if data.event_type not in VALID_TYPES:
            raise HTTPException(status_code=400, detail=f"Невірний тип події. Доступні: {VALID_TYPES}")

        event_id = str(uuid.uuid4())
        invitees = await self.resolve_invitees(data.invite, data.created_by)
        # Автор теж бачить свою подію як ACCEPTED
        invitees.discard(data.created_by)

        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO events (id, title, description, event_type,
                        start_time, end_time, format, location, created_by)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    """,
                    (event_id, data.title, data.description, data.event_type,
                     data.start_time, data.end_time, data.format, data.location, data.created_by),
                )
                # Запрошення для автора — одразу ACCEPTED
                await cur.execute(
                    "INSERT INTO event_invitations (id, event_id, user_id, status) VALUES (%s,%s,%s,%s)",
                    (str(uuid.uuid4()), event_id, data.created_by, "ACCEPTED"),
                )
                # Запрошення для інших — PENDING
                for uid in invitees:
                    await cur.execute(
                        "INSERT INTO event_invitations (id, event_id, user_id, status) VALUES (%s,%s,%s,%s)",
                        (str(uuid.uuid4()), event_id, uid, "PENDING"),
                    )
            await conn.commit()

        # Нотифікації запрошеним — не надсилаємо для консультацій
        # (consultation_service надсилає свою нотифікацію)
        is_consultation = (data.description or "").startswith("[CONSULTATION]")
        if not is_consultation:
            start_str = data.start_time.strftime("%d.%m %H:%M") if hasattr(data.start_time, "strftime") else str(data.start_time)[:10]
            for uid in invitees:
                asyncio.create_task(push_notification(
                    user_id   = uid,
                    type      = "event_invite",
                    title     = f"Запрошення: {data.title}",
                    body      = f"{data.event_type} • {start_str}",
                    link_type = "events",
                    link_id   = event_id,
                ))
        # Синхронізуємо для автора події
        asyncio.create_task(sync_to_google(
            user_id       = data.created_by,
            internal_type = "event",
            internal_id   = event_id,
            title         = data.title,
            description   = data.description or "",
            start         = data.start_time,
            end           = data.end_time or data.start_time,
        ))
        return {"event_id": event_id, "invited_count": len(invitees), "message": "Подію створено."}

    # =========================
    # ПОДІЇ ДЛЯ ЮЗЕРА (свої + запрошення)
    # =========================
    async def get_events_for_user(self, user_id: str, date_from=None, date_to=None) -> list:
        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT e.id, e.title, e.description, e.event_type,
                           e.start_time, e.end_time, e.format, e.location,
                           e.created_by, e.created_at,
                           i.status
                    FROM events e
                    JOIN event_invitations i ON i.event_id = e.id
                    WHERE i.user_id = %s
                      AND i.status != 'DECLINED'
                      AND (%s IS NULL OR e.start_time >= %s)
                      AND (%s IS NULL OR e.start_time <= %s)
                    ORDER BY e.start_time
                    """,
                    (user_id, date_from, date_from, date_to, date_to),
                )
                rows = await cur.fetchall()
        return [
            {
                "event_id":    str(r[0]),
                "title":       r[1],
                "description": r[2],
                "event_type":  r[3],
                "start_time":  r[4].isoformat(),
                "end_time":    r[5].isoformat() if r[5] else None,
                "format":      r[6],
                "location":    r[7],
                "created_by":  str(r[8]),
                "created_at":  r[9].isoformat() if hasattr(r[9], "isoformat") else str(r[9]),
                "rsvp_status": r[10],  # PENDING | ACCEPTED | DECLINED
            }
            for r in rows
        ]

    # =========================
    # PENDING запрошення юзера (для нотіфікацій)
    # =========================
    async def get_pending_invitations(self, user_id: str) -> list:
        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT e.id, e.title, e.event_type, e.start_time, e.location,
                           i.id as inv_id
                    FROM events e
                    JOIN event_invitations i ON i.event_id = e.id
                    WHERE i.user_id = %s AND i.status = 'PENDING'
                    ORDER BY e.start_time
                    """,
                    (user_id,),
                )
                rows = await cur.fetchall()
        return [
            {
                "event_id":      str(r[0]),
                "title":         r[1],
                "event_type":    r[2],
                "start_time":    r[3].isoformat(),
                "location":      r[4],
                "invitation_id": str(r[5]),
            }
            for r in rows
        ]

    # =========================
    # МОЇ ПОДІЇ (як організатор)
    # =========================
    async def get_my_events(self, user_id: str) -> list:
        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT e.id, e.title, e.description, e.event_type,
                           e.start_time, e.end_time, e.format, e.location,
                           e.created_by, e.created_at,
                           COUNT(i.id) FILTER (WHERE i.user_id != e.created_by) AS total_invited,
                           COUNT(i.id) FILTER (WHERE i.status = 'ACCEPTED' AND i.user_id != e.created_by) AS accepted,
                           COUNT(i.id) FILTER (WHERE i.status = 'PENDING') AS pending,
                           COUNT(i.id) FILTER (WHERE i.status = 'DECLINED') AS declined
                    FROM events e
                    LEFT JOIN event_invitations i ON i.event_id = e.id
                    WHERE e.created_by = %s
                    GROUP BY e.id
                    ORDER BY e.start_time DESC
                    """,
                    (user_id,),
                )
                rows = await cur.fetchall()
        return [
            {
                "event_id":    str(r[0]),
                "title":       r[1],
                "description": r[2],
                "event_type":  r[3],
                "start_time":  r[4].isoformat(),
                "end_time":    r[5].isoformat() if r[5] else None,
                "format":      r[6],
                "location":    r[7],
                "created_by":  str(r[8]),
                "created_at":  r[9].isoformat() if hasattr(r[9], "isoformat") else str(r[9]),
                "rsvp_status": "ACCEPTED",
                "stats": {
                    "total_invited": int(r[10] or 0),
                    "accepted":      int(r[11] or 0),
                    "pending":       int(r[12] or 0),
                    "declined":      int(r[13] or 0),
                },
            }
            for r in rows
        ]

    # =========================
    # RSVP — підтвердити/відхилити участь
    # =========================
    async def rsvp(self, event_id: str, data: RsvpRequest) -> dict:
        if data.status not in ("ACCEPTED", "DECLINED"):
            raise HTTPException(status_code=400, detail="status має бути ACCEPTED або DECLINED")

        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                # Отримуємо дані події для Google sync
                await cur.execute(
                    "SELECT title, description, start_time, end_time FROM events WHERE id = %s",
                    (event_id,),
                )
                ev = await cur.fetchone()

                await cur.execute(
                    """
                    UPDATE event_invitations
                    SET status = %s
                    WHERE event_id = %s AND user_id = %s
                    """,
                    (data.status, event_id, data.user_id),
                )
                if cur.rowcount == 0:
                    raise HTTPException(status_code=404, detail="Запрошення не знайдено.")
            await conn.commit()

        # Синхронізуємо в Google Calendar якщо підтвердив
        if data.status == "ACCEPTED" and ev:
            asyncio.create_task(sync_to_google(
                user_id       = data.user_id,
                internal_type = "event",
                internal_id   = event_id,
                title         = ev[0],
                description   = ev[1] or "",
                start         = ev[2],
                end           = ev[3] or ev[2],
            ))
        return {"event_id": event_id, "status": data.status}

    # =========================
    # СПИСОК УЧАСНИКІВ ПОДІЇ
    # =========================
    async def get_participants(self, event_id: str) -> list:
        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT user_id, status, created_at
                    FROM event_invitations
                    WHERE event_id = %s
                    ORDER BY status, created_at
                    """,
                    (event_id,),
                )
                rows = await cur.fetchall()
        return [
            {"user_id": str(r[0]), "status": r[1], "updated_at": r[2].isoformat() if r[2] else None}
            for r in rows
        ]

    # =========================
    # ОНОВИТИ ПОДІЮ
    # =========================
    async def update_event(self, event_id: str, user_id: str, data: UpdateEventRequest) -> dict:
        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute("SELECT created_by FROM events WHERE id = %s", (event_id,))
                row = await cur.fetchone()
                if not row:
                    raise HTTPException(status_code=404, detail="Подію не знайдено.")
                if str(row[0]) != user_id:
                    raise HTTPException(status_code=403, detail="Тільки автор може редагувати подію.")

                fields = {k: v for k, v in data.model_dump().items() if v is not None}
                if fields:
                    set_clause = ", ".join(f"{k} = %s" for k in fields)
                    await cur.execute(
                        f"UPDATE events SET {set_clause} WHERE id = %s",
                        (*fields.values(), event_id),
                    )
            await conn.commit()
        return {"status": "updated", "event_id": event_id}

    # =========================
    # ВИДАЛИТИ ПОДІЮ
    # =========================
    async def delete_event(self, event_id: str, user_id: str) -> dict:
        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute("SELECT created_by FROM events WHERE id = %s", (event_id,))
                row = await cur.fetchone()
                if not row:
                    raise HTTPException(status_code=404, detail="Подію не знайдено.")
                if str(row[0]) != user_id:
                    raise HTTPException(status_code=403, detail="Тільки автор може видалити подію.")
                await cur.execute("DELETE FROM events WHERE id = %s", (event_id,))
            await conn.commit()
        return {"status": "deleted", "event_id": event_id}


# =========================
# SINGLETON
# =========================
service = EventService()


# =========================
# ЕНДПОІНТИ
# =========================
@app.get("/health")
async def health():
    return {"status": "ok"}


# ── ПОДІЇ ────────────────────────────────────────────────────────────────────

@app.post("/events")
async def create_event(data: CreateEventRequest):
    result = await service.create_event(data)
    return {"message": "Подію створено.", **result}

@app.get("/events")
async def get_events(
    user_id:   str = Query(...),
    date_from: Optional[datetime] = Query(None),
    date_to:   Optional[datetime] = Query(None),
):
    return await service.get_events_for_user(user_id, date_from, date_to)

@app.patch("/events/{event_id}")
async def update_event(event_id: str, user_id: str = Query(...), data: UpdateEventRequest = None):
    return await service.update_event(event_id, user_id, data)

@app.delete("/events/{event_id}")
async def delete_event(event_id: str, user_id: str = Query(...)):
    return await service.delete_event(event_id, user_id)


# ── Мої події ────────────────────────────────────────────────────────────────

@app.get("/events/my")
async def get_my_events(user_id: str = Query(...)):
    return await service.get_my_events(user_id)

# ── RSVP ─────────────────────────────────────────────────────────────────────

@app.post("/events/{event_id}/rsvp")
async def rsvp(event_id: str, data: RsvpRequest):
    return await service.rsvp(event_id, data)

@app.get("/events/{event_id}/participants")
async def get_participants(event_id: str):
    return await service.get_participants(event_id)


# ── ЗАПРОШЕННЯ ────────────────────────────────────────────────────────────────

@app.get("/invitations/pending")
async def get_pending(user_id: str = Query(...)):
    return await service.get_pending_invitations(user_id)


# =========================
# ТОЧКА ВХОДУ
# =========================
if __name__ == "__main__":
    uvicorn.run("event_service:app", host="0.0.0.0", port=8005, reload=True)
