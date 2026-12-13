import logging
import os
import re
from contextlib import contextmanager
from hashlib import sha256
from urllib.parse import urlsplit

import httpx
import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg import errors
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field

from . import sso_sessions

router = APIRouter(prefix="/account")
logger = logging.getLogger(__name__)
local_hosts = {"localhost", "127.0.0.1", "::1"}
web_origin = "https://breast-cancer-da2.onrender.com"
token_pattern = r"^[A-Za-z0-9_-]{43}$"


class SignInCode(BaseModel):
    code: str = Field(pattern=token_pattern, repr=False)
    verifier: str = Field(pattern=token_pattern, repr=False)


@contextmanager
def database():
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        raise HTTPException(503, "Backend chưa cấu hình DATABASE_URL.")
    try:
        with psycopg.connect(
            url, connect_timeout=5, prepare_threshold=None, row_factory=dict_row
        ) as connection:
            yield connection
    except (
        psycopg.OperationalError,
        errors.UndefinedTable,
        errors.UndefinedColumn,
        errors.InsufficientPrivilege,
    ) as exc:
        logger.warning("BreastCare database unavailable (%s)", type(exc).__name__)
        raise HTTPException(503, "Cơ sở dữ liệu tạm thời không khả dụng.") from exc


def require_browser_origin(request: Request):
    origin = request.headers.get("origin")
    if origin == web_origin:
        return
    if request.headers.get("sec-fetch-site") in {
        "cross-site",
        "same-site",
    }:
        raise HTTPException(403, "Trang gửi yêu cầu không hợp lệ.")
    if origin:
        scheme = (
            "http"
            if request.url.hostname in local_hosts and request.url.scheme == "http"
            else "https"
        )
        expected = urlsplit(f"{scheme}://{request.url.netloc}")
        actual = urlsplit(origin)
        if actual != expected:
            raise HTTPException(403, "Trang gửi yêu cầu không hợp lệ.")


def require_json(request: Request):
    require_browser_origin(request)
    validate_json(request)


def validate_json(request):
    if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json":
        raise HTTPException(415, "Yêu cầu phải dùng JSON.")


def no_store(response):
    response.headers["Cache-Control"] = "no-store"


def digest(value):
    return sha256(value.encode()).digest()


def is_admin(user):
    if user.get("app_admin") is not None:
        return user["app_admin"] is True
    return user["sub"] == os.environ.get("DA2_ADMIN_USER_ID", "").strip().lower()


def require_admin(user):
    if not is_admin(user):
        raise HTTPException(403, "Tài khoản không có quyền quản trị.")


def session_token(request):
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not re.fullmatch(token_pattern, token):
        raise HTTPException(401, "Vui lòng đăng nhập lại.")
    return digest(token)


def identity(request: Request):
    require_browser_origin(request)
    token_hash = session_token(request)
    with database() as db:
        user = sso_sessions.read_session(db, token_hash)
    if not user:
        raise HTTPException(401, "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.")
    return user


@router.post("/sso/exchange", dependencies=[Depends(require_json)])
def exchange_independent_code(body: SignInCode, request: Request, response: Response):
    if request.headers.get("origin") != web_origin:
        raise HTTPException(403, "Chỉ BreastCare có thể nhận phiên đăng nhập.")
    profile = sso_sessions.exchange_code(body.code, body.verifier)
    with database() as db:
        token = sso_sessions.create_session(db, profile)
    no_store(response)
    return {"session_token": token}


@router.get("/profile")
def profile(response: Response, user=Depends(identity)):
    no_store(response)
    return {**user, "is_admin": is_admin(user)}


@router.post("/logout", status_code=204, dependencies=[Depends(require_browser_origin)])
def logout(request: Request, response: Response):
    token_hash = session_token(request)
    with database() as db:
        sso_sessions.delete_session(db, token_hash)
    no_store(response)


class PasswordUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    current_password: str = Field(min_length=1, max_length=128, repr=False)
    password: str = Field(min_length=8, max_length=128, repr=False)


@router.post("/password", status_code=204, dependencies=[Depends(require_json)])
def update_password(body: PasswordUpdate, response: Response, user=Depends(identity)):
    """Only Identity Center verifies and stores the shared password."""
    secret = os.getenv("DA2_IDENTITY_SECRET", "")
    origin = sso_sessions.authority_url()
    if len(secret) < 32 or not origin.startswith("https://"):
        raise HTTPException(503, "Chưa kết nối được Identity Center.")
    if body.current_password == body.password:
        raise HTTPException(400, "Hãy chọn mật khẩu khác mật khẩu hiện tại.")
    try:
        result = httpx.post(
            origin + "/account/portal/breastcare/password",
            headers={"X-DA2-Client": secret},
            json={"account_id": user["sub"], **body.model_dump()},
            timeout=20,
        )
    except httpx.HTTPError:
        raise HTTPException(503, "Chưa nhận được xác nhận. Nếu cần, hãy đăng nhập lại bằng mật khẩu mới.") from None
    failures = {
        400: "Mật khẩu hiện tại không đúng.",
        403: "Không có quyền đổi mật khẩu qua BreastCare.",
        422: "Thông tin mật khẩu không hợp lệ.",
        429: "Đã thử quá nhiều lần. Vui lòng thử lại sau.",
    }
    if result.status_code in failures:
        raise HTTPException(result.status_code, failures[result.status_code])
    if result.status_code != 204:
        raise HTTPException(503, "Identity Center tạm thời không khả dụng.")
    with database() as db:
        db.execute("DELETE FROM breastcare_private.sso_sessions WHERE account_id = %s", (user["sub"],))
    no_store(response)
