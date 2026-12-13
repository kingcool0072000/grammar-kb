"""周排行榜 + 周排位验收考 + Non-Fiction 精读（排课门控 + 教师 CRUD）测试。"""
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


def test_league_board_start_week_grades_and_equal_weight_scoring(league_env):
    """start_week=2026-11-30 不回溯旧周；标出 4/5/6 年级；按模块等权计分。"""
    c = _client(league_env)
    hs = _login(c, "malin", "123456")
    ht = _login(c, "teacher", "123456")

    ps = PlanStore(str(league_env / "fce.db"), exam_db_path=str(league_env / "exam.db"),
                   grammar_db_path=str(league_env / "grammar.db"))
    for ws in ("2026-11-16", "2026-11-23", "2026-11-30"):
        ps.put_week(ws, {"vocab_new": 140, "vocab_goal": 140, "lectures": [31], "micro": 1}, "", user="malin")

    with freeze_clock(datetime(2026, 12, 1, 20, 0, tzinfo=CN_TZ)):
        h = c.get("/league/history?weeks=4", headers=hs)
        assert h.status_code == 200
        weeks = h.json()["data"]["weeks"]
        # 仅返回自 2026-11-30 起，不再包含过去两周
        assert [w["week_start"] for w in weeks] == ["2026-11-30"]

        b_cur = c.get("/league/board?week_start=2026-11-30", headers=hs).json()["data"]
        assert b_cur["total_players"] == 6
        assert b_cur["me"]["grade"] == "4年级"
        other_grades = {e["grade"] for e in b_cur["entries"] if not e["is_me"]}
        assert other_grades == {"5年级", "6年级"}
        assert all(e["avatar"] == "" for e in b_cur["entries"])

        mods = {m["name"]: m for m in b_cur["homework"]["modules"]}
        assert len(mods) == 3
        for m in mods.values():
            assert 170 <= m["max_points"] <= 175

        assert c.get("/league/settings", headers=hs).status_code == 403
        r_cfg = c.put("/league/settings", headers=ht, json={
            "difficulty": "gentle", "exam_open_override": True,
        })
        assert r_cfg.status_code == 200
        assert r_cfg.json()["data"]["difficulty"] == "gentle"

        # 学生不可见 7 天预置轨迹；教师可见，且 #1 周日作业必满分 600，支持重新随机生成
        assert "daily_schedule" not in b_cur
        bt = c.get("/league/board?week_start=2026-11-30&user=malin", headers=ht).json()["data"]
        sched = bt["daily_schedule"]
        assert len(sched) == 5
        assert sched[0]["all_clear"] is True and sched[0]["cum_hw"][-1] == 600
        assert len(sched[0]["daily_deltas"]) == 7
        reg = c.post("/league/schedule/regenerate", headers=ht, json={"user": "malin", "week_start": "2026-11-30"})
        assert reg.status_code == 200
        assert reg.json()["data"]["daily_schedule"][0]["cum_hw"][-1] == 600


def test_league_exam_teacher_preview_and_student_submit(league_env):
    """教师可随时预览 20 题在线周考；学生交卷锁分并回流错词。"""
    c = _client(league_env)
    hs = _login(c, "malin", "123456")
    ht = _login(c, "teacher", "123456")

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
        # 学生不能调预览；教师任何时候都可预览全部题目+答案
        assert c.get("/league/exam/preview", headers=hs).status_code == 403
        pv = c.get("/league/exam/preview?user=malin", headers=ht)
        assert pv.status_code == 200
        pvd = pv.json()["data"]
        assert pvd["mode"] == "online"
        assert len(pvd["questions"]) >= 10
        assert all("answer" in q for q in pvd["questions"])

        assert c.post("/league/exam/start", headers=hs, json={}).status_code == 422
        assert c.put("/league/settings", headers=ht, json={"exam_open_override": True}).status_code == 200
        st = c.post("/league/exam/start", headers=hs, json={})
        assert st.status_code == 200
        qs = st.json()["data"]["questions"]
        assert all("answer" not in q for q in qs)

        ans = {q["id"]: ("wrongspell" if q["kind"] == "vocab_spell" else "A") for q in qs}
        sub = c.post("/league/exam/submit", headers=hs, json={"answers": ans, "duration_sec": 180})
        assert sub.status_code == 200
        sd = sub.json()["data"]
        assert sd["recycled_words"] >= 1
        assert sd["board"]["me"]["exam_score"] == sd["score"]
        assert c.post("/league/exam/submit", headers=hs, json={"answers": ans}).status_code == 422


