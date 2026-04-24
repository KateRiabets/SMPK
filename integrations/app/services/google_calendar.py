import uuid
from datetime import datetime, timezone
from typing import Optional

from googleapiclient.discovery import build

from app.core.config import settings
from app.db.database import get_connection
from app.services.google_oauth import GoogleOAuthService


class GoogleCalendarService:
    def __init__(self):
        self._oauth = GoogleOAuthService()

    async def _get_service(self, user_id: str):
        account = await self._oauth.get_valid_account(user_id)
        service = self._oauth.build_calendar_service(account)
        return service, account

    # ------------------------------------------------------------------
    # Список календарів
    # ------------------------------------------------------------------
    async def sync_user_calendars(self, user_id: str) -> list[dict]:
        service, account = await self._get_service(user_id)
        result = service.calendarList().list().execute()
        items  = result.get("items", [])

        async with await get_connection() as conn:
            async with conn.cursor() as cur:
                for item in items:
                    gcal_id = item["id"]
                    await cur.execute(
                        "SELECT id FROM calendars WHERE account_id = %s AND google_calendar_id = %s",
                        (account["id"], gcal_id),
                    )
                    existing = await cur.fetchone()

                    if existing:
                        await cur.execute(
                            "UPDATE calendars SET summary = %s WHERE id = %s",
                            (item.get("summary"), existing[0]),
                        )
                    else:
                        await cur.execute(
                            """
                            INSERT INTO calendars (
                                id, account_id, google_calendar_id,
                                summary, is_primary, selected_for_freebusy
                            )
                            VALUES (%s, %s, %s, %s, %s, %s)
                            """,
                            (
                                str(uuid.uuid4()),
                                account["id"],
                                gcal_id,
                                item.get("summary"),
                                item.get("primary", False),
                                item.get("primary", False),
                            ),
                        )

                await cur.execute(
                    "SELECT * FROM calendars WHERE account_id = %s",
                    (account["id"],),
                )
                rows = await cur.fetchall()
            await conn.commit()

        return rows

    async def update_calendar_freebusy_flag(self, user_id: str, google_calendar_id: str, selected: bool) -> None:
        account = await self._oauth.get_valid_account(user_id)

        async with await get_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    UPDATE calendars SET selected_for_freebusy = %s
                    WHERE account_id = %s AND google_calendar_id = %s
                    """,
                    (selected, account["id"], google_calendar_id),
                )
            await conn.commit()

    # ------------------------------------------------------------------
    # Free/Busy
    # ------------------------------------------------------------------
    async def get_freebusy(self, user_id: str, time_min: datetime, time_max: datetime) -> list[dict]:
        service, account = await self._get_service(user_id)

        async with await get_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT google_calendar_id FROM calendars
                    WHERE account_id = %s AND selected_for_freebusy = TRUE
                    """,
                    (account["id"],),
                )
                calendars = await cur.fetchall()

        if not calendars:
            return []

        body = {
            "timeMin": time_min.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "timeMax": time_max.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "items":   [{"id": c[0]} for c in calendars],
        }

        result = service.freebusy().query(body=body).execute()

        busy: list[dict] = []
        for cal_data in result.get("calendars", {}).values():
            for slot in cal_data.get("busy", []):
                busy.append({"start": slot["start"], "end": slot["end"]})

        return self._merge_busy_slots(busy)

    def _merge_busy_slots(self, slots: list[dict]) -> list[dict]:
        if not slots:
            return []
        sorted_slots = sorted(slots, key=lambda x: x["start"])
        merged = [sorted_slots[0]]
        for slot in sorted_slots[1:]:
            if slot["start"] <= merged[-1]["end"]:
                merged[-1]["end"] = max(merged[-1]["end"], slot["end"])
            else:
                merged.append(slot)
        return merged

    # ------------------------------------------------------------------
    # App calendar
    # ------------------------------------------------------------------
    async def ensure_app_calendar(self, user_id: str) -> str:
        service, account = await self._get_service(user_id)

        if account["app_calendar_id"]:
            return account["app_calendar_id"]

        created = service.calendars().insert(body={
            "summary":     "Events KPI Dept",
            "description": "Кафедральні події та консультації",
            "timeZone":    "Europe/Kyiv",
        }).execute()

        async with await get_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "UPDATE google_accounts SET app_calendar_id = %s WHERE id = %s",
                    (created["id"], account["id"]),
                )
            await conn.commit()

        return created["id"]

    # ------------------------------------------------------------------
    # Синхронізація події
    # ------------------------------------------------------------------
    async def sync_event(
        self,
        user_id: str,
        internal_type: str,
        internal_id: str,
        title: str,
        description: str,
        start: datetime,
        end: datetime,
        attendee_emails: Optional[list[str]] = None,
    ) -> str:
        service, _ = await self._get_service(user_id)
        cal_id = await self.ensure_app_calendar(user_id)

        event_body = {
            "summary":     title,
            "description": description,
            "start": {"dateTime": start.isoformat(), "timeZone": "Europe/Kyiv"},
            "end":   {"dateTime": end.isoformat(),   "timeZone": "Europe/Kyiv"},
        }
        if attendee_emails:
            event_body["attendees"] = [{"email": e} for e in attendee_emails]

        async with await get_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id, google_calendar_id, external_id
                    FROM external_event_links
                    WHERE user_id = %s AND internal_type = %s AND internal_id = %s
                    """,
                    (user_id, internal_type, internal_id),
                )
                link = await cur.fetchone()

                if link:
                    updated = service.events().update(
                        calendarId=link[1],
                        eventId=link[2],
                        body=event_body,
                    ).execute()

                    await cur.execute(
                        "UPDATE external_event_links SET updated_at = now() WHERE id = %s",
                        (link[0],),
                    )
                    await conn.commit()
                    return updated["id"]
                else:
                    created = service.events().insert(
                        calendarId=cal_id, body=event_body
                    ).execute()

                    await cur.execute(
                        """
                        INSERT INTO external_event_links (
                            id, user_id, internal_type, internal_id,
                            google_calendar_id, external_id, external_url
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            str(uuid.uuid4()),
                            user_id,
                            internal_type,
                            internal_id,
                            cal_id,
                            created["id"],
                            created.get("htmlLink"),
                        ),
                    )
                    await conn.commit()
                    return created["id"]

    async def delete_synced_event(self, user_id: str, internal_type: str, internal_id: str) -> None:
        service, _ = await self._get_service(user_id)

        async with await get_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id, google_calendar_id, external_id
                    FROM external_event_links
                    WHERE user_id = %s AND internal_type = %s AND internal_id = %s
                    """,
                    (user_id, internal_type, internal_id),
                )
                link = await cur.fetchone()

                if not link:
                    return

                try:
                    service.events().delete(
                        calendarId=link[1], eventId=link[2]
                    ).execute()
                except Exception:
                    pass

                await cur.execute(
                    "DELETE FROM external_event_links WHERE id = %s",
                    (link[0],),
                )
            await conn.commit()

    # ------------------------------------------------------------------
    # Push-підписки
    # ------------------------------------------------------------------
    async def register_watch(self, user_id: str, google_calendar_id: str) -> dict:
        service, account = await self._get_service(user_id)
        channel_id  = str(uuid.uuid4())
        webhook_url = f"{settings.SERVICE_PUBLIC_URL}/api/v1/webhooks/google-calendar"

        result = service.events().watch(
            calendarId=google_calendar_id,
            body={"id": channel_id, "type": "web_hook", "address": webhook_url},
        ).execute()

        expiration_ms = int(result.get("expiration", 0))
        from datetime import timezone
        expiration_dt = datetime.fromtimestamp(expiration_ms / 1000, tz=timezone.utc)

        async with await get_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    UPDATE watch_channels SET is_active = FALSE
                    WHERE account_id = %s AND google_calendar_id = %s AND is_active = TRUE
                    """,
                    (account["id"], google_calendar_id),
                )

                watch_id = str(uuid.uuid4())
                await cur.execute(
                    """
                    INSERT INTO watch_channels (
                        id, account_id, google_calendar_id,
                        channel_id, resource_id, expiration
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        watch_id,
                        account["id"],
                        google_calendar_id,
                        channel_id,
                        result.get("resourceId"),
                        expiration_dt,
                    ),
                )
            await conn.commit()

        return {"channel_id": channel_id, "expiration": expiration_dt.isoformat()}