"""Receive experiment summaries from the DA1 backend."""

import os
from datetime import datetime
from secrets import compare_digest
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import AwareDatetime, BaseModel, Field, FiniteFloat, ValidationError
from starlette.concurrency import run_in_threadpool

from .accounts import database, validate_json

router = APIRouter(prefix="/account/portal/da1/experiments")

MAX_SNAPSHOT_BYTES = 8 * 1024 * 1024


class IrisExperiment(BaseModel):
    source_id: str = Field(min_length=1, max_length=160)
    profile_id: UUID | None
    recorded_at: AwareDatetime
    kernel: str = Field(min_length=1, max_length=80)
    accuracy: FiniteFloat | None
    precision: FiniteFloat | None
    recall: FiniteFloat | None
    f1_score: FiniteFloat | None
    support_vector_count: int | None


class IrisSnapshot(BaseModel):
    captured_at: AwareDatetime
    experiments: list[IrisExperiment] = Field(max_length=25000)


@router.put("/snapshot", status_code=204, response_class=Response)
async def receive_snapshot(request: Request):
    secret = os.getenv("DA1_IDENTITY_SECRET", "")
    if len(secret) < 32 or not compare_digest(
        request.headers.get("X-DA1-Client", "").encode(), secret.encode()
    ):
        raise HTTPException(403, "Ứng dụng không có quyền đồng bộ lịch sử DA1.")
    validate_json(request)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_SNAPSHOT_BYTES:
            raise HTTPException(413, "Dữ liệu lịch sử DA1 vượt giới hạn.")
        body.extend(chunk)
    try:
        snapshot = IrisSnapshot.model_validate_json(body)
    except ValidationError:
        raise HTTPException(422, "Dữ liệu lịch sử DA1 không hợp lệ.") from None
    if len({row.source_id for row in snapshot.experiments}) != len(snapshot.experiments):
        raise HTTPException(422, "Dữ liệu lịch sử DA1 chứa mã bị trùng.")
    await run_in_threadpool(apply_snapshot, snapshot.captured_at, snapshot.model_dump_json())
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


def apply_snapshot(captured_at: datetime, payload: str):
    with database() as db:
        # Serializes snapshots and prevents a delayed request from overwriting a newer one.
        state = db.execute("""
            INSERT INTO breastcare_private.experiment_sync_state (project_code, captured_at)
            VALUES ('DA1', %s)
            ON CONFLICT (project_code) DO UPDATE SET captured_at = EXCLUDED.captured_at
            WHERE experiment_sync_state.captured_at < EXCLUDED.captured_at
            RETURNING project_code
        """, (captured_at,)).fetchone()
        if not state:
            return
        db.execute("""
            WITH snapshot AS (
                SELECT * FROM jsonb_to_recordset(%s::jsonb -> 'experiments') AS e(
                    source_id text, profile_id uuid, recorded_at timestamptz, kernel text,
                    accuracy numeric, precision numeric, recall numeric, f1_score numeric,
                    support_vector_count integer)
            ), upserted AS (
                INSERT INTO public.experiment_history
                    (project_code, source_id, profile_id, recorded_at, title, metrics)
                SELECT 'DA1', e.source_id, p.id, e.recorded_at, 'Iris-SVM · ' || e.kernel,
                       jsonb_strip_nulls(jsonb_build_object('kernel', e.kernel,
                           'accuracy', e.accuracy, 'precision', e.precision, 'recall', e.recall,
                           'f1_score', e.f1_score, 'support_vector_count', e.support_vector_count))
                FROM snapshot e LEFT JOIN public.profiles p ON p.id = e.profile_id
                ON CONFLICT (project_code, source_id) DO UPDATE
                    SET profile_id = EXCLUDED.profile_id, recorded_at = EXCLUDED.recorded_at,
                        title = EXCLUDED.title, metrics = EXCLUDED.metrics
                    WHERE (experiment_history.profile_id, experiment_history.recorded_at,
                           experiment_history.title, experiment_history.metrics) IS DISTINCT FROM
                          (EXCLUDED.profile_id, EXCLUDED.recorded_at, EXCLUDED.title, EXCLUDED.metrics)
            )
            DELETE FROM public.experiment_history h
            WHERE h.project_code = 'DA1'
              AND NOT EXISTS (SELECT FROM snapshot e WHERE e.source_id = h.source_id)
        """, (payload,))