def test_nonfiction_plan_gating_and_teacher_crud(league_env):
    """Non-Fiction：教师可看全部并增删改；学生只看已排入 plan_weeks 的篇目。"""
    c = _client(league_env)
    hs = _login(c, "malin", "123456")
    ht = _login(c, "teacher", "123456")

    # 教师看到全部 42 篇种子文章
    tlst = c.get("/nonfiction/articles", headers=ht).json()["data"]
    assert tlst["total"] == 42
    aid = tlst["items"][0]["id"]

    # 未排课时：学生列表为空，直链 403
    slst0 = c.get("/nonfiction/articles", headers=hs).json()["data"]
    assert slst0["total"] == 0
    assert c.get(f"/nonfiction/articles/{aid}", headers=hs).status_code == 403

    # 排入本周计划后：学生立即可见并可提交答题
    ps = PlanStore(str(league_env / "fce.db"), exam_db_path=str(league_env / "exam.db"),
                   grammar_db_path=str(league_env / "grammar.db"))
    ps.put_week("2026-11-30", {"nonfiction_ids": [aid]}, "", user="malin")

    slst1 = c.get("/nonfiction/articles", headers=hs).json()["data"]
    assert slst1["total"] == 1 and slst1["items"][0]["id"] == aid
    detail = c.get(f"/nonfiction/articles/{aid}", headers=hs).json()["data"]
    assert all("answer" not in q for q in detail["questions"])

    sub = c.post(f"/nonfiction/articles/{aid}/submit", headers=hs, json={
        "answers": {"q1": "B", "q2": "C"}, "duration_sec": 210,
    })
    assert sub.status_code == 200 and sub.json()["data"]["score"] == 100

    # 教师内容中心 CRUD（学生 403）
    new_payload = {
        "title": "Why Coral Reefs Glow",
        "topic": "Marine Science",
        "week": 5,
        "body": "Paragraph one about glowing corals.\n\nParagraph two about marine ecosystems.",
        "questions": [
            {"id": "q1", "stem": "What is it about?", "options": ["A. Coral", "B. Sand"], "answer": "A", "explain": "原文第一段"},
        ],
    }
    assert c.post("/nonfiction-admin/articles", headers=hs, json=new_payload).status_code == 403
    cr = c.post("/nonfiction-admin/articles", headers=ht, json=new_payload)
    assert cr.status_code == 200
    cid = cr.json()["data"]["id"]
    up = c.put(f"/nonfiction-admin/articles/{cid}", headers=ht, json={**new_payload, "title": "Updated Title"})
    assert up.status_code == 200 and up.json()["data"]["title"] == "Updated Title"
    dl = c.delete(f"/nonfiction-admin/articles/{cid}", headers=ht)
    assert dl.status_code == 200 and dl.json()["data"]["deleted"] == 1


