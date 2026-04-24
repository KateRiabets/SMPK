from datetime import datetime, timedelta, timezone

import httpx
import json
from app.core.config import settings
from app.db.database import get_connection

KPI_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept":     "application/json",
    "Origin":     "https://schedule.kpi.ua",
    "Referer":    "https://schedule.kpi.ua/",
}


class KpiScheduleService:
    def __init__(self):
        self._base      = settings.KPI_API_BASE
        self._cache_ttl = timedelta(hours=settings.KPI_SCHEDULE_CACHE_TTL_HOURS)

    async def get_all_groups(self) -> list[dict]:
        return await self._get_json(f"{self._base}/group/all")

    async def get_all_teachers(self) -> list[dict]:
        return await self._get_json(f"{self._base}/schedule/lecturer/list")

    async def search_groups(self, query: str) -> list[dict]:
        all_groups = await self.get_all_groups()
        q = query.lower()
        return [g for g in all_groups if q in g.get("name", "").lower()]

    async def get_group_schedule(self, group_id: str, week_start: datetime) -> dict:
        cached = await self._get_cache("group", group_id, week_start)
        if cached:
            return cached
        data = await self._get_json(f"{self._base}/schedule/lessons?groupId={group_id}")
        await self._save_cache("group", group_id, week_start, data)
        return data

    async def get_teacher_schedule(self, teacher_id: str, week_start: datetime) -> dict:
        cached = await self._get_cache("teacher", teacher_id, week_start)
        if cached:
            return cached
        data = await self._get_json(f"{self._base}/schedule/lecturer?lecturerId={teacher_id}")
        await self._save_cache("teacher", teacher_id, week_start, data)
        return data

    def extract_busy_slots(self, schedule_data: dict, week_start: datetime) -> list[dict]:
        # Маппінг часу початку → час закінчення
        PAIR_END_TIMES = {
            "08:30": "10:05",
            "10:25": "12:00",
            "12:20": "13:55",
            "14:15": "15:50",
            "16:10": "17:45",
            "18:05": "19:40",
        }

        busy: list[dict] = []
        week_number = (week_start.isocalendar()[1] % 2) or 2
        key    = f"scheduleFirst{'Week' if week_number == 1 else 'Second'}Week"
        weekly = schedule_data.get(key) or schedule_data.get("scheduleFirstWeek") or []

        for day_index, day_schedule in enumerate(weekly):
            if day_index >= 6:
                break
            day_date = week_start + timedelta(days=day_index)
            pairs    = day_schedule.get("pairs", []) if isinstance(day_schedule, dict) else []

            for pair in pairs:
                # Беремо час з поля "time" замість "number"
                time_str = pair.get("time", "")
                if not time_str:
                    continue

                # Беремо тільки HH:MM
                start_hhmm = time_str[:5]

                if start_hhmm not in PAIR_END_TIMES:
                    continue

                end_hhmm = PAIR_END_TIMES[start_hhmm]

                busy.append({
                    "start":   datetime.strptime(f"{day_date.date()} {start_hhmm}", "%Y-%m-%d %H:%M"),
                    "end":     datetime.strptime(f"{day_date.date()} {end_hhmm}",   "%Y-%m-%d %H:%M"),
                    "summary": pair.get("name", "Пара"),
                })

        return busy

    async def _get_json(self, url: str) -> dict:
        async with httpx.AsyncClient(follow_redirects=True) as client:
                resp = await client.get(url, headers=KPI_HEADERS, timeout=10)
                resp.raise_for_status()
                return resp.json()

    async def _get_cache(self, resource_type: str, resource_id: str, week_start: datetime):
        threshold = datetime.now(tz=timezone.utc) - self._cache_ttl

        async with await get_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT data FROM kpi_schedule_cache
                    WHERE resource_type = %s
                      AND resource_id = %s
                      AND week_start = %s
                      AND fetched_at >= %s
                    """,
                    (resource_type, resource_id, week_start, threshold),
                )
                row = await cur.fetchone()

        return row[0] if row else None

    async def _save_cache(self, resource_type: str, resource_id: str, week_start: datetime, data) -> None:
        async with await get_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id FROM kpi_schedule_cache
                    WHERE resource_type = %s AND resource_id = %s AND week_start = %s
                    """,
                    (resource_type, resource_id, week_start),
                )
                existing = await cur.fetchone()

                if existing:
                    await cur.execute(
                        """
                        UPDATE kpi_schedule_cache
                        SET data = %s, fetched_at = now()
                        WHERE id = %s
                        """,
                        (json.dumps(data), existing[0]),  # ← json.dumps()
                    )
                else:
                    import uuid
                    await cur.execute(
                        """
                        INSERT INTO kpi_schedule_cache (
                            id, resource_type, resource_id, week_start, data
                        )
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        (str(uuid.uuid4()), resource_type, resource_id, week_start, json.dumps(data)),  # ← json.dumps()
                    )
            await conn.commit()