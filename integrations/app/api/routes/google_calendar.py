from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.services.google_calendar import GoogleCalendarService

router = APIRouter()
service = GoogleCalendarService()


class SyncEventRequest(BaseModel):
    user_id:         str
    internal_type:   str
    internal_id:     str
    title:           str
    description:     str = ""
    start:           datetime
    end:             datetime
    attendee_emails: Optional[list[str]] = None


class FreebusyFlagRequest(BaseModel):
    selected: bool


@router.get("/calendars")
async def list_calendars(user_id: str):
    try:
        return await service.sync_user_calendars(user_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.patch("/calendars/{google_calendar_id}/freebusy")
async def update_freebusy_flag(
    google_calendar_id: str,
    body: FreebusyFlagRequest,
    user_id: str,
):
    await service.update_calendar_freebusy_flag(user_id, google_calendar_id, body.selected)
    return {"status": "updated"}


@router.get("/freebusy")
async def get_freebusy(
    user_id:  str,
    time_min: datetime = Query(...),
    time_max: datetime = Query(...),
):
    try:
        slots = await service.get_freebusy(user_id, time_min, time_max)
    except HTTPException:
        raise  # 401 від _refresh_token — пробрасуємо як є
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return {"busy_slots": slots}


@router.post("/sync/event")
async def sync_event(body: SyncEventRequest):
    try:
        google_event_id = await service.sync_event(
            user_id=body.user_id,
            internal_type=body.internal_type,
            internal_id=body.internal_id,
            title=body.title,
            description=body.description,
            start=body.start,
            end=body.end,
            attendee_emails=body.attendee_emails,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return {"status": "synced", "google_event_id": google_event_id}


@router.delete("/sync/{internal_type}/{internal_id}")
async def delete_sync(
    internal_type: str,
    internal_id:   str,
    user_id:       str,
):
    await service.delete_synced_event(user_id, internal_type, internal_id)
    return {"status": "deleted"}


@router.post("/watch")
async def register_watch(
    user_id:            str,
    google_calendar_id: str,
):
    try:
        channel = await service.register_watch(user_id, google_calendar_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    return channel