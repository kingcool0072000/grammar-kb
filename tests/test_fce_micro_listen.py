"""FCE 听力微精听（片段播种、排课门控、盲听隐藏原文、交卷拆坑、复听打卡、教师 CRUD）。"""
from __future__ import annotations

import json
import sqlite3

import pytest

from grammar_kb.fce_micro_listen import FceMicroListenStore


def _make_store(tmp_path):
    db = str(tmp_path / "fce.db")
    audio_dir = tmp_path / "clips"
    audio_dir.mkdir()
    # 创建伪音频文件用于音频访问校验
    (audio_dir / "t1_p1_q1.m4a").write_bytes(b"fake-m4a")
    store = FceMicroListenStore(fce_db_path=db, audio_dir=audio_dir)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS plan_weeks ("
            " user TEXT, week_start TEXT, tasks TEXT, notes TEXT, updated_at TEXT)"
        )
    return store, db


def _assign_clips(db: str, user: str, clip_ids: list[str]):
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO plan_weeks (user, week_start, tasks, notes, updated_at)"
            " VALUES (?, '2026-12-07', ?, '', '2026-12-07T08:00:00')",
            (user, json.dumps({"micro_listen_ids": clip_ids})),
        )


def test_seed_loads_all_80_clips_and_gapfill_grading(tmp_path):
    store, db = _make_store(tmp_path)
    res = store.list_clips("teacher", role="teacher")
    assert res["total"] == 80
    assert {c["test_id"] for c in res["items"]} == {1, 2, 3, 4}
    assert {c["part"] for c in res["items"]} == {1, 2, 3, 4}
    for c in res["items"]:
        assert 20 <= c["duration_sec"] <= 100

    # Part 2 gapFill 多解与括号可选词判分
    _assign_clips(db, "malin", ["t1_p2_c1"])
    sub = store.submit(
        "malin", "t1_p2_c1",
        answers={"q9": "Movie", "q10": "guide", "q11": "mountain"},
        duration_sec=60, role="student",
    )
    assert sub["correct_n"] == 3
    assert sub["total_n"] == 3
    assert sub["score"] == 100


def test_student_gating_and_blind_mode(tmp_path):
    store, db = _make_store(tmp_path)
    # 未排课前：学生看不到任何片段，且直连 403
    empty = store.list_clips("malin", role="student")
    assert empty["total"] == 0
    with pytest.raises(PermissionError):
        store.get_clip("malin", "t1_p1_q1", role="student")
    with pytest.raises(PermissionError):
        store.check_audio_access("malin", "t1_p1_q1", role="student")

    # 排入 2 段后开放
    _assign_clips(db, "malin", ["t1_p1_q1", "t1_p3_s1"])
    listed = store.list_clips("malin", role="student")
    assert listed["total"] == 2
    assert {c["id"] for c in listed["items"]} == {"t1_p1_q1", "t1_p3_s1"}

    # 音频可访问
    p = store.check_audio_access("malin", "t1_p1_q1", role="student")
    assert p.name == "t1_p1_q1.m4a"

    # 盲听阶段隐藏原文、陷阱与答案
    clip = store.get_clip("malin", "t1_p1_q1", role="student")
    assert clip["transcript"] == ""
    assert clip["answer_spans"] == []
    assert clip["trap_spans"] == []
    assert clip["trap_note"] == ""
    assert clip["paraphrases"] == []
    assert "answer" not in clip["questions"][0]

    # 交卷后展开原文与拆坑解析
    sub = store.submit("malin", "t1_p1_q1", answers={"q1": "C"}, duration_sec=45, role="student")
    assert sub["correct_n"] == 1
    assert sub["total_n"] == 1
    assert sub["score"] == 100
    assert "Centi-Pedal" in sub["transcript"]
    assert len(sub["answer_spans"]) >= 1
    assert len(sub["paraphrases"]) >= 1
    assert sub["relistened"] is False

    # 复听打卡
    rel = store.mark_relistened("malin", "t1_p1_q1", role="student")
    assert rel["relistened"] is True
    listed_after = store.list_clips("malin", role="student")
    assert listed_after["done_count"] == 1
    assert listed_after["relistened_count"] == 1


def test_teacher_crud_and_disable(tmp_path):
    store, db = _make_store(tmp_path)
    created = store.create_clip({
        "id": "custom_clip_1",
        "test_id": 2,
        "part": 1,
        "title": "Test 2 Custom Clip",
        "transcript": "Hello world.",
        "answer_spans": ["Hello"],
        "trap_note": "Watch out.",
        "questions": [
            {"id": "q1", "stem": "What did they say?", "options": ["A. Hi", "B. Bye", "C. No"], "answer": "A"},
        ],
    })
    assert created["id"] == "custom_clip_1"

    _assign_clips(db, "malin", ["custom_clip_1"])
    assert store.list_clips("malin", role="student")["total"] == 1

    # 停用后学生不可见
    updated = store.update_clip("custom_clip_1", {"enabled": False, "title": "Updated Title"})
    assert updated["enabled"] is False
    assert updated["title"] == "Updated Title"
    assert store.list_clips("malin", role="student")["total"] == 0

    assert store.delete_clip("custom_clip_1") == 1
    assert store.get_clip("teacher", "custom_clip_1", role="teacher") is None
