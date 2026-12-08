"""DA1 authorization endpoint for the existing BreastCare identity backend."""

import os
from base64 import urlsafe_b64encode
from secrets import compare_digest, token_urlsafe
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .accounts import (
    SignInCode, active_portal, database, digest, no_store,
    require_identity_json, session_seconds, session_token, token_pattern, validate_json,
)

router = APIRouter(prefix="/account/portal/da1")


class Launch(BaseModel):
    code_challenge: str = Field(pattern=token_pattern)
    decision: Literal["allow", "deny"] | None = None


def configured_secret():
    secret = os.getenv("DA1_IDENTITY_SECRET", "")
    if len(secret) < 32:
        raise HTTPException(503, "DA1 chưa được kết nối với Identity Center.")
    return secret


@router.post("/launch", dependencies=[Depends(require_identity_json)])
def launch(body: Launch, request: Request, response: Response):
    configured_secret()
    with database() as db:
        portal_hash = session_token(request)
        portal = active_portal(db, portal_hash, lock=True)
        account = portal["account_id"]
        if body.decision is not None:
            db.execute("""
                INSERT INTO breastcare_private.app_permissions (account_id, app, allowed)
                VALUES (%s, 'da1', %s)
                ON CONFLICT (account_id, app) DO UPDATE SET allowed = EXCLUDED.allowed, updated_at = now()
            """, (account, body.decision == "allow"))
        permission = db.execute("""
            SELECT allowed FROM breastcare_private.app_permissions WHERE account_id = %s AND app = 'da1'
        """, (account,)).fetchone()
        no_store(response)
        if not permission or not permission["allowed"]:
            if body.decision == "deny":
                db.execute("""
                    DELETE FROM breastcare_private.da1_handoffs WHERE account_id = %s
                """, (account,))
            return {"allowed": False}
        code = token_urlsafe(32)
        db.execute("DELETE FROM breastcare_private.da1_handoffs WHERE expires_at <= now()")
        db.execute("""
            INSERT INTO breastcare_private.da1_handoffs
                (code_hash, account_id, portal_token_hash, challenge, expires_at)
            VALUES (%s, %s, %s, %s, now() + interval '90 seconds')
        """, (digest(code), account, portal_hash, body.code_challenge))
    return {"allowed": True, "authorization_code": code}


@router.post("/exchange")
def exchange(body: SignInCode, request: Request, response: Response):
    validate_json(request)
    secret = configured_secret()
    if not compare_digest(request.headers.get("X-DA1-Client", "").encode(), secret.encode()):
        raise HTTPException(403, "Ứng dụng không có quyền đổi mã đăng nhập.")
    challenge = urlsafe_b64encode(digest(body.verifier)).rstrip(b"=").decode()
    with database() as db:
        account = db.execute("""
            DELETE FROM breastcare_private.da1_handoffs AS h
            USING breastcare_private.portal_sessions AS p,
                  breastcare_private.accounts AS a, breastcare_private.app_permissions AS permission
            WHERE h.code_hash = %s AND h.challenge = %s AND h.expires_at > clock_timestamp()
              AND p.token_hash = h.portal_token_hash AND p.account_id = h.account_id
              AND p.expires_at > clock_timestamp() AND a.id = h.account_id
              AND permission.account_id = a.id AND permission.app = 'da1' AND permission.allowed
            RETURNING a.id, a.full_name, EXTRACT(EPOCH FROM p.expires_at)::bigint AS expires_at,
                floor(EXTRACT(EPOCH FROM p.expires_at) * 1000)::bigint - %s AS authenticated_at_ms
        """, (digest(body.code), challenge, session_seconds * 1000)).fetchone()
        if not account:
            raise HTTPException(401, "Mã DA1 đã hết hạn hoặc không hợp lệ.")
    no_store(response)
    return {
        "account_id": str(account["id"]), "display_name": account["full_name"] or "Người dùng Iris",
        "expires_at": account["expires_at"],
        "authenticated_at_ms": account["authenticated_at_ms"],
    }