def test_league_schedule_edit_and_sprint_respects_past_and_daily(league_env):
    """教师改分数与一键冲刺：已过日期锁定不变，剩余可冲刺且为后续每日学习预留分值。"""
    c = _client(league_env)
    hs = _login(c, "malin", "123456")
    ht = _login(c, "teacher", "123456")

    ps = PlanStore(str(league_env / "fce.db"), exam_db_path=str(league_env / "exam.db"),
                   grammar_db_path=str(league_env / "grammar.db"))
    # 3 个模块（词汇 + 语法 + 微练习）→ 每模块 ~173.3 分 → 每日学习预留 round(173.3 / 7) = 25 分
    ps.put_week("2026-12-07", {"vocab_new": 140, "vocab_goal": 140, "lectures": [31], "micro": 1}, "", user="malin")

    # 冻结在周五 21:30（today_idx=4，周一～周四已过锁定，周五～周日可调）
    with freeze_clock(datetime(2026, 12, 11, 21, 30, tzinfo=CN_TZ)):
        # 学生无权调改分/冲刺接口，且看不到 schedule_meta
        bs = c.get("/league/board?week_start=2026-12-07", headers=hs).json()["data"]
        assert "schedule_meta" not in bs
        assert c.put("/league/schedule", headers=hs, json={"bots": []}).status_code == 403
        assert c.post("/league/schedule/sprint", headers=hs, json={}).status_code == 403

        bt = c.get("/league/board?week_start=2026-12-07&user=malin", headers=ht).json()["data"]
        meta = bt["schedule_meta"]
        assert meta["locked_days"] == 4
        assert meta["today_idx"] == 4
        assert meta["daily_reserve"] == 25
        assert meta["has_daily_module"] is True

        by_id = {b["id"]: b for b in bt["daily_schedule"]}
        mia_past = by_id["bot_mia"]["daily_deltas"][:4]
        leo_past = by_id["bot_leo"]["daily_deltas"][:4]
        leo_orig_all = list(by_id["bot_leo"]["daily_deltas"])

        # 1) 单人一键冲刺（bot_mia）
        sp = c.post("/league/schedule/sprint", headers=ht, json={
            "user": "malin", "week_start": "2026-12-07", "bot_ids": ["bot_mia"],
        })
        assert sp.status_code == 200
        sp_data = sp.json()["data"]
        sp_by_id = {b["id"]: b for b in sp_data["daily_schedule"]}
        mia = sp_by_id["bot_mia"]
        assert mia["daily_deltas"][:4] == mia_past
        assert mia["daily_deltas"][5] == 25 and mia["daily_deltas"][6] == 25
        assert sum(mia["daily_deltas"]) == 520
        assert mia["all_clear"] is True and mia["all_clear_day"] == 4
        assert mia["daily_tags"][4] == "全清"
        assert mia["daily_tags"][5] == "每日" and mia["daily_tags"][6] == "每日"
        assert mia["cum_hw"][4] == 550 and mia["cum_hw"][5] == 575 and mia["cum_hw"][6] == 600
        # 实时榜中周五晚 bot_mia 的作业分应与 cum_hw[4] 对齐（550，不提前吃掉周六日每日分）
        mia_entry = next(e for e in sp_data["entries"] if e["id"] == "bot_mia")
        assert mia_entry["hw_points"] == 550
        # 未指定的 bot_leo 不受影响
        assert sp_by_id["bot_leo"]["daily_deltas"] == leo_orig_all

        # 2) 手动改分数：尝试篡改已过日期（周一～周四）必须被忽略，未过日期与周考分生效
        rem_leo = 520 - sum(leo_past)
        edit_deltas = [999, 999, 999, 999, max(0, rem_leo - 60), 30, 30]
        ed = c.put("/league/schedule", headers=ht, json={
            "user": "malin",
            "week_start": "2026-12-07",
            "bots": [{"id": "bot_leo", "daily_deltas": edit_deltas, "exam_score": 97}],
        })
        assert ed.status_code == 200
        leo2 = next(b for b in ed.json()["data"]["daily_schedule"] if b["id"] == "bot_leo")
        assert leo2["daily_deltas"][:4] == leo_past
        assert leo2["daily_deltas"][4:] == edit_deltas[4:]
        assert leo2["exam_score"] == 97

        # 3) 超出 520 模块分上限应被拒绝（422）
        bad = c.put("/league/schedule", headers=ht, json={
            "user": "malin",
            "week_start": "2026-12-07",
            "bots": [{"id": "bot_leo", "daily_deltas": [0, 0, 0, 0, 500, 100, 100]}],
        })
        assert bad.status_code == 422

    # 4) 历史周封板后不可修改/冲刺
    with freeze_clock(datetime(2026, 12, 14, 10, 0, tzinfo=CN_TZ)):
        assert c.post("/league/schedule/sprint", headers=ht, json={
            "user": "malin", "week_start": "2026-12-07",
        }).status_code == 422
        assert c.put("/league/schedule", headers=ht, json={
            "user": "malin", "week_start": "2026-12-07",
            "bots": [{"id": "bot_leo", "exam_score": 88}],
        }).status_code == 422


def test_cross_module_recycling_exam_to_micro_and_nf_lookup_to_recite(league_env):
    """周考答错的 m<id> 语法/短语题回流微练习；Non-Fiction 同一生词查满 2 次自动入艾宾浩斯复习环。"""
    c = _client(league_env)
    hs = _login(c, "malin", "123456")
    ht = _login(c, "teacher", "123456")

    con = sqlite3.connect(league_env / "fce.db")
    for i in range(6):
        con.execute(
            "INSERT INTO micro_question (category, topic, stem, options_json, answer, explain, status)"
            " VALUES ('phrasal', ?, ?, ?, 'A', '解析', 'published')",
            (f"tp{i}", f"Stem {i}", json.dumps(["A. one", "B. two", "C. three", "D. four"])),
        )
    con.commit()
    con.close()

    with freeze_clock(datetime(2026, 12, 5, 20, 0, tzinfo=CN_TZ)):
        assert c.put("/league/settings", headers=ht, json={"exam_open_override": True}).status_code == 200
        st = c.post("/league/exam/start", headers=hs, json={}).json()["data"]
        # 故意把所有 m<id> 选择题选 B（标准答案为 A）
        ans = {q["id"]: ("word0" if q["kind"] == "vocab_spell" else "B") for q in st["questions"]}
        sub = c.post("/league/exam/submit", headers=hs, json={"answers": ans, "duration_sec": 300})
        assert sub.status_code == 200
        sd = sub.json()["data"]
        assert sd["recycled_questions"] >= 1

    # 次日拉取微练习 + 验证 today() 完成后直接返回 correct_n
    with freeze_clock(datetime(2026, 12, 6, 9, 0, tzinfo=CN_TZ)):
        td0 = c.get("/micro/today", headers=hs).json()["data"]
        assert td0["done"] is False and td0["correct_n"] is None
        qids = [q["id"] for q in td0["questions"]]
        assert len(qids) == 3
        sub_m = c.post("/micro/submit", headers=hs, json={
            "answers": [{"id": qid, "choice": "A"} for qid in qids],
        })
        assert sub_m.status_code == 200
        td1 = c.get("/micro/today", headers=hs).json()["data"]
        assert td1["done"] is True and td1["correct_n"] is not None

    # Non-Fiction 查词闭环：第 1 次不入复习环，第 2 次自动入艾宾浩斯，第 3 次不重复累加 wrong_count
    ps = PlanStore(str(league_env / "fce.db"), exam_db_path=str(league_env / "exam.db"),
                   grammar_db_path=str(league_env / "grammar.db"))
    ps.put_week("2026-11-30", {"nonfiction_ids": ["nf-w1-01"]}, "", user="malin")

    r1 = c.post("/nonfiction/articles/nf-w1-01/lookup", headers=hs, json={"word": "curious"}).json()["data"]
    assert r1["lookup_count"] == 1 and r1["in_review"] is False
    r2 = c.post("/nonfiction/articles/nf-w1-01/lookup", headers=hs, json={"word": "curious"}).json()["data"]
    assert r2["lookup_count"] == 2 and r2["in_review"] is True
    r3 = c.post("/nonfiction/articles/nf-w1-01/lookup", headers=hs, json={"word": "curious"}).json()["data"]
    assert r3["lookup_count"] == 3 and r3["in_review"] is False

    con2 = sqlite3.connect(league_env / "fce.db")
    wc = con2.execute(
        "SELECT wrong_count FROM recite_review WHERE user='malin' AND word='curious'"
    ).fetchone()[0]
    con2.close()
    assert wc == 1
