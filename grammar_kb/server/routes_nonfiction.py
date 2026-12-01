"""Non-Fiction FCE 短文精读路由（学生排课门控 + 教师内容管理 CRUD）。"""
from __future__ import annotations

from typing import Optional

import fastapi  # noqa: F401
from fastapi import HTTPException

from .http import _ok, _request_user, _require_teacher


def register_nonfiction(app, ctx):
    nf = ctx.nonfiction

    @app.get("/nonfiction/articles")
    def nf_list(request: "fastapi.Request", user: Optional[str] = None):
        role = request.state.role
        u = user if (role == "teacher" and user) else request.state.user
        return _ok(nf.list_articles(u, role=role))

    @app.get("/nonfiction/articles/{article_id}")
    def nf_get(article_id: str, request: "fastapi.Request", user: Optional[str] = None):
        role = request.state.role
        u = user if (role == "teacher" and user) else request.state.user
        try:
            art = nf.get_article(u, article_id, role=role)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        if not art:
            raise HTTPException(status_code=404, detail="文章不存在")
        return _ok(art)

    @app.post("/nonfiction/articles/{article_id}/submit")
    def nf_submit(article_id: str, payload: dict, request: "fastapi.Request"):
        user = _request_user(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        try:
            return _ok(nf.submit(
                user, article_id,
                answers=payload.get("answers") or {},
                duration_sec=int(payload.get("duration_sec") or 0),
                role=request.state.role,
            ))
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    # ---- 教师内容中心 CRUD ----

    @app.post("/nonfiction-admin/articles")
    def nf_admin_create(payload: dict, request: "fastapi.Request"):
        _require_teacher(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        try:
            return _ok(nf.create_article(payload))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    @app.put("/nonfiction-admin/articles/{article_id}")
    def nf_admin_update(article_id: str, payload: dict, request: "fastapi.Request"):
        _require_teacher(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        try:
            return _ok(nf.update_article(article_id, payload))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    @app.delete("/nonfiction-admin/articles/{article_id}")
    def nf_admin_delete(article_id: str, request: "fastapi.Request"):
        _require_teacher(request)
        return _ok({"deleted": nf.delete_article(article_id)})
