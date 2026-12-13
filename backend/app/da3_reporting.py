"""Receive optional DA3 activity reports for the BreastCare admin view."""

import os
from secrets import compare_digest
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .accounts import database, no_store, validate_json

router = APIRouter(prefix="/account/portal/da3")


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
