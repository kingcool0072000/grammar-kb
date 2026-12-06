"""SOP 错题断点贴标 + 教师端 5 大原子能力覆盖率审计路由。"""
from __future__ import annotations

from typing import Optional

import fastapi  # noqa: F401
from fastapi import HTTPException

from .http import _ok, _request_user, _require_teacher


def register_sop(app, ctx):
    sop = ctx.sop

    @app.post("/sop/error-tags")
    def sop_save_tag(payload: dict, request: "fastapi.Request"):
        user = _request_user(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        try:
            return _ok(sop.save_tag(
                user=user,
                source=payload.get("source") or "",
                item_key=payload.get("item_key") or "",
                atomic_skill=payload.get("atomic_skill") or "paraphrase",
                break_type=payload.get("break_type") or "",
                trap_tag=payload.get("trap_tag") or "",
                prompt_text=payload.get("prompt_text") or "",
                note=payload.get("note") or "",
            ))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    @app.get("/sop/error-tags")
    def sop_list_tags(
        request: "fastapi.Request",
        user: Optional[str] = None,
        source: Optional[str] = None,
        prefix: Optional[str] = None,
    ):
        role = request.state.role
        u = user if (role == "teacher" and user) else request.state.user
        return _ok({"items": sop.list_tags(u, source=source, prefix=prefix)})

    @app.get("/sop/audit")
    def sop_audit(
        request: "fastapi.Request",
        user: Optional[str] = None,
        days: int = 28,
    ):
        _require_teacher(request)
        return _ok(sop.audit(user or "malin", days=days))

    @app.get("/feedback/recent")
    def feedback_recent(
        request: "fastapi.Request",
        user: Optional[str] = None,
        days: int = 7,
    ):
        """近 N 天老师批改反馈瀑布流（学生看自己；教师可指定学生）。"""
        role = request.state.role
        u = user if (role == "teacher" and user) else request.state.user
        return _ok(sop.recent_feedback(u, days=days))
