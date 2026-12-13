"""BreastCare sessions for accounts authenticated by a separate Identity Center."""

import os
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError


SCHEMA = """
CREATE TABLE IF NOT EXISTS breastcare_private.sso_members (
    id uuid PRIMARY KEY,
    email text NOT NULL,
    full_name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS breastcare_private.sso_sessions (
    token_hash bytea PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES breastcare_private.sso_members(id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS breastcare_sso_sessions_expiry
    ON breastcare_private.sso_sessions (expires_at);
"""


def authority_url():
    return os.getenv("BREASTCARE_SSO_URL", "https://thanhthao-identity-sso.onrender.com").rstrip("/")


def prepare_schema(db):
    if db.execute("SELECT EXISTS(SELECT FROM information_schema.columns WHERE table_schema='breastcare_private' AND table_name='sso_members' AND column_name='site_owner') AND to_regclass('breastcare_private.sso_sessions') IS NOT NULL AS ready").fetchone()["ready"]:
        return
    db.execute("SELECT pg_advisory_xact_lock(592140513)")
    db.execute(SCHEMA)
    db.execute("ALTER TABLE breastcare_private.sso_members ADD COLUMN IF NOT EXISTS app_admin boolean, ADD COLUMN IF NOT EXISTS site_owner boolean DEFAULT false")


class IdentityProfile(BaseModel):
    account_id: UUID
    email: str = Field(min_length=3, max_length=254)
    display_name: str = Field(min_length=1, max_length=160)
    app_admin: bool | None = None
    site_owner: bool = False
    expires_at: int = Field(gt=0, lt=4_102_444_800)


def exchange_code(code, verifier):
    secret = os.getenv("DA2_IDENTITY_SECRET", "")
    if len(secret) < 32 or not authority_url().startswith("https://"):
        raise HTTPException(503, "BreastCare chưa được kết nối với Identity Center.")
    try:
        response = httpx.post(
            authority_url() + "/account/portal/breastcare/exchange",
            json={"code": code, "verifier": verifier},
            headers={"X-DA2-Client": secret},
            timeout=15,
        )
        if response.status_code in {400, 401, 403, 422}:
            raise HTTPException(401, "Mã đăng nhập đã hết hạn hoặc không hợp lệ.")
        response.raise_for_status()
        return IdentityProfile.model_validate(response.json())
    except (httpx.HTTPError, ValidationError, ValueError):
        raise HTTPException(503, "Identity Center tạm thời không khả dụng.") from None


def create_session(db, profile):
    prepare_schema(db)
    now = datetime.now(UTC)
    expires = min(datetime.fromtimestamp(profile.expires_at, UTC), now + timedelta(hours=8))
    if expires <= now:
        raise HTTPException(401, "Phiên Identity Center đã hết hạn.")
    db.execute(
        """
        INSERT INTO breastcare_private.sso_members (id, email, full_name, app_admin, site_owner) VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (id) DO UPDATE SET email = excluded.email, full_name = excluded.full_name, app_admin=excluded.app_admin, site_owner=excluded.site_owner
        """,
        (profile.account_id, profile.email, profile.display_name, profile.app_admin, profile.site_owner),
    )
    db.execute("DELETE FROM breastcare_private.sso_sessions WHERE expires_at <= now()")
    token = token_urlsafe(32)
    db.execute(
        "INSERT INTO breastcare_private.sso_sessions (token_hash, account_id, expires_at) VALUES (%s, %s, %s)",
        (sha256(token.encode()).digest(), profile.account_id, expires),
    )
    return token


def read_session(db, token_hash):
    prepare_schema(db)
    return db.execute(
        """
        SELECT u.id::text AS sub, u.email, u.full_name, u.app_admin, u.site_owner
        FROM breastcare_private.sso_sessions s JOIN breastcare_private.sso_members u ON s.account_id = u.id
        WHERE s.token_hash = %s AND s.expires_at > clock_timestamp()
        """,
        (token_hash,),
    ).fetchone()


def delete_session(db, token_hash):
    prepare_schema(db)
    db.execute("DELETE FROM breastcare_private.sso_sessions WHERE token_hash = %s", (token_hash,))
