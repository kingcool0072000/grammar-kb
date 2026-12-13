"""周排行榜 + 周排位验收考主存储与聚合器。"""
from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Optional

from .. import dbreg
from ..clock import monday_of, now_cn, today_cn
from .constants import DEFAULT_BOTS, DEFAULT_START_WEEK, DIFFICULTY_MULT, SCHEMA
from .exam import ExamMixin
from .schedule import ScheduleMixin
from .scoring import (
    _daily_learning_reserve,
    _equal_weight_homework_score,
    _exam_window_status,
    _schedule_day_bounds,
    _week_end_iso,
)


class LeagueStore(ScheduleMixin, ExamMixin):
    """周排行榜 + 周排位验收考存储与聚合器。"""

    def __init__(self, fce_db_path: Optional[str] = None,
                 grammar_db_path: Optional[str] = None,
                 exam_db_path: Optional[str] = None):
        self.db_path = fce_db_path or dbreg.fce_db_path()
        self.grammar_db_path = grammar_db_path or dbreg.grammar_db_path()
        self.exam_db_path = exam_db_path or dbreg.exam_db_path()
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def _connect(self):
        return dbreg.connect(self.db_path)

    # ---- 配置（教师调控） ----

    def get_settings(self) -> dict:
        defaults = {
            "enabled": True,
            "difficulty": "standard",
            "exam_open_override": False,
            "start_week": DEFAULT_START_WEEK,
            "bots": DEFAULT_BOTS,
        }
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM league_config").fetchall()
        cfg = dict(defaults)
        for r in rows:
            try:
                cfg[r["key"]] = json.loads(r["value"])
            except (ValueError, TypeError):
                pass
        if cfg.get("difficulty") not in DIFFICULTY_MULT:
            cfg["difficulty"] = "standard"
        if not isinstance(cfg.get("bots"), list) or not cfg["bots"]:
            cfg["bots"] = DEFAULT_BOTS
        else:
            # 补齐旧配置缺的 grade 字段并清掉 emoji 头像
            by_id = {b["id"]: b for b in DEFAULT_BOTS}
            for i, b in enumerate(cfg["bots"]):
                ref = by_id.get(b.get("id")) or DEFAULT_BOTS[i % len(DEFAULT_BOTS)]
                if not b.get("grade"):
                    b["grade"] = ref["grade"]
                b["avatar"] = ""
        return cfg

    def update_settings(self, patch: dict) -> dict:
        cur = self.get_settings()
        if "enabled" in patch:
            cur["enabled"] = bool(patch["enabled"])
        if "difficulty" in patch and patch["difficulty"] in DIFFICULTY_MULT:
            cur["difficulty"] = patch["difficulty"]
        if "exam_open_override" in patch:
            cur["exam_open_override"] = bool(patch["exam_open_override"])
        if "start_week" in patch and str(patch["start_week"] or "").strip():
            cur["start_week"] = str(patch["start_week"]).strip()[:10]
        if "bots" in patch and isinstance(patch["bots"], list) and patch["bots"]:
            clean_bots = []
            for i, b in enumerate(patch["bots"][:10]):
                if not isinstance(b, dict):
                    continue
                base = DEFAULT_BOTS[i % len(DEFAULT_BOTS)]
                er = b.get("exam_range")
                if not (isinstance(er, list) and len(er) == 2):
                    er = base["exam_range"]
                clean_bots.append({
                    "id": str(b.get("id") or f"bot_{i+1}")[:32],
                    "name": str(b.get("name") or base["name"])[:20],
                    "en": str(b.get("en") or base["en"])[:20],
                    "grade": str(b.get("grade") or base["grade"])[:12],
                    "avatar": "",
                    "hw_rate": max(0.3, min(1.0, float(b.get("hw_rate", base["hw_rate"])))),
                    "all_clear_p": max(0.0, min(1.0, float(b.get("all_clear_p", base["all_clear_p"])))),
                    "exam_range": [max(40, min(100, int(er[0]))), max(40, min(100, int(er[1])))],
                    "pace": str(b.get("pace") or base["pace"]),
                    "exam_day": int(b.get("exam_day", base["exam_day"])) % 7,
                    "exam_hour": float(b.get("exam_hour", base["exam_hour"])),
                })
            if clean_bots:
                cur["bots"] = clean_bots
        with self._connect() as conn:
            for k in ("enabled", "difficulty", "exam_open_override", "start_week", "bots"):
                conn.execute(
                    "INSERT OR REPLACE INTO league_config (key, value) VALUES (?, ?)",
                    (k, json.dumps(cur[k], ensure_ascii=False)),
                )
        return cur


    def board(self, plan_store, recite_store, user: str,
              week_start: Optional[str] = None,
              use_snapshot: bool = True,
              preview_future: bool = False) -> dict:
        """获取指定周的排行榜（含作业分项、周排位赛状态、动态流、总目标对标）。"""
        now_dt = now_cn()
        cur_monday = monday_of(now_dt.date()).isoformat()
        next_monday = (date.fromisoformat(cur_monday) + timedelta(days=7)).isoformat()
        ws = (week_start or cur_monday)[:10]
        is_past = ws < cur_monday
        is_future = ws > cur_monday
        cfg = self.get_settings()

        # 已结束周优先读快照（保证历史记录定格不变）
        if is_past and use_snapshot:
            with self._connect() as conn:
                snap = conn.execute(
                    "SELECT payload_json FROM league_week_snapshots"
                    " WHERE week_start = ? AND user = ?",
                    (ws, user),
                ).fetchone()
            if snap:
                try:
                    data = json.loads(snap["payload_json"])
                    data["from_snapshot"] = True
                    return data
                except (ValueError, TypeError):
                    pass

        wv = plan_store.week_view(ws, user)
        overdue = 0
        if not is_past and recite_store is not None:
            try:
                overdue = int(recite_store.review_summary(user).get("overdue") or 0)
            except Exception:
                overdue = 0

        hw = _equal_weight_homework_score(wv, overdue=overdue)
        attempt = self._get_exam_attempt(user, ws)
        exam_done = bool(attempt and attempt.get("submitted_at"))
        my_exam_score = int(attempt["score"]) if exam_done and attempt["score"] is not None else None
        my_exam_points = (my_exam_score * 4) if my_exam_score is not None else 0
        my_exam_dur = int(attempt["duration_sec"] or 0) if exam_done else 0

        me = {
            "id": user,
            "name": user,
            "en": "",
            "grade": "4年级",
            "avatar": "",
            "is_me": True,
            "hw_points": hw["hw_points"],
            "module_points": hw["module_points"],
            "all_clear_bonus": hw["all_clear_bonus"],
            "all_clear": hw["all_clear"],
            "exam_score": my_exam_score,
            "exam_points": my_exam_points,
            "exam_duration": my_exam_dur,
            "total": hw["hw_points"] + my_exam_points,
        }

        entries = [me]
        feed: list[dict] = []

        # 加入本人近期已完成的周计划项动态
        for item in (wv.get("week_pool") or []):
            if item.get("done") and item.get("text"):
                feed.append({
                    "at": "本周",
                    "sort_ts": f"{ws}T12:00:00+08:00",
                    "who": user,
                    "avatar": "",
                    "is_me": True,
                    "text": f"已完成 {item['text']}",
                    "delta": "已完成",
                })
        if exam_done and my_exam_score is not None:
            feed.append({
                "at": str(attempt.get("submitted_at") or "")[5:16].replace("T", " "),
                "sort_ts": str(attempt.get("submitted_at") or ""),
                "who": user,
                "avatar": "",
                "is_me": True,
                "text": f"完成本周周考 · {my_exam_score} 分（{attempt['correct_n']}/{attempt['total_n']}）",
                "delta": f"+{my_exam_points}",
            })

        sched = self.get_or_create_schedule(user, ws, cfg)
        bot_plans = sched.get("bots") or {}
        for bot in cfg["bots"]:
            b_entry, b_feed = self._simulate_bot_week(
                bot, ws, now_dt, wv, cfg["difficulty"],
                bot_plan=bot_plans.get(bot["id"]),
                preview_future=preview_future,
            )
            entries.append(b_entry)
            feed.extend(b_feed)

        # 排序：总分降序 → 周考分降序 → 周考用时升序 → 作业分降序
        entries.sort(key=lambda x: (
            -x["total"],
            -(x["exam_points"]),
            x["exam_duration"] if x["exam_duration"] > 0 else 999999,
            -x["hw_points"],
            0 if x["is_me"] else 1,
        ))
        my_rank = 1
        for i, e in enumerate(entries, 1):
            e["rank"] = i
            if e["is_me"]:
                my_rank = i

        # 追赶提示文案
        ahead = entries[my_rank - 2] if my_rank > 1 else None
        behind = entries[my_rank] if my_rank < len(entries) else None
        if ahead:
            gap = max(1, ahead["total"] - me["total"])
            chase_text = f"距第 {ahead['rank']} 名 {ahead['name']} 仅差 {gap} 分"
        elif behind:
            lead = max(0, me["total"] - behind["total"])
            chase_text = f"暂居第 1 名！领先第 2 名 {behind['name']} {lead} 分"
        else:
            chase_text = "本周领跑中"

        # 排序动态流取最近 10 条
        feed.sort(key=lambda x: x.get("sort_ts") or "", reverse=True)
        feed_out = [{k: v for k, v in f.items() if k != "sort_ts"} for f in feed[:10]]

        exam_win = _exam_window_status(
            now_dt, ws, force_open=bool(cfg.get("exam_open_override")),
        )
        if exam_done:
            exam_win["submitted"] = True
            exam_win["score"] = my_exam_score
            exam_win["correct_n"] = attempt["correct_n"]
            exam_win["total_n"] = attempt["total_n"]
            exam_win["duration_sec"] = my_exam_dur
            exam_win["can_start"] = False
        else:
            exam_win["submitted"] = False

        locked_days, today_idx = _schedule_day_bounds(now_dt, ws)
        daily_reserve, has_daily_mod = _daily_learning_reserve(hw)

        payload = {
            "enabled": bool(cfg.get("enabled", True)),
            "difficulty": cfg.get("difficulty", "standard"),
            "week_start": ws,
            "week_end": _week_end_iso(ws),
            "current_week_start": cur_monday,
            "next_week_start": next_monday,
            "is_current_week": ws == cur_monday,
            "is_past": is_past,
            "is_future": is_future,
            "my_rank": my_rank,
            "total_players": len(entries),
            "me": me,
            "chase_text": chase_text,
            "homework": hw,
            "exam": exam_win,
            "entries": entries,
            "feed": feed_out,
            "daily_schedule": [bot_plans[b["id"]] for b in cfg["bots"] if b["id"] in bot_plans],
            "schedule_meta": {
                "locked_days": locked_days,
                "today_idx": today_idx,
                "daily_reserve": daily_reserve,
                "has_daily_module": has_daily_mod,
                "total_modules": hw["total_modules"],
            },
            "from_snapshot": False,
        }

        if is_past:
            with self._connect() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO league_week_snapshots"
                    " (week_start, user, payload_json, finalized_at)"
                    " VALUES (?, ?, ?, ?)",
                    (ws, user, json.dumps(payload, ensure_ascii=False),
                     now_dt.isoformat(timespec="seconds")),
                )
        return payload

    def history(self, plan_store, recite_store, user: str, weeks: int = 4) -> list[dict]:
        """返回自 start_week 起的最近 weeks 周历史榜摘要（不回溯 start_week 之前的旧周）。"""
        cfg = self.get_settings()
        start_week = str(cfg.get("start_week") or DEFAULT_START_WEEK)[:10]
        cur_m = monday_of(today_cn())
        out = []
        for i in range(weeks):
            ws = (cur_m - timedelta(days=7 * i)).isoformat()
            if ws < start_week:
                break
            b = self.board(plan_store, recite_store, user, week_start=ws)
            top = b["entries"][0] if b["entries"] else {}
            out.append({
                "week_start": ws,
                "week_end": b["week_end"],
                "is_current_week": b["is_current_week"],
                "my_rank": b["my_rank"],
                "total_players": b["total_players"],
                "my_total": b["me"]["total"],
                "my_hw": b["me"]["hw_points"],
                "my_exam": b["me"]["exam_score"],
                "all_clear": b["me"]["all_clear"],
                "champion": top.get("name", ""),
                "champion_total": top.get("total", 0),
            })
        return out

