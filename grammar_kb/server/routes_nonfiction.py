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

    @app.post("/nonfiction/articles/{article_id}/lookup")
    def nf_record_lookup(article_id: str, payload: dict, request: "fastapi.Request"):
        """静默记录学生在 Non-Fiction 中划词/双击查过的词；累计查 ≥2 次或显式指定时自动送入艾宾浩斯复习环。"""
        user = _request_user(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        try:
            res = nf.record_lookup(
                user, article_id,
                word=str(payload.get("word") or ""),
                role=request.state.role,
            )
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

        force_add = bool(payload.get("add_to_review"))
        cnt = int(res.get("lookup_count") or 0)
        in_review = False
        # 仅在首次达到 2 次阈值（cnt == 2）或显式点击加入时触发一次 enter_review，避免后续每次点击重复累加 wrong_count
        if request.state.role != "teacher" and (force_add or cnt == 2):
            w = res["word"]
            levels = {}
            try:
                import sqlite3 as _sq
                from .. import dbreg as _dbreg
                with _sq.connect(_dbreg.grammar_db_path()) as gconn:
                    row = gconn.execute(
                        "SELECT level FROM vocab_word WHERE lower(word) = ?", (w,)
                    ).fetchone()
                    if row is not None:
                        levels[w] = int(row[0])
            except Exception:
                pass
            try:
                added = ctx.recite.enter_review(user, [w], levels=levels)
                in_review = added > 0
            except Exception:
                in_review = False
        res["in_review"] = in_review
        return _ok(res)

    @app.get("/nonfiction-admin/lookups")
    def nf_admin_lookups(request: "fastapi.Request", user: str = "malin"):
        """教师查看某学生在 Non-Fiction 的阅读时长、查词记录与高频生词。"""
        _require_teacher(request)
        return _ok(nf.lookup_analytics(str(user or "malin")[:32]))

    @app.post("/nonfiction-admin/lookups/to-review")
    def nf_admin_to_review(payload: dict, request: "fastapi.Request"):
        """教师将 Non-Fiction 查过的生词一键送入该生艾宾浩斯错词本复习。"""
        _require_teacher(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="参数格式错误")
        student = str(payload.get("user") or "").strip()[:32]
        words = [str(w).strip().lower() for w in (payload.get("words") or []) if str(w).strip()]
        if not student or not words:
            raise HTTPException(status_code=422, detail="请指定学生与单词列表")
        levels = {}
        try:
            import sqlite3 as _sq
            from .. import dbreg as _dbreg
            with _sq.connect(_dbreg.grammar_db_path()) as gconn:
                marks = ",".join("?" for _ in words)
                for w, lv in gconn.execute(
                    f"SELECT lower(word), level FROM vocab_word WHERE lower(word) IN ({marks})",
                    words,
                ):
                    levels[w] = int(lv)
        except Exception:
            pass
        n = ctx.recite.enter_review(student, words, levels=levels)
        return _ok({"user": student, "added": n})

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
