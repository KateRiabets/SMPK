import uuid
from datetime import datetime, timedelta, timezone

import httpx
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from app.core.config import settings
from app.db.database import get_connection
from urllib.parse import urlencode
GOOGLE_TOKEN_URL    = "https://oauth2.googleapis.com/token"
GOOGLE_AUTH_URL     = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v1/userinfo"


class GoogleOAuthService:

    def get_authorization_url(self, state: str) -> str:
        scope = " ".join(settings.GOOGLE_SCOPES)
        params = {
            "client_id":     settings.GOOGLE_CLIENT_ID,
            "redirect_uri":  settings.GOOGLE_REDIRECT_URI,
            "response_type": "code",
            "scope":         scope,
            "access_type":   "offline",
            "prompt":        "consent",
            "state":         state,
        }
        return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"

    async def exchange_code(self, code: str) -> dict:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "code":          code,
                    "client_id":     settings.GOOGLE_CLIENT_ID,
                    "client_secret": settings.GOOGLE_CLIENT_SECRET,
                    "redirect_uri":  settings.GOOGLE_REDIRECT_URI,
                    "grant_type":    "authorization_code",
                },
            )
            response.raise_for_status()
            return response.json()

    async def get_google_email(self, access_token: str) -> str:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                GOOGLE_USERINFO_URL,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            resp.raise_for_status()
            return resp.json()["email"]

    async def save_account(self, user_id: str, token_data: dict) -> dict:
        access_token  = token_data["access_token"]
        refresh_token = token_data.get("refresh_token")
        expires_in    = token_data.get("expires_in", 3600)
        token_expiry  = datetime.now(tz=timezone.utc) + timedelta(seconds=expires_in)
        google_email  = await self.get_google_email(access_token)

        async with await get_connection() as conn:
            async with conn.cursor() as cur:

                await cur.execute(
                    "SELECT id FROM google_accounts WHERE user_id = %s",
                    (user_id,),
                )
                existing = await cur.fetchone()

                if existing:
                    await cur.execute(
                        """
                        UPDATE google_accounts
                        SET access_token = %s,
                            token_expiry = %s,
                            google_email = %s
                            %s
                        WHERE user_id = %s
                        """,
                        (
                            access_token,
                            token_expiry,
                            google_email,
                            ", refresh_token = %s" if refresh_token else "",
                            user_id,
                        ),
                    ) if not refresh_token else await cur.execute(
                        """
                        UPDATE google_accounts
                        SET access_token  = %s,
                            token_expiry  = %s,
                            google_email  = %s,
                            refresh_token = %s
                        WHERE user_id = %s
                        """,
                        (access_token, token_expiry, google_email, refresh_token, user_id),
                    )
                else:
                    if not refresh_token:
                        raise ValueError("refresh_token відсутній при першому підключенні")

                    account_id = str(uuid.uuid4())
                    await cur.execute(
                        """
                        INSERT INTO google_accounts (
                            id, user_id, google_email,
                            access_token, refresh_token, token_expiry
                        )
                        VALUES (%s, %s, %s, %s, %s, %s)
                        """,
                        (account_id, user_id, google_email,
                         access_token, refresh_token, token_expiry),
                    )

            await conn.commit()

        return await self.get_valid_account(user_id)

    async def get_valid_account(self, user_id: str) -> dict:
        async with await get_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id, google_email, access_token, refresh_token,
                           token_expiry, app_calendar_id
                    FROM google_accounts
                    WHERE user_id = %s
                    """,
                    (user_id,),
                )
                row = await cur.fetchone()

        if not row:
            raise ValueError(f"Google акаунт для user_id={user_id} не підключено")

        account = {
            "id":              row[0],
            "google_email":    row[1],
            "access_token":    row[2],
            "refresh_token":   row[3],
            "token_expiry":    row[4],
            "app_calendar_id": row[5],
        }

        now = datetime.now(tz=timezone.utc)
        if now >= account["token_expiry"] - timedelta(minutes=5):
            account = await self._refresh_token(account)

        return account

    async def _refresh_token(self, account: dict) -> dict:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "client_id":     settings.GOOGLE_CLIENT_ID,
                    "client_secret": settings.GOOGLE_CLIENT_SECRET,
                    "refresh_token": account["refresh_token"],
                    "grant_type":    "refresh_token",
                },
            )
            response.raise_for_status()
            data = response.json()

        new_access_token = data["access_token"]
        new_expiry = datetime.now(tz=timezone.utc) + timedelta(
            seconds=data.get("expires_in", 3600)
        )

        async with await get_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    UPDATE google_accounts
                    SET access_token = %s, token_expiry = %s
                    WHERE id = %s
                    """,
                    (new_access_token, new_expiry, account["id"]),
                )
            await conn.commit()

        account["access_token"] = new_access_token
        account["token_expiry"] = new_expiry
        return account

    def build_credentials(self, account: dict) -> Credentials:
        return Credentials(
            token=account["access_token"],
            refresh_token=account["refresh_token"],
            token_uri=GOOGLE_TOKEN_URL,
            client_id=settings.GOOGLE_CLIENT_ID,
            client_secret=settings.GOOGLE_CLIENT_SECRET,
            scopes=settings.GOOGLE_SCOPES,
        )

    def build_calendar_service(self, account: dict):
        creds = self.build_credentials(account)
        return build("calendar", "v3", credentials=creds)

    async def disconnect(self, user_id: str) -> None:
        async with await get_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT refresh_token FROM google_accounts WHERE user_id = %s",
                    (user_id,),
                )
                row = await cur.fetchone()

                if not row:
                    return

                async with httpx.AsyncClient() as client:
                    await client.post(
                        "https://oauth2.googleapis.com/revoke",
                        params={"token": row[0]},
                    )

                await cur.execute(
                    "DELETE FROM google_accounts WHERE user_id = %s",
                    (user_id,),
                )
            await conn.commit()