"""Non-Fiction FCE 短文精读路由。"""
from __future__ import annotations

from typing import Optional

import fastapi  # noqa: F401
from fastapi import HTTPException

from .http import _ok, _request_user


def register_nonfiction(app, ctx):
    nf = ctx.nonfiction

    @app.get("/nonfiction/articles")
    def nf_list(request: "fastapi.Request", user: Optional[str] = None):
        u = user if (request.state.role == "teacher" and user) else request.state.user
        return _ok(nf.list_articles(u))

    @app.get("/nonfiction/articles/{article_id}")
    def nf_get(article_id: str, request: "fastapi.Request", user: Optional[str] = None):
        u = user if (request.state.role == "teacher" and user) else request.state.user
        art = nf.get_article(u, article_id)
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
            ))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
