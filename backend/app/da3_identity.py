"""DA3 authorization endpoint for the existing BreastCare identity backend."""

import os
from base64 import urlsafe_b64encode
from secrets import compare_digest, token_urlsafe
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .accounts import (
    PasswordChange, SignInCode, active_portal, count_attempts, database, digest,
    hash_password, no_store, verify_password,
    require_identity_json, require_legacy_account_writes, session_token, token_pattern, validate_json,
)

router = APIRouter(prefix="/account/portal/da3")


class Launch(BaseModel):
    code_challenge: str = Field(pattern=token_pattern)
    decision: Literal["allow", "deny"] | None = None


def configured_secret():
    secret = os.getenv("DA3_IDENTITY_SECRET", "")
    if len(secret) < 32:
        raise HTTPException(503, "DA3 chưa được kết nối với Identity Center.")
    return secret


def require_da3_client(request: Request):
    secret = configured_secret()
    if not compare_digest(request.headers.get("X-DA3-Client", "").encode(), secret.encode()):
        raise HTTPException(403, "Ứng dụng không có quyền truy cập dữ liệu DA3.")
    validate_json(request)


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
                VALUES (%s, 'da3', %s)
                ON CONFLICT (account_id, app) DO UPDATE SET allowed = EXCLUDED.allowed, updated_at = now()
            """, (account, body.decision == "allow"))
        permission = db.execute("""
            SELECT allowed FROM breastcare_private.app_permissions WHERE account_id = %s AND app = 'da3'
        """, (account,)).fetchone()
        no_store(response)
        if not permission or not permission["allowed"]:
            if body.decision == "deny":
                db.execute("""
                    DELETE FROM breastcare_private.da3_handoffs WHERE account_id = %s
                """, (account,))
            return {"allowed": False}
        code = token_urlsafe(32)
        db.execute("DELETE FROM breastcare_private.da3_handoffs WHERE expires_at <= now()")
        db.execute("""
            INSERT INTO breastcare_private.da3_handoffs
                (code_hash, account_id, portal_token_hash, challenge, expires_at)
            VALUES (%s, %s, %s, %s, now() + interval '90 seconds')
        """, (digest(code), account, portal_hash, body.code_challenge))
    return {"allowed": True, "authorization_code": code}


@router.post("/exchange")
def exchange(body: SignInCode, request: Request, response: Response):
    validate_json(request)
    secret = configured_secret()
    if not compare_digest(request.headers.get("X-DA3-Client", "").encode(), secret.encode()):
        raise HTTPException(403, "Ứng dụng không có quyền đổi mã đăng nhập.")
    challenge = urlsafe_b64encode(digest(body.verifier)).rstrip(b"=").decode()
    with database() as db:
        account = db.execute("""
            DELETE FROM breastcare_private.da3_handoffs AS h
            USING breastcare_private.portal_sessions AS p,
                  breastcare_private.accounts AS a, breastcare_private.app_permissions AS permission
            WHERE h.code_hash = %s AND h.challenge = %s AND h.expires_at > clock_timestamp()
              AND p.token_hash = h.portal_token_hash AND p.account_id = h.account_id
              AND p.expires_at > clock_timestamp() AND a.id = h.account_id
              AND permission.account_id = a.id AND permission.app = 'da3' AND permission.allowed
            RETURNING a.id, a.full_name, a.email, EXTRACT(EPOCH FROM p.expires_at)::bigint AS expires_at
        """, (digest(body.code), challenge)).fetchone()
        if not account:
            raise HTTPException(401, "Mã DA3 đã hết hạn hoặc không hợp lệ.")
    no_store(response)
    return {
        "account_id": str(account["id"]), "display_name": account["full_name"] or account["email"],
        "expires_at": account["expires_at"],
    }


class WorkspaceRequest(BaseModel):
    account_id: UUID
    view: Literal["profile", "admin"] = "profile"
    search: str = Field("", max_length=100)
    offset: int = Field(0, ge=0, le=10000)


@router.post("/workspace", dependencies=[Depends(require_da3_client)])
def workspace(body: WorkspaceRequest, response: Response):
    admin_id = (os.getenv("DA3_ADMIN_USER_ID") or os.getenv("DA2_ADMIN_USER_ID", "")).strip().lower()
    is_admin = str(body.account_id) == admin_id
    if body.view == "admin" and not is_admin:
        raise HTTPException(403, "Tài khoản không có quyền quản trị DA3.")
    members = """
        FROM breastcare_private.app_permissions permission
        JOIN public.profiles p ON p.id = permission.account_id
        WHERE permission.app = 'da3' AND permission.allowed
    """
    with database() as db:
        profile = db.execute(
            "SELECT p.id, p.full_name, p.email, p.created_at " + members + " AND p.id = %s",
            (body.account_id,),
        ).fetchone()
        if not profile:
            raise HTTPException(403, "Tài khoản chưa được cấp quyền vào DA3.")
        no_store(response)
        if body.view == "profile":
            return {"profile": profile, "is_admin": is_admin}
        users = db.execute(
            "SELECT p.id::text AS id, p.full_name, p.email, p.created_at, (p.id::text = %s) AS is_admin " + members + """
            AND (%s = '' OR strpos(lower(p.full_name), lower(%s)) > 0
                         OR strpos(lower(p.email), lower(%s)) > 0)
            ORDER BY p.created_at DESC, p.id LIMIT 26 OFFSET %s
            """, (admin_id, body.search, body.search, body.search, body.offset),
        ).fetchall()
        count = db.execute("SELECT count(*) AS total " + members).fetchone()["total"]
        experiments = db.execute("""
            SELECT title, recorded_at, metrics, count(*) OVER () AS total
            FROM public.experiment_history WHERE project_code = 'DA3'
              AND source_id NOT LIKE 'activity/%'
            ORDER BY recorded_at DESC, source_id LIMIT 50
        """).fetchall()
    return {"users": users[:25], "has_more": len(users) > 25, "user_count": count,
            "experiment_count": experiments[0]["total"] if experiments else 0, "experiments": experiments}


DA3_ACTIONS = {
    "select_station": "Chọn trạm quan trắc",
    "history_range": "Đổi khoảng thời gian quan trắc",
    "download_csv": "Yêu cầu tải CSV",
    "replay_play": "Phát hoặc tạm dừng dữ liệu",
    "replay_jump": "Chọn mốc giờ phát lại",
    "evaluate_peaks": "Yêu cầu đánh giá đỉnh PM2.5",
    "model_filter": "Đổi chế độ xem kết quả mô hình",
}


class DA3ActivityEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: UUID
    account_id: UUID
    action: Literal["select_station", "history_range", "download_csv", "replay_play", "replay_jump",
                    "evaluate_peaks", "model_filter"]
    recorded_at: AwareDatetime


class DA3ActivityBatch(BaseModel):
    events: list[DA3ActivityEvent] = Field(min_length=1, max_length=100)


@router.post("/activity", status_code=204, dependencies=[Depends(require_da3_client)])
def store_activity(body: DA3ActivityBatch, response: Response):
    with database() as db:
        with db.cursor() as cursor:
            cursor.executemany("""
                INSERT INTO public.experiment_history
                    (project_code, source_id, profile_id, recorded_at, title, metrics)
                VALUES ('DA3', %s, (SELECT id FROM public.profiles WHERE id = %s), %s, %s,
                        jsonb_build_object('kind', 'activity', 'action', %s::text))
                ON CONFLICT (project_code, source_id) DO NOTHING
            """, [
                ("activity/" + str(event.event_id), event.account_id, event.recorded_at,
                 DA3_ACTIONS[event.action], event.action)
                for event in body.events
            ])
    no_store(response)


class DA3PasswordChange(PasswordChange):
    account_id: UUID


@router.post("/password", status_code=204, dependencies=[Depends(require_da3_client)])
def change_da3_password(body: DA3PasswordChange, response: Response):
    require_legacy_account_writes()
    account_id = str(body.account_id)
    count_attempts(("password_change", account_id, 10))
    with database() as db:
        account = db.execute("""
            SELECT a.password_hash
            FROM breastcare_private.accounts a
            JOIN breastcare_private.app_permissions permission
                ON permission.account_id = a.id AND permission.app = 'da3' AND permission.allowed
            WHERE a.id = %s FOR NO KEY UPDATE OF a
        """, (body.account_id,)).fetchone()
        if not account:
            raise HTTPException(403, "Tài khoản chưa được cấp quyền vào DA3.")
        if not verify_password(account["password_hash"], body.current_password):
            raise HTTPException(400, "Mật khẩu hiện tại không đúng.")
        db.execute("UPDATE breastcare_private.accounts SET password_hash = %s WHERE id = %s",
                   (hash_password(body.password), body.account_id))
        db.execute("DELETE FROM breastcare_private.portal_sessions WHERE account_id = %s", (body.account_id,))
        db.execute("DELETE FROM breastcare_private.sessions WHERE account_id = %s", (body.account_id,))
        db.execute("DELETE FROM breastcare_private.sign_in_codes WHERE account_id = %s", (body.account_id,))
    no_store(response)
