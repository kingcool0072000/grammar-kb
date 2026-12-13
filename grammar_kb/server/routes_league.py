"""周排行榜与周排位赛路由。"""
from __future__ import annotations

from typing import Optional

import fastapi  # noqa: F401
from fastapi import HTTPException

from .http import _ok, _request_user, _require_teacher


def register_league(app, ctx):
    league = ctx.league
    plan = ctx.plan
    recite = ctx.recite

    @app.get("/league/board")
    def league_board(
        request: "fastapi.Request",
        week_start: Optional[str] = None,
        user: Optional[str] = None,
    ):
        """本周或历史周排行榜。学生只能看自己的小组榜；教师可指定学生。"""
        u = user if (request.state.role == "teacher" and user) else request.state.user
        is_teacher = request.state.role == "teacher"
        data = league.board(plan, recite, u, week_start=week_start, preview_future=is_teacher)
        if not is_teacher:
            data = {k: v for k, v in data.items() if k not in ("daily_schedule", "schedule_meta")}
        return _ok(data)

    @app.get("/league/history")
    def league_history(
        request: "fastapi.Request",
        user: Optional[str] = None,
        weeks: int = 4,
    ):
        """最近 N 周历史榜摘要（含上周/上上周定格记录）。"""
        u = user if (request.state.role == "teacher" and user) else request.state.user
        n = max(1, min(12, int(weeks or 4)))
        return _ok({"user": u, "weeks": league.history(plan, recite, u, weeks=n)})

    @app.post("/league/exam/start")
    def league_exam_start(request: "fastapi.Request", payload: Optional[dict] = None):
        """拉取本周排位赛试卷（20 题纯客观/拼写）。"""
        user = _request_user(request)
        ws = (payload or {}).get("week_start") if isinstance(payload, dict) else None
        try:
            return _ok(league.start_exam(user, week_start=ws))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    @app.post("/league/exam/submit")
    def league_exam_submit(payload: dict, request: "fastapi.Request"):
        """提交本周排位赛答案：自动判分、错词回流艾宾浩斯、刷新排行榜。"""
        user = _request_user(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        try:
            res = league.submit_exam(
                user,
                answers=payload.get("answers") or {},
                duration_sec=int(payload.get("duration_sec") or 0),
                week_start=payload.get("week_start"),
                recite_store=recite,
                micro_store=ctx.micro,
            )
            res["board"] = league.board(plan, recite, user, week_start=res["week_start"])
            return _ok(res)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    @app.get("/league/exam/preview")
    def league_exam_preview(
        request: "fastapi.Request",
        user: Optional[str] = None,
        week_start: Optional[str] = None,
    ):
        """教师预览本周在线周考 20 道题目（含答案与解析）。"""
        _require_teacher(request)
        return _ok(league.preview_exam(user or "malin", week_start=week_start))

    @app.post("/league/schedule/regenerate")
    def league_schedule_regen(request: "fastapi.Request", payload: Optional[dict] = None):
        """教师重新随机生成本周 7 天虚拟同学预置轨迹。"""
        _require_teacher(request)
        p = payload if isinstance(payload, dict) else {}
        u = str(p.get("user") or "malin")
        ws = p.get("week_start")
        league.regenerate_schedule(u, week_start=ws)
        return _ok(league.board(plan, recite, u, week_start=ws, preview_future=True))

    @app.put("/league/schedule")
    def league_schedule_put(payload: dict, request: "fastapi.Request"):
        """教师手动修改本周/下周 7 天预置推进表分数（已过日期锁定不可改）。"""
        _require_teacher(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        u = str(payload.get("user") or "malin")
        ws = payload.get("week_start")
        bots_patch = payload.get("bots") or []
        try:
            league.update_schedule(plan, u, bots_patch, week_start=ws)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        return _ok(league.board(plan, recite, u, week_start=ws, preview_future=True))

    @app.post("/league/schedule/sprint")
    def league_schedule_sprint(request: "fastapi.Request", payload: Optional[dict] = None):
        """教师一键冲刺：已过日期不变，今日冲刺清零剩余周作业，后续天数自动预留每日学习分。"""
        _require_teacher(request)
        p = payload if isinstance(payload, dict) else {}
        u = str(p.get("user") or "malin")
        ws = p.get("week_start")
        bot_ids = p.get("bot_ids")
        if bot_ids is not None and not isinstance(bot_ids, list):
            raise HTTPException(status_code=422, detail="bot_ids 须为列表")
        try:
            league.sprint_schedule(plan, u, bot_ids=bot_ids, week_start=ws)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        return _ok(league.board(plan, recite, u, week_start=ws, preview_future=True))

    @app.get("/league/settings")
    def league_settings_get(request: "fastapi.Request"):
        _require_teacher(request)
        return _ok(league.get_settings())

    @app.put("/league/settings")
    def league_settings_put(payload: dict, request: "fastapi.Request"):
        _require_teacher(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        return _ok(league.update_settings(payload))
