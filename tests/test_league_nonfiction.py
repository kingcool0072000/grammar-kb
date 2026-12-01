"""周排行榜 + 周排位验收考 + Non-Fiction 精读端点测试。"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from grammar_kb.clock import CN_TZ, freeze_clock  # noqa: E402
from grammar_kb.plan.store import PlanStore  # noqa: E402
from grammar_kb.server import create_app  # noqa: E402


@pytest.fixture()
def league_env(tmp_path, monkeypatch):
    monkeypatch.setenv("GRAMMAR_KB_USERS", str(tmp_path / "users.json"))
    monkeypatch.setenv("GRAMMAR_KB_AUTH_SECRET", str(tmp_path / "secret.key"))
    monkeypatch.setenv("RECITE_DEDUP_WINDOW_SEC", "0")
    gdb = sqlite3.connect(tmp_path / "grammar.db")
    gdb.execute(
        "CREATE TABLE vocab_word (word TEXT PRIMARY KEY, level INTEGER NOT NULL,"
        " pos TEXT DEFAULT '[]', gloss TEXT DEFAULT '', meanings TEXT DEFAULT '[]',"
        " example TEXT DEFAULT '', extra TEXT DEFAULT '{}')"
    )
    for i in range(15):
        gdb.execute(
            "INSERT INTO vocab_word (word, level, gloss) VALUES (?, 1, ?)",
            (f"word{i}", f"释义{i}"),
        )
    gdb.commit()
    gdb.close()
    return tmp_path


def _client(env) -> TestClient:
    return TestClient(create_app(
        str(env / "grammar.db"), str(env / "exam.db"),
        fce_db_path=str(env / "fce.db"),
    ))


def _login(c, user, password):
    r = c.post("/auth/login", json={"user": user, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['data']['token']}"}


def test_league_board_history_and_equal_weight_scoring(league_env):
    """周榜按模块等权计分（不按 1 词 1 分），历史过去 2 周自动生成并持久化快照。"""
    c = _client(league_env)
    hs = _login(c, "malin", "123456")
    ht = _login(c, "teacher", "123456")

    ps = PlanStore(str(league_env / "fce.db"), exam_db_path=str(league_env / "exam.db"),
                   grammar_db_path=str(league_env / "grammar.db"))
    # 种本周与前两周计划（词汇 140 词 + 语法 1 讲 + 微练习）
    for ws in ("2026-11-16", "2026-11-23", "2026-11-30"):
        ps.put_week(ws, {"vocab_new": 140, "vocab_goal": 140, "lectures": [31], "micro": 1}, "", user="malin")

    with freeze_clock(datetime(2026, 12, 1, 20, 0, tzinfo=CN_TZ)):
        h = c.get("/league/history?weeks=3", headers=hs)
        assert h.status_code == 200
        weeks = h.json()["data"]["weeks"]
        assert [w["week_start"] for w in weeks] == ["2026-11-30", "2026-11-23", "2026-11-16"]

        # 过去两周应已写入快照表，再次查询走 from_snapshot=True
        b_prev = c.get("/league/board?week_start=2026-11-23", headers=hs).json()["data"]
        assert b_prev["from_snapshot"] is True
        assert b_prev["total_players"] == 6  # 1 真实学生 + 5 虚拟同学

        # 验证模块等权：3 个模块各占 ~173 分，词汇不是 140 分
        b_cur = c.get("/league/board?week_start=2026-11-30", headers=hs).json()["data"]
        mods = {m["name"]: m for m in b_cur["homework"]["modules"]}
        assert len(mods) == 3
        for m in mods.values():
            assert 170 <= m["max_points"] <= 175

        # 学生不可改教师调控；教师可改压力档位与提前开考
        assert c.get("/league/settings", headers=hs).status_code == 403
        r_cfg = c.put("/league/settings", headers=ht, json={
            "difficulty": "gentle", "exam_open_override": True,
        })
        assert r_cfg.status_code == 200
        assert r_cfg.json()["data"]["difficulty"] == "gentle"


def test_league_exam_start_submit_and_recycle(league_env):
    """周排位赛开考、判分锁定首考成绩，并将答错单词回流进 recite_review。"""
    c = _client(league_env)
    hs = _login(c, "malin", "123456")
    ht = _login(c, "teacher", "123456")

    # 种 5 道微练习题
    con = sqlite3.connect(league_env / "fce.db")
    for i in range(5):
        con.execute(
            "INSERT INTO micro_question (category, stem, options_json, answer, explain, status)"
            " VALUES ('phrasal', ?, ?, 'A', '解析', 'published')",
            (f"Q{i}", json.dumps(["A. one", "B. two", "C. three", "D. four"])),
        )
    con.commit()
    con.close()

    with freeze_clock(datetime(2026, 12, 1, 20, 0, tzinfo=CN_TZ)):
        # 周二默认未开考
        assert c.post("/league/exam/start", headers=hs, json={}).status_code == 422
        # 教师提前开放
        assert c.put("/league/settings", headers=ht, json={"exam_open_override": True}).status_code == 200
        st = c.post("/league/exam/start", headers=hs, json={})
        assert st.status_code == 200
        qs = st.json()["data"]["questions"]
        assert len(qs) >= 10
        assert all("answer" not in q for q in qs)

        # 交卷：故意答错一部分拼写题，验证错词回流
        ans = {q["id"]: ("wrongspell" if q["kind"] == "vocab_spell" else "A") for q in qs}
        sub = c.post("/league/exam/submit", headers=hs, json={"answers": ans, "duration_sec": 180})
        assert sub.status_code == 200
        sd = sub.json()["data"]
        assert sd["recycled_words"] >= 1
        assert sd["board"]["me"]["exam_score"] == sd["score"]
        # 重复提交被拒（仅首考计榜）
        assert c.post("/league/exam/submit", headers=hs, json={"answers": ans}).status_code == 422


def test_nonfiction_list_get_and_submit(league_env):
    """Non-Fiction 短文库含 12 篇（4 周 × 3 篇），每篇约 NCE 2 倍长度 + 2 道 FCE 题。"""
    c = _client(league_env)
    hs = _login(c, "malin", "123456")

    lst = c.get("/nonfiction/articles", headers=hs)
    assert lst.status_code == 200
    items = lst.json()["data"]["items"]
    assert len(items) == 12
    assert all(it["word_count"] >= 250 and it["question_count"] == 2 for it in items)

    aid = items[0]["id"]
    detail = c.get(f"/nonfiction/articles/{aid}", headers=hs).json()["data"]
    assert detail["attempt"] is None
    assert all("answer" not in q for q in detail["questions"])

    sub = c.post(f"/nonfiction/articles/{aid}/submit", headers=hs, json={
        "answers": {"q1": "B", "q2": "C"}, "duration_sec": 210,
    })
    assert sub.status_code == 200
    assert sub.json()["data"]["correct_n"] == 2
    assert sub.json()["data"]["score"] == 100

    after = c.get("/nonfiction/articles", headers=hs).json()["data"]
    assert after["done_count"] == 1
