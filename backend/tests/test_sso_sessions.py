import os
import secrets
import time
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app import sso_sessions
from app.accounts import digest, web_origin
from app.main import app


def test_new_sso_issues_a_local_breastcare_session(monkeypatch):
    test_database = os.getenv("BREASTCARE_SSO_TEST_DATABASE_URL")
    if not test_database:
        pytest.skip("Use an isolated temporary PostgreSQL database.")
    monkeypatch.setenv("DATABASE_URL", test_database)
    monkeypatch.setenv("BREASTCARE_SSO_URL", "https://sso.example.test")
    secret = secrets.token_urlsafe(32)
    monkeypatch.setenv("DA2_IDENTITY_SECRET", secret)
    account_id = uuid4()
    code = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(32)
    with psycopg.connect(test_database) as db:
        db.execute("CREATE SCHEMA breastcare_private")

    def authority(url, headers, json, timeout):
        assert url == "https://sso.example.test/account/portal/breastcare/exchange"
        assert headers == {"X-DA2-Client": secret}
        assert json == {"code": code, "verifier": verifier}
        return httpx.Response(
            200, request=httpx.Request("POST", url),
            json={
                "account_id": str(account_id), "email": "member@example.test",
                "display_name": "Thành viên thử", "expires_at": int(time.time()) + 3600,
            },
        )

    with TestClient(app) as browser:
        monkeypatch.setattr(sso_sessions.httpx, "post", authority)
        login = browser.post("/account/sso/exchange", json={"code": code, "verifier": verifier}, headers={"Origin": web_origin})
        assert login.status_code == 200
        token = login.json()["session_token"]
        with psycopg.connect(test_database, row_factory=dict_row) as db:
            person = sso_sessions.read_session(db, digest(token))
            assert person["sub"] == str(account_id)

        def unavailable(*args, **kwargs):
            raise httpx.ConnectError("simulated SSO outage")

        monkeypatch.setattr(sso_sessions.httpx, "post", unavailable)
        assert browser.get("/account/profile", headers={"Origin": web_origin, "Authorization": f"Bearer {token}"}).status_code == 200
        assert browser.post("/account/sso/exchange", json={"code": code, "verifier": verifier}, headers={"Origin": web_origin}).status_code == 503

        headers = {"Origin": web_origin, "Authorization": f"Bearer {token}"}
        body = {"current_password": "fixture-old", "password": "fixture-new"}
        endpoint = "/account/password"
        assert browser.post(endpoint, headers=headers, json=body).status_code == 503
        assert browser.post(endpoint, headers=headers, json={**body, "account_id": str(uuid4())}).status_code == 422
        assert browser.post(endpoint, headers={**headers, "Origin": "https://other.test"}, json=body).status_code == 403

        def change(url, headers, json, timeout):
            assert url == "https://sso.example.test/account/portal/breastcare/password"
            assert headers == {"X-DA2-Client": secret}
            assert json == {"account_id": str(account_id), **body}
            return httpx.Response(204)

        monkeypatch.setattr(sso_sessions.httpx, "post", change)
        assert browser.post(endpoint, headers=headers, json=body).status_code == 204
        assert browser.get("/account/profile", headers=headers).status_code == 401
