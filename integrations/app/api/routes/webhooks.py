import logging
from fastapi import APIRouter, Header, Request

from app.db.database import get_connection

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/google-calendar")
async def google_calendar_webhook(
    request: Request,
    x_goog_channel_id:     str = Header(None, alias="X-Goog-Channel-Id"),
    x_goog_resource_state: str = Header(None, alias="X-Goog-Resource-State"),
    x_goog_resource_id:    str = Header(None, alias="X-Goog-Resource-Id"),
):
    """
    Push-нотифікації від Google Calendar.
    resource_state="sync"   — підтвердження підписки
    resource_state="exists" — зміни в календарі
    """
    if x_goog_resource_state == "sync":
        logger.info("Watch channel sync підтверджено: %s", x_goog_channel_id)
        return {"status": "ok"}

    if x_goog_resource_state != "exists":
        return {"status": "ignored"}

    async with await get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT wc.id, ga.user_id, wc.google_calendar_id
                FROM watch_channels wc
                JOIN google_accounts ga ON ga.id = wc.account_id
                WHERE wc.channel_id = %s AND wc.is_active = TRUE
                """,
                (x_goog_channel_id,),
            )
            row = await cur.fetchone()

    if not row:
        logger.warning("Webhook для невідомого channel_id: %s", x_goog_channel_id)
        return {"status": "unknown_channel"}

    _, user_id, google_calendar_id = row

    logger.info(
        "Зміни в Google Calendar user=%s calendar=%s → потрібне оновлення Free/Busy",
        user_id, google_calendar_id,
    )

    # TODO: надіслати запит до Availability сервісу на оновлення зайнятості
    # Коли додамо Celery: refresh_availability.delay(user_id)

    return {"status": "ok"}