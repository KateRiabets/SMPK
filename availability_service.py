import uuid
import httpx
import psycopg
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from datetime import datetime, timedelta, timezone
from typing import Optional
from dotenv import load_dotenv
import os
import uvicorn
import asyncio
from contextlib import asynccontextmanager
from fastapi.middleware.cors import CORSMiddleware
load_dotenv()

PG_HOST = os.getenv("PG_HOST")
PG_PORT = int(os.getenv("PG_PORT"))
PG_USER = os.getenv("PG_USER")
PG_PASSWORD = os.getenv("PG_PASSWORD")
TARGET_DB = os.getenv("AVAILABILITY_DB")

RESERVATION_TTL_MINUTES = 10
INTEGRATION_URL  = os.getenv("INTEGRATION_SERVICE_URL",  "http://localhost:8004")
EVENT_URL        = os.getenv("EVENT_SERVICE_URL",        "http://localhost:8005")
CONSULTATION_URL = os.getenv("CONSULTATION_SERVICE_URL", "http://localhost:8001")
IDENTITY_URL     = os.getenv("IDENTITY_SERVICE_URL",     "http://localhost:8000")

import time as _time
_http_client: "httpx.AsyncClient" = None
_schedule_cache: dict = {}
_SCHEDULE_TTL = 30 * 60

def _sched_get(key):
    e = _schedule_cache.get(key)
    if not e or _time.time() - e["ts"] > _SCHEDULE_TTL: return None
    return e["data"]

def _sched_set(key, data):
    _schedule_cache[key] = {"data": data, "ts": _time.time()}


# =========================
# СХЕМИ
# =========================
class CheckRequest(BaseModel):
    resource_type: str
    resource_id: str
    start_time: datetime
    end_time: datetime


class ReserveRequest(BaseModel):
    request_id: str
    resource_type: str
    resource_id: str
    start_time: datetime
    end_time: datetime
    purpose: str


class ConfirmRequest(BaseModel):
    request_id: str
    source: str
    source_ref: str
    external_ref: str = None


class ReleaseRequest(BaseModel):
    source: str
    source_ref: str


class RecommendRequest(BaseModel):
    date:             str
    duration:         int = 60
    organizer_id:     Optional[str] = None
    organizer_kpi_id: Optional[str] = None
    invitee_ids:      list[str] = []
    invitee_kpi_ids:  list[str] = []
    groups:           list[str] = []


# =========================
# APP
# =========================
@asynccontextmanager
async def _lifespan(app):
    global _http_client
    _http_client = httpx.AsyncClient(timeout=10.0,
        limits=httpx.Limits(max_keepalive_connections=10, max_connections=30))
    yield
    await _http_client.aclose()

app = FastAPI(title="Availability Service", lifespan=_lifespan)


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# =========================
# СЕРВІС
# =========================
class AvailabilityService:
    def __init__(self):
        self.conninfo = (
            f"host={PG_HOST} port={PG_PORT} "
            f"user={PG_USER} password={PG_PASSWORD} "
            f"dbname={TARGET_DB}"
        )

    async def connect(self):
        return await psycopg.AsyncConnection.connect(
            self.conninfo,
            autocommit=False,
        )

    def validate_resource_type(self, resource_type: str):
        if resource_type not in ("teacher", "student", "group"):
            raise HTTPException(
                status_code=400,
                detail="resource_type має бути teacher, student або group.",
            )

    def validate_time_range(self, start_time: datetime, end_time: datetime):
        if end_time <= start_time:
            raise HTTPException(
                status_code=400,
                detail="Час закінчення має бути пізніше часу початку.",
            )

    # =========================
    # ПЕРЕВІРКА ЗАЙНЯТОСТІ
    # =========================
    async def check(self, data: CheckRequest) -> dict:
        self.validate_resource_type(data.resource_type)
        self.validate_time_range(data.start_time, data.end_time)

        time_range = f"[{data.start_time.isoformat()},{data.end_time.isoformat()})"

        async with await self.connect() as conn:
            async with conn.cursor() as cur:

                await cur.execute(
                    """
                    SELECT id FROM busy_slots
                    WHERE resource_type = %s
                      AND resource_id = %s
                      AND status = 'active'
                      AND time_range && %s::tstzrange
                    LIMIT 1
                    """,
                    (data.resource_type, data.resource_id, time_range),
                )
                busy = await cur.fetchone()

                if busy:
                    return {"available": False, "reason": "busy_slot"}

                await cur.execute(
                    """
                    SELECT id FROM reservations
                    WHERE resource_type = %s
                      AND resource_id = %s
                      AND expires_at > now()
                      AND time_range && %s::tstzrange
                    LIMIT 1
                    """,
                    (data.resource_type, data.resource_id, time_range),
                )
                reserved = await cur.fetchone()

                if reserved:
                    return {"available": False, "reason": "reserved"}

        return {"available": True}

    # =========================
    # РЕЗЕРВУВАННЯ (тимчасове)
    # =========================
    async def reserve(self, data: ReserveRequest) -> dict:
        self.validate_resource_type(data.resource_type)
        self.validate_time_range(data.start_time, data.end_time)

        check_result = await self.check(CheckRequest(
            resource_type=data.resource_type,
            resource_id=data.resource_id,
            start_time=data.start_time,
            end_time=data.end_time,
        ))

        if not check_result["available"]:
            raise HTTPException(
                status_code=409,
                detail=f"Ресурс зайнятий: {check_result['reason']}.",
            )

        time_range = f"[{data.start_time.isoformat()},{data.end_time.isoformat()})"
        expires_at = datetime.now(tz=timezone.utc) + timedelta(minutes=RESERVATION_TTL_MINUTES)

        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO reservations (
                        id,
                        request_id,
                        resource_type,
                        resource_id,
                        time_range,
                        purpose,
                        expires_at
                    )
                    VALUES (%s, %s, %s, %s, %s::tstzrange, %s, %s)
                    """,
                    (
                        str(uuid.uuid4()),
                        data.request_id,
                        data.resource_type,
                        data.resource_id,
                        time_range,
                        data.purpose,
                        expires_at,
                    ),
                )
            await conn.commit()

        return {
            "reservation_id": data.request_id,
            "expires_at": expires_at.isoformat(),
        }

    # =========================
    # ПІДТВЕРДЖЕННЯ → busy_slot
    # =========================
    async def confirm(self, data: ConfirmRequest) -> dict:
        async with await self.connect() as conn:
            async with conn.cursor() as cur:

                await cur.execute(
                    """
                    SELECT id, resource_type, resource_id, time_range, expires_at
                    FROM reservations
                    WHERE request_id = %s
                    """,
                    (data.request_id,),
                )
                reservation = await cur.fetchone()

                if reservation is None:
                    raise HTTPException(
                        status_code=404,
                        detail="Резервацію не знайдено.",
                    )

                res_id, resource_type, resource_id, time_range, expires_at = reservation

                now = datetime.now(tz=timezone.utc)
                if now > expires_at:
                    raise HTTPException(
                        status_code=409,
                        detail="Резервація прострочена.",
                    )

                busy_slot_id = str(uuid.uuid4())
                await cur.execute(
                    """
                    INSERT INTO busy_slots (
                        id,
                        resource_type,
                        resource_id,
                        time_range,
                        source,
                        source_ref,
                        external_ref,
                        status
                    )
                    VALUES (%s, %s, %s, %s, %s, %s::uuid, %s, %s)
                    """,
                    (
                        busy_slot_id,
                        resource_type,
                        resource_id,
                        time_range,
                        data.source,
                        data.source_ref,
                        data.external_ref,
                        "active",
                    ),
                )

                await cur.execute(
                    "DELETE FROM reservations WHERE id = %s",
                    (res_id,),
                )

            await conn.commit()

        return {"busy_slot_id": busy_slot_id, "status": "confirmed"}

    # =========================
    # ЗВІЛЬНЕННЯ ЗАЙНЯТОСТІ
    # =========================
    async def release(self, data: ReleaseRequest) -> dict:
        async with await self.connect() as conn:
            async with conn.cursor() as cur:

                await cur.execute(
                    """
                    UPDATE busy_slots
                    SET status = 'inactive'
                    WHERE source = %s
                      AND source_ref = %s::uuid
                      AND status = 'active'
                    """,
                    (data.source, data.source_ref),
                )
                busy_updated = cur.rowcount

                await cur.execute(
                    """
                    DELETE FROM reservations
                    WHERE request_id = %s
                    """,
                    (data.source_ref,),
                )
                reservation_deleted = cur.rowcount

            await conn.commit()

        if busy_updated == 0 and reservation_deleted == 0:
            raise HTTPException(
                status_code=404,
                detail="Нічого не знайдено для звільнення.",
            )

        return {
            "released": True,
            "source": data.source,
            "source_ref": data.source_ref,
        }


    # =========================
    # РЕКОМЕНДАЦІЯ ЧАСУ
    # =========================
    async def recommend_time(self, data: RecommendRequest) -> dict:
        import datetime as dt

        date_obj  = dt.date.fromisoformat(data.date)
        day_start = dt.datetime.combine(date_obj, dt.time(8, 0))
        day_end   = dt.datetime.combine(date_obj, dt.time(20, 0))
        step      = dt.timedelta(minutes=30)
        duration  = dt.timedelta(minutes=data.duration)
        weekday_uk = ["Пн","Вт","Ср","Чт","Пт","Сб","Нд"][date_obj.weekday()]

        def overlaps(s1, e1, s2, e2):
            return s1 < e2 and e1 > s2

        def parse_kpi_schedule(sched, target_weekday, target_date):
            pairs = []
            seen  = set()
            date_str = target_date.isoformat()
            for week_key in ("scheduleFirstWeek", "scheduleSecondWeek"):
                for day in sched.get(week_key, []):
                    if day.get("day") != target_weekday:
                        continue
                    for pair in day.get("pairs", []):
                        t = (pair.get("time") or "")
                        if not t:
                            continue
                        dates = pair.get("dates") or []
                        if dates and date_str not in dates:
                            continue
                        parts = t.replace(":", " ").split()
                        if len(parts) < 2:
                            continue
                        h, m = int(parts[0]), int(parts[1])
                        key = (h, m, pair.get("name", ""))
                        if key in seen:
                            continue
                        seen.add(key)
                        ps = dt.datetime.combine(target_date, dt.time(h, m))
                        pe = ps + dt.timedelta(minutes=95)
                        pairs.append((ps, pe, pair.get("name", "Пара")))
            return pairs

        async def get_kpi_schedule(kpi_id):
            key = f"t_{kpi_id}_{day_start.date()}"
            hit = _sched_get(key)
            if hit is not None: return hit
            try:
                r = await _http_client.get(
                    f"{INTEGRATION_URL}/api/v1/kpi/schedule/teacher/{kpi_id}",
                    params={"week_start": day_start.isoformat()},
                )
                if r.status_code == 200:
                    _sched_set(key, r.json()); return r.json()
            except Exception as e:
                print(f"[AVAIL] kpi_schedule error: {e}")
            return {}

        # Зайнятість організатора
        organizer_busy = []
        if data.organizer_kpi_id:
            sched = await get_kpi_schedule(data.organizer_kpi_id)
            organizer_busy = [(ps, pe) for ps, pe, _ in parse_kpi_schedule(sched, weekday_uk, date_obj)]

        # Існуючі події організатора
        if data.organizer_id:
            try:
                r = await _http_client.get(f"{EVENT_URL}/events", params={
                    "user_id":   data.organizer_id,
                    "date_from": day_start.isoformat(),
                    "date_to":   day_end.isoformat(),
                })
                if r.status_code == 200:
                    for ev in r.json():
                        if ev.get("start_time") and ev.get("end_time"):
                            organizer_busy.append((
                                dt.datetime.fromisoformat(ev["start_time"][:19]),
                                dt.datetime.fromisoformat(ev["end_time"][:19]),
                            ))
            except Exception:
                pass

        # Зайнятість запрошених — паралельно
        async def get_invitee_busy(uid):
            try:
                r = await _http_client.get(f"{EVENT_URL}/events", params={
                    "user_id": uid, "date_from": day_start.isoformat(), "date_to": day_end.isoformat(),
                })
                if r.status_code == 200:
                    return uid, [(dt.datetime.fromisoformat(ev["start_time"][:19]),
                                  dt.datetime.fromisoformat(ev["end_time"][:19]))
                                 for ev in r.json() if ev.get("start_time") and ev.get("end_time")]
            except Exception:
                pass
            return uid, []

        busy_by_invitee = {}
        if data.invitee_ids:
            results = await asyncio.gather(*[get_invitee_busy(uid) for uid in data.invitee_ids])
            busy_by_invitee = dict(results)

        # Пари КПІ запрошених викладачів
        for kpi_id in data.invitee_kpi_ids:
            sched = await get_kpi_schedule(kpi_id)
            pairs = parse_kpi_schedule(sched, weekday_uk, date_obj)
            key   = f"kpi_{kpi_id}"
            busy_by_invitee[key] = [(ps, pe) for ps, pe, _ in pairs]

        # Пари груп
        group_busy = {}
        # Кеш списку груп КПІ
        _kpi_groups_key = f"kpi_groups_{day_start.date()}"
        all_groups = _sched_get(_kpi_groups_key)
        if all_groups is None:
            try:
                gr = await _http_client.get(f"{INTEGRATION_URL}/api/v1/kpi/groups")
                all_groups = gr.json() if gr.status_code == 200 else []
                if isinstance(all_groups, dict): all_groups = all_groups.get("data", [])
                _sched_set(_kpi_groups_key, all_groups)
            except Exception:
                all_groups = []

        for group_name in data.groups:
            try:
                group = next((g for g in all_groups
                              if (g.get("name") or "").lower() == group_name.lower()), None)
                if group:
                    grp_key = f"g_{group['id']}_{day_start.date()}"
                    sched = _sched_get(grp_key)
                    if sched is None:
                        sr = await _http_client.get(
                            f"{INTEGRATION_URL}/api/v1/kpi/schedule/group/{group['id']}",
                            params={"week_start": day_start.isoformat()},
                        )
                        sched = sr.json() if sr.status_code == 200 else {}
                        if sched: _sched_set(grp_key, sched)
                    group_busy[group_name] = parse_kpi_schedule(sched, weekday_uk, date_obj)
                else:
                        group_busy[group_name] = []
            except Exception:
                group_busy[group_name] = []

        # Генеруємо слоти
        # Розмір кожної запрошеної групи (паралельно)
        async def get_group_size(gname):
            try:
                r = await _http_client.get(f"{IDENTITY_URL}/users/by-group-or-dept", params={"groups": gname})
                return gname, len(r.json()) if r.status_code == 200 else 0
            except Exception:
                return gname, 0

        # Розмір кожної запрошеної групи (паралельно)
        async def _get_group_size(gname):
            try:
                r = await _http_client.get(
                    f"{IDENTITY_URL}/users/by-group-or-dept", params={"groups": gname})
                return gname, len(r.json()) if r.status_code == 200 else 0
            except Exception:
                return gname, 0

        if data.groups:
            gs = await asyncio.gather(*[_get_group_size(g) for g in data.groups])
            group_sizes = dict(gs)
        else:
            group_sizes = {}
        total_group_students = sum(group_sizes.values())

        slots = []
        cur = day_start
        while cur + duration <= day_end:
            slot_end = cur + duration

            # Організатор зайнятий — пропускаємо
            if any(overlaps(cur, slot_end, bs, be) for bs, be in organizer_busy):
                cur += step
                continue

            conflicts_users = sum(
                1 for busy in busy_by_invitee.values()
                if any(overlaps(cur, slot_end, bs, be) for bs, be in busy)
            )
            conflicts_groups = {}
            for gname, pairs in group_busy.items():
                for ps, pe, subject in pairs:
                    if overlaps(cur, slot_end, ps, pe):
                        conflicts_groups.setdefault(gname, []).append(subject)

            total_people = len(data.invitee_ids) + len(data.invitee_kpi_ids)
            busy_grp = sum(group_sizes.get(g, 0) for g in conflicts_groups)
            free_grp = total_group_students - busy_grp
            total_all = total_people + total_group_students
            slots.append({
                "start":           cur.strftime("%H:%M"),
                "end":             slot_end.strftime("%H:%M"),
                "free_count":      max(0, (total_people - conflicts_users) + free_grp),
                "total_invitees":  total_all,
                "conflicts_users": conflicts_users + busy_grp,
                "group_conflicts": conflicts_groups,
            })
            cur += step

        slots.sort(key=lambda s: (s["conflicts_users"], len(s["group_conflicts"])))
        return {
            "date":      data.date,
            "duration":  data.duration,
            "top_slots": slots[:5],
            "all_slots": slots,
        }

# =========================
# SINGLETON
# =========================
service = AvailabilityService()


# =========================
# ЕНДПОІНТИ
# =========================
@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/check")
async def check(data: CheckRequest):
    result = await service.check(data)
    return result


@app.post("/reserve")
async def reserve(data: ReserveRequest):
    result = await service.reserve(data)
    return {"message": "Резервацію створено.", **result}


@app.post("/confirm")
async def confirm(data: ConfirmRequest):
    result = await service.confirm(data)
    return {"message": "Резервацію підтверджено.", **result}


@app.post("/release")
async def release(data: ReleaseRequest):
    result = await service.release(data)
    return {"message": "Зайнятість звільнено.", **result}



@app.post("/recommend")
async def recommend_time(data: RecommendRequest):
    return await service.recommend_time(data)


# =========================
# ТОЧКА ВХОДУ
# =========================
if __name__ == "__main__":
    uvicorn.run("availability_service:app", host="0.0.0.0", port=8002, reload=True)