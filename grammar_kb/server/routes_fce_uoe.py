"""FCE 语用微操路由（固定搭配与短语动词 + 词形变形高频微训练）。"""
from __future__ import annotations

from typing import Optional

import fastapi  # noqa: F401
from fastapi import HTTPException

from .http import _ok, _request_user, _require_teacher


def register_fce_uoe_drill(app, ctx):
    uoe = ctx.uoe_drill

    @app.get("/uoe-drills/sets")
    def uoe_list(
        request: "fastapi.Request",
        user: Optional[str] = None,
        category: Optional[str] = None,
    ):
        role = request.state.role
        u = user if (role == "teacher" and user) else request.state.user
        return _ok(uoe.list_sets(u, role=role, category=category))

    @app.get("/uoe-drills/sets/{set_id}")
    def uoe_get(set_id: str, request: "fastapi.Request", user: Optional[str] = None):
        role = request.state.role
        u = user if (role == "teacher" and user) else request.state.user
        try:
            s = uoe.get_set(u, set_id, role=role)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        if not s:
            raise HTTPException(status_code=404, detail="题组不存在")
        return _ok(s)

    @app.post("/uoe-drills/sets/{set_id}/submit")
    def uoe_submit(set_id: str, payload: dict, request: "fastapi.Request"):
        user = _request_user(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        try:
            return _ok(uoe.submit(
                user, set_id,
                answers=payload.get("answers") or {},
                duration_sec=int(payload.get("duration_sec") or 0),
                role=request.state.role,
            ))
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    # ---- 教师内容中心 CRUD ----

    @app.post("/uoe-drills-admin/sets")
    def uoe_admin_create(payload: dict, request: "fastapi.Request"):
        _require_teacher(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        try:
            return _ok(uoe.create_set(payload))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    @app.put("/uoe-drills-admin/sets/{set_id}")
    def uoe_admin_update(set_id: str, payload: dict, request: "fastapi.Request"):
        _require_teacher(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        try:
            return _ok(uoe.update_set(set_id, payload))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    @app.delete("/uoe-drills-admin/sets/{set_id}")
    def uoe_admin_delete(set_id: str, request: "fastapi.Request"):
        _require_teacher(request)
        return _ok({"deleted": uoe.delete_set(set_id)})
