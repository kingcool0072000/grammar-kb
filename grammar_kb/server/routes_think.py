"""FCE 口写 · 思维表达路由（按孩子开放权限 + 一题两练提交 + 教师内容中心与人工批改）。"""
from __future__ import annotations

from typing import Optional

import fastapi  # noqa: F401
from fastapi import HTTPException, Response

from .http import _ok, _request_user, _require_teacher


def register_fce_think(app, ctx):
    think = ctx.fce_think
    users = ctx.users

    # ---- 学生/教师开放状态 ----

    @app.get("/fce-think/access/me")
    def think_access_me(request: "fastapi.Request"):
        role = request.state.role
        if role == "teacher":
            return _ok({"user": request.state.user, "enabled": True, "max_level": 5})
        return _ok(think.get_access(request.state.user))

    # ---- 题库列表与单题详情 ----

    @app.get("/fce-think/items")
    def think_items_list(
        request: "fastapi.Request",
        user: Optional[str] = None,
        level: Optional[int] = None,
    ):
        role = request.state.role
        u = user if (role == "teacher" and user) else request.state.user
        try:
            return _ok(think.list_items(u, role=role, level=level))
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))

    @app.get("/fce-think/items/{item_id}")
    def think_item_get(
        item_id: str,
        request: "fastapi.Request",
        user: Optional[str] = None,
    ):
        role = request.state.role
        u = user if (role == "teacher" and user) else request.state.user
        try:
            it = think.get_item(u, item_id, role=role)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        if not it:
            raise HTTPException(status_code=404, detail="题目不存在")
        return _ok(it)

    # ---- 一题两练提交（录音 / OCR 作文文本） ----

    @app.post("/fce-think/items/{item_id}/speak")
    def think_submit_speak(item_id: str, payload: dict, request: "fastapi.Request"):
        user = _request_user(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        try:
            return _ok(think.submit_speak(
                user, item_id,
                audio_b64=str(payload.get("audio_b64") or ""),
                mime=str(payload.get("mime") or "audio/webm"),
                duration_sec=int(payload.get("duration_sec") or 0),
                hint_tier=int(payload.get("hint_tier") or 0),
                idea_notes=str(payload.get("idea_notes") or ""),
                role=request.state.role,
            ))
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    @app.post("/fce-think/items/{item_id}/essay")
    def think_submit_essay(item_id: str, payload: dict, request: "fastapi.Request"):
        user = _request_user(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        try:
            return _ok(think.submit_essay(
                user, item_id,
                essay_text=str(payload.get("essay_text") or ""),
                hint_tier=int(payload.get("hint_tier") or 0),
                idea_notes=str(payload.get("idea_notes") or ""),
                role=request.state.role,
            ))
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    @app.get("/fce-think/submissions/{sub_id}/audio")
    def think_sub_audio(sub_id: int, request: "fastapi.Request"):
        try:
            data, mime = think.get_audio(sub_id, request.state.user, role=request.state.role)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        return Response(content=data, media_type=mime)

    # ---- 教师内容中心：按孩子开放 + 批改队列 + 题库 CRUD ----

    @app.get("/fce-think-admin/access")
    def think_admin_access_list(request: "fastapi.Request"):
        _require_teacher(request)
        students = [u["user"] for u in users.list_users() if u.get("role") == "student"]
        return _ok({"students": think.list_access(students)})

    @app.put("/fce-think-admin/access/{student}")
    def think_admin_access_set(student: str, payload: dict, request: "fastapi.Request"):
        _require_teacher(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        try:
            return _ok(think.set_access(
                student,
                enabled=bool(payload.get("enabled")),
                max_level=int(payload.get("max_level") or 2),
            ))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    @app.get("/fce-think-admin/submissions")
    def think_admin_submissions(
        request: "fastapi.Request",
        user: Optional[str] = None,
        pending_only: bool = False,
        limit: int = 80,
    ):
        _require_teacher(request)
        items = think.list_submissions(
            user=(user or None), pending_only=bool(pending_only), limit=limit,
        )
        pending_n = sum(1 for x in items if x.get("pending"))
        return _ok({"items": items, "total": len(items), "pending": pending_n})

    @app.post("/fce-think-admin/submissions/{sub_id}/grade")
    def think_admin_grade(sub_id: int, payload: dict, request: "fastapi.Request"):
        _require_teacher(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        try:
            return _ok(think.grade_submission(
                sub_id,
                speak_score=payload.get("speak_score"),
                write_score=payload.get("write_score"),
                think_tag=str(payload.get("think_tag") or ""),
                expr_tag=str(payload.get("expr_tag") or ""),
                rewrite_note=str(payload.get("rewrite_note") or ""),
                comment=str(payload.get("comment") or ""),
            ))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    @app.get("/fce-think-admin/diagnosis")
    def think_admin_diagnosis(request: "fastapi.Request", user: str = "malin"):
        _require_teacher(request)
        return _ok(think.student_diagnosis(user))

    @app.post("/fce-think-admin/items")
    def think_admin_create(payload: dict, request: "fastapi.Request"):
        _require_teacher(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        try:
            return _ok(think.create_item(payload))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    @app.put("/fce-think-admin/items/{item_id}")
    def think_admin_update(item_id: str, payload: dict, request: "fastapi.Request"):
        _require_teacher(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        try:
            return _ok(think.update_item(item_id, payload))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    @app.delete("/fce-think-admin/items/{item_id}")
    def think_admin_delete(item_id: str, request: "fastapi.Request"):
        _require_teacher(request)
        if not think.delete_item(item_id):
            raise HTTPException(status_code=404, detail="题目不存在")
        return _ok({"id": item_id})
