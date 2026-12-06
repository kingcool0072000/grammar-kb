"""做题 SOP 断点贴标与 5 大能力审计 + 语用微操（固定搭配/词形变形）+ 下一周排位预演测试。"""
from __future__ import annotations

import json
import sqlite3
from datetime import timedelta

import pytest

from grammar_kb.clock import now_cn
from grammar_kb.fce_uoe_drill import UoeDrillStore
from grammar_kb.league import LeagueStore, monday_of
from grammar_kb.sop import SopStore


def _setup_db(tmp_path):
    db = str(tmp_path / "fce.db")
    uoe = UoeDrillStore(fce_db_path=db)
    sop = SopStore(fce_db_path=db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS plan_weeks ("
            " user TEXT, week_start TEXT, tasks TEXT, notes TEXT, updated_at TEXT)"
        )
    return db, uoe, sop


def test_uoe_drills_seed_gating_grading_and_crud(tmp_path):
    db, uoe, _ = _setup_db(tmp_path)
    all_sets = uoe.list_sets("teacher", role="teacher")
    assert all_sets["total"] == 12
    assert all_sets["collocation_count"] == 6
    assert all_sets["wordform_count"] == 6

    # 未排课前学生看不到
    assert uoe.list_sets("malin", role="student")["total"] == 0
    with pytest.raises(PermissionError):
        uoe.get_set("malin", "col_01", role="student")

    # 排入 1 组固定搭配 + 1 组词形变形
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO plan_weeks (user, week_start, tasks, notes, updated_at)"
            " VALUES ('malin', '2026-12-07', ?, '', '2026-12-07T08:00:00')",
            (json.dumps({"uoe_drill_ids": ["col_01", "wf_02"]}),),
        )
    assert uoe.list_sets("malin", role="student")["total"] == 2

    # 词形变形多拼写变体判分（behavior / behaviour）
    sub = uoe.submit(
        "malin", "wf_02",
        answers={"q1": "growth", "q2": "Behavior", "q3": "invention",
                 "q4": "decision", "q5": "performance", "q6": "development"},
        duration_sec=90, role="student",
    )
    assert sub["correct_n"] == 6
    assert sub["score"] == 100

    # 教师新增与删除
    created = uoe.create_set({
        "category": "collocation",
        "title": "自定义搭配组",
        "questions": [{"id": "q1", "type": "mcq4", "stem": "Test ___", "options": ["A. a", "B. b"], "answer": "A"}],
    })
    assert created["id"].startswith("col_")
    assert uoe.delete_set(created["id"]) == 1


def test_sop_error_tags_and_teacher_audit(tmp_path):
    db, uoe, sop = _setup_db(tmp_path)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO plan_weeks (user, week_start, tasks, notes, updated_at)"
            " VALUES ('malin', '2026-12-07', ?, '', '2026-12-07T08:00:00')",
            (json.dumps({"uoe_drill_ids": ["col_01"]}),),
        )
    # 故意错 4 题，触发 collocation 预警
    uoe.submit("malin", "col_01", answers={"q1": "B", "q2": "C", "q3": "A", "q4": "B", "q5": "A", "q6": "A"}, role="student")

    sop.save_tag("malin", "uoe_drill", "col_01:q3", "collocation", "trap", trap_tag="原词坑", prompt_text="make progress")
    sop.save_tag("malin", "uoe_drill", "col_01:q4", "collocation", "trap", trap_tag="原词坑", prompt_text="take part in")
    sop.save_tag("malin", "uoe_drill", "col_01:q5", "collocation", "knowledge", prompt_text="do a favour")

    aud = sop.audit("malin", days=28)
    assert aud["tag_total"] == 3
    assert aud["trap_tags"][0] == {"tag": "原词坑", "count": 2}
    col = next(s for s in aud["skills"] if s["id"] == "collocation")
    assert col["total_q"] == 6
    assert col["wrong_q"] == 4
    assert col["status"] == "alert"
    wf = next(s for s in aud["skills"] if s["id"] == "wordform")
    assert wf["status"] == "gap"


def test_league_next_week_future_preview(tmp_path):
    db = str(tmp_path / "fce.db")
    league = LeagueStore(fce_db_path=db)

    class _DummyPlan:
        def week_view(self, ws, user):
            return {"tasks": {}, "dims": [], "week_pool": []}

    cur_mon = monday_of(now_cn().date())
    next_ws = (cur_mon + timedelta(days=7)).isoformat()
    b = league.board(_DummyPlan(), None, "malin", week_start=next_ws, preview_future=True)
    assert b["is_future"] is True
    assert b["next_week_start"] == next_ws
    assert len(b["daily_schedule"]) == 5
    # 预演模式下第 1 名林子轩周日收口作业应为满分 600，且已有周考分
    lin = next(e for e in b["entries"] if e["name"] == "林子轩")
    assert lin["hw_points"] == 600
    assert lin["exam_score"] is not None


def test_sop_audit_with_prod_fce_submission_schema_and_recent_feedback(tmp_path):
    db, _, sop = _setup_db(tmp_path)
    today = now_cn().isoformat(timespec="seconds")
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE fce_submission ("
            " id INTEGER PRIMARY KEY, user TEXT, test_id INT, paper TEXT, part INT,"
            " auto_score INT, total INT, status TEXT, teacher_score INT,"
            " teacher_comment TEXT, created_at TEXT)"
        )
        conn.execute(
            "INSERT INTO fce_submission VALUES"
            " (1, 'malin', 1, 'Listening', 3, 0, 5, 'graded', NULL, '注意同义替换', ?)",
            (today,),
        )
        conn.execute(
            "CREATE TABLE nce2_submission ("
            " id INTEGER PRIMARY KEY, user TEXT, lesson_id INT, kind TEXT,"
            " status TEXT, teacher_score INT, teacher_comment TEXT, graded_at TEXT, created_at TEXT)"
        )
        conn.execute(
            "INSERT INTO nce2_submission VALUES"
            " (1, 'malin', 15, 'shadow', 'graded', 92, '连读很自然', ?, ?)",
            (today, today),
        )

    aud = sop.audit("malin", days=28)
    para = next(s for s in aud["skills"] if s["id"] == "paraphrase")
    assert para["total_q"] == 5
    assert para["wrong_q"] == 5
    assert para["status"] == "alert"

    fb = sop.recent_feedback("malin", days=7)
    assert fb["total"] == 2
    cats = {x["category"] for x in fb["items"]}
    assert cats == {"FCE真题", "NCE2跟读"}
