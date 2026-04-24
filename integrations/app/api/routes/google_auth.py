import secrets
from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse

from app.db.database import get_connection
from app.services.google_oauth import GoogleOAuthService
from app.services.google_calendar import GoogleCalendarService

router = APIRouter()

# Тимчасове сховище state (у продакшені замінити на Redis)
_oauth_states: dict[str, str] = {}

_oauth = GoogleOAuthService()
_calendar = GoogleCalendarService()


@router.get("/connect")
async def connect_google(user_id: str):
    state = secrets.token_urlsafe(16)
    _oauth_states[state] = user_id
    url = _oauth.get_authorization_url(state=state)
    return {"auth_url": url}


@router.get("/callback")
async def google_callback(code: str, state: str):
    user_id = _oauth_states.pop(state, None)
    if user_id is None:
        raise HTTPException(
            status_code=400,
            detail="Невалідний або застарілий state.",
        )

    try:
        token_data = await _oauth.exchange_code(code)
        account    = await _oauth.save_account(user_id, token_data)
    except Exception as e:
        raise HTTPException(
            status_code=400,
            detail=f"Помилка авторизації: {e}",
        )

    # Синхронізуємо список календарів
    try:
        await _calendar.sync_user_calendars(user_id)
    except Exception:
        pass

    # Редіректимо назад на фронт
    return RedirectResponse(url="http://localhost:3000")


@router.delete("/disconnect")
async def disconnect_google(user_id: str):
    try:
        await _oauth.disconnect(user_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "disconnected"}


@router.get("/status")
async def connection_status(user_id: str):
    async with await get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT google_email, app_calendar_id
                FROM google_accounts
                WHERE user_id = %s
                """,
                (user_id,),
            )
            row = await cur.fetchone()

    if not row:
        return {"connected": False}

    return {
        "connected":        True,
        "google_email":     row[0],
        "has_app_calendar": bool(row[1]),
    }