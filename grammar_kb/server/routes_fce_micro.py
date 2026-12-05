"""FCE 听力微精听路由（学生排课门控 + 音频流 + 交卷拆坑 + 复听打卡 + 教师管理 CRUD）。"""
from __future__ import annotations

from typing import Optional

import fastapi  # noqa: F401
from fastapi import HTTPException
from fastapi.responses import FileResponse

from .http import _ok, _request_user, _require_teacher


def register_fce_micro_listen(app, ctx):
    ml = ctx.fce_micro_listen

    @app.get("/fce-micro-listen/clips")
    def ml_list(request: "fastapi.Request", user: Optional[str] = None):
        role = request.state.role
        u = user if (role == "teacher" and user) else request.state.user
        return _ok(ml.list_clips(u, role=role))

    @app.get("/fce-micro-listen/clips/{clip_id}")
    def ml_get(clip_id: str, request: "fastapi.Request", user: Optional[str] = None):
        role = request.state.role
        u = user if (role == "teacher" and user) else request.state.user
        try:
            clip = ml.get_clip(u, clip_id, role=role)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        if not clip:
            raise HTTPException(status_code=404, detail="片段不存在")
        return _ok(clip)

    @app.get("/fce-micro-listen/clips/{clip_id}/audio")
    def ml_audio(clip_id: str, request: "fastapi.Request"):
        role = request.state.role
        u = request.state.user
        try:
            path = ml.check_audio_access(u, clip_id, role=role)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        return FileResponse(path, media_type="audio/mp4")

    @app.post("/fce-micro-listen/clips/{clip_id}/submit")
    def ml_submit(clip_id: str, payload: dict, request: "fastapi.Request"):
        user = _request_user(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        try:
            return _ok(ml.submit(
                user, clip_id,
                answers=payload.get("answers") or {},
                duration_sec=int(payload.get("duration_sec") or 0),
                role=request.state.role,
            ))
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    @app.post("/fce-micro-listen/clips/{clip_id}/relisten")
    def ml_relisten(clip_id: str, request: "fastapi.Request"):
        user = _request_user(request)
        try:
            return _ok(ml.mark_relistened(user, clip_id, role=request.state.role))
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    # ---- 教师内容中心 CRUD ----

    @app.post("/fce-micro-listen-admin/clips")
    def ml_admin_create(payload: dict, request: "fastapi.Request"):
        _require_teacher(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        try:
            return _ok(ml.create_clip(payload))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    @app.put("/fce-micro-listen-admin/clips/{clip_id}")
    def ml_admin_update(clip_id: str, payload: dict, request: "fastapi.Request"):
        _require_teacher(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        try:
            return _ok(ml.update_clip(clip_id, payload))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    @app.delete("/fce-micro-listen-admin/clips/{clip_id}")
    def ml_admin_delete(clip_id: str, request: "fastapi.Request"):
        _require_teacher(request)
        return _ok({"deleted": ml.delete_clip(clip_id)})
