"""虚拟同学 7 天预置作业推进表生成、教师改分与一键冲刺。"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Optional

from ..clock import CN_TZ, monday_of, now_cn, today_cn
from .constants import ALL_CLEAR_BONUS, DIFFICULTY_MULT, HOMEWORK_MODULES_MAX
from .scoring import (
    _daily_learning_reserve,
    _equal_weight_homework_score,
    _recompute_bot_plan,
    _schedule_day_bounds,
    _seed_rng,
)


class ScheduleMixin:
    # ---- 本周 7 天预置轨迹（周一～周日每日随机波动：含赶工/拖拉；#1 必满分 600，#2 偶尔满分 600） ----

    def _build_week_schedule(self, bots: list[dict], week_start: str,
                             difficulty: str, seed: int = 0) -> dict:
        """为一周 7 天预置每位虚拟同学的每日作业增量与周考分数。"""
        mult = DIFFICULTY_MULT.get(difficulty, 1.0)
        plans: dict[str, dict] = {}
        for idx, bot in enumerate(bots):
            bid = bot["id"]
            rng = _seed_rng("sched_v2", week_start, bid, seed)
            pace = bot.get("pace", "steady")

            # 第 1 名（林子轩 / idx==0）：日常作业必满分 600（520 + 80 全清）
            # 第 2 名（陈诺 / idx==1）：偶尔满分 600（约 45% 概率）
            if idx == 0:
                all_clear = True
                target_mod = HOMEWORK_MODULES_MAX
            elif idx == 1:
                all_clear = rng.random() < 0.45
                target_mod = (
                    HOMEWORK_MODULES_MAX if all_clear
                    else min(HOMEWORK_MODULES_MAX - 8, round(rng.randint(470, 512) * mult))
                )
            else:
                all_clear = False
                base_mod = round(HOMEWORK_MODULES_MAX * bot.get("hw_rate", 0.75) * mult)
                target_mod = max(240, min(HOMEWORK_MODULES_MAX - 15, base_mod + rng.randint(-28, 24)))

            # 生成 7 天权重（含随机拖拉日与赶工日，保证每天都有变化）
            if idx == 0:
                # 稳健学霸：每天有起伏，偶有小爆发，周末收口满分
                raw_w = [rng.uniform(0.9, 1.5) for _ in range(7)]
                crunch_d = rng.choice([4, 5])
                raw_w[crunch_d] *= 1.45
            elif pace == "weekend_rush":
                # 典型工作日拖拉、周末猛赶工
                raw_w = [rng.uniform(0.1, 0.55) for _ in range(4)] + [
                    rng.uniform(0.8, 1.4), rng.uniform(2.0, 3.0), rng.uniform(1.8, 2.8),
                ]
                raw_w[rng.choice([0, 1, 2])] = 0.05  # 拖拉日
            elif idx == 1:
                # 第 2 名：前两天冲得快，周中随机拖拉 1 天，周末赶工
                raw_w = [rng.uniform(1.0, 1.7), rng.uniform(1.0, 1.6),
                         rng.uniform(0.7, 1.3), rng.uniform(0.7, 1.3),
                         rng.uniform(0.9, 1.5), rng.uniform(1.1, 1.8), rng.uniform(0.8, 1.4)]
                raw_w[rng.choice([2, 3])] = rng.uniform(0.0, 0.15)  # 拖拉日
                raw_w[rng.choice([4, 5])] *= 1.55  # 赶工日
            else:
                # 其余同学：随机 1-2 个拖拉日 + 1-2 个赶工日
                raw_w = [rng.uniform(0.5, 1.3) for _ in range(7)]
                slack_days = rng.sample(range(5), k=rng.choice([1, 2]))
                for sd in slack_days:
                    raw_w[sd] = rng.uniform(0.0, 0.15)
                crunch_d = rng.choice([3, 4, 5, 6])
                raw_w[crunch_d] = rng.uniform(1.8, 2.8)

            w_sum = sum(raw_w) or 1.0
            deltas = [round(target_mod * (w / w_sum)) for w in raw_w]
            # 把四舍五入尾差补到最大赶工日，保证 7 天和精确等于 target_mod
            diff = target_mod - sum(deltas)
            max_i = max(range(7), key=lambda i: deltas[i])
            deltas[max_i] = max(0, deltas[max_i] + diff)

            all_clear_day = 6 if (idx == 0 and rng.random() < 0.6) else 5
            if not all_clear:
                all_clear_day = -1

            cum_hw = []
            tags = []
            acc = 0
            for d_i, dv in enumerate(deltas):
                acc += dv
                bonus_here = ALL_CLEAR_BONUS if (all_clear and all_clear_day >= 0 and d_i >= all_clear_day) else 0
                cum_hw.append(acc + bonus_here)
                if all_clear and d_i == all_clear_day:
                    tags.append("全清")
                elif dv >= 95:
                    tags.append("赶工")
                elif dv <= 15:
                    tags.append("拖拉")
                else:
                    tags.append("常规")

            lo, hi = bot.get("exam_range", [75, 90])
            if lo > hi:
                lo, hi = hi, lo
            exam_score = round(min(100, max(45, rng.randint(lo, hi) * mult)))
            if idx == 0:
                exam_score = max(88, min(98, exam_score))
            ex_day = int(bot.get("exam_day", 5)) % 7
            ex_hour = float(bot.get("exam_hour", 15.0))
            plans[bid] = {
                "id": bid,
                "name": bot["name"],
                "grade": bot.get("grade", "5年级"),
                "daily_deltas": deltas,
                "cum_hw": cum_hw,
                "daily_tags": tags,
                "all_clear": all_clear,
                "all_clear_day": all_clear_day,
                "exam_day": ex_day,
                "exam_hour": ex_hour,
                "exam_minute": rng.randint(5, 50),
                "exam_score": exam_score,
                "exam_duration": rng.randint(360, 680),
            }
        return {"seed": seed, "difficulty": difficulty, "bots": plans}

    def get_or_create_schedule(self, user: str, week_start: str, cfg: dict) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT plan_json FROM league_week_schedules"
                " WHERE week_start = ? AND user = ?",
                (week_start, user),
            ).fetchone()
        if row:
            try:
                data = json.loads(row["plan_json"])
                if isinstance(data, dict) and data.get("bots"):
                    return data
            except (ValueError, TypeError):
                pass
        sched = self._build_week_schedule(cfg["bots"], week_start, cfg["difficulty"], seed=0)
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO league_week_schedules"
                " (week_start, user, seed, plan_json, created_at) VALUES (?, ?, ?, ?, ?)",
                (week_start, user, 0, json.dumps(sched, ensure_ascii=False),
                 now_cn().isoformat(timespec="seconds")),
            )
        return sched

    def regenerate_schedule(self, user: str, week_start: Optional[str] = None) -> dict:
        """教师手动重新随机生成本周 7 天预置轨迹（含赶工/拖拉随机分布）。"""
        ws = (week_start or monday_of(today_cn()).isoformat())[:10]
        cfg = self.get_settings()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT seed FROM league_week_schedules WHERE week_start = ? AND user = ?",
                (ws, user),
            ).fetchone()
            next_seed = (int(row["seed"]) + 1) if row else 1
        sched = self._build_week_schedule(cfg["bots"], ws, cfg["difficulty"], seed=next_seed)
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO league_week_schedules"
                " (week_start, user, seed, plan_json, created_at) VALUES (?, ?, ?, ?, ?)",
                (ws, user, next_seed, json.dumps(sched, ensure_ascii=False),
                 now_cn().isoformat(timespec="seconds")),
            )
        return sched

    def _save_schedule(self, user: str, week_start: str, sched: dict) -> None:
        seed = int(sched.get("seed") or 0)
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO league_week_schedules"
                " (week_start, user, seed, plan_json, created_at) VALUES (?, ?, ?, ?, ?)",
                (week_start, user, seed, json.dumps(sched, ensure_ascii=False),
                 now_cn().isoformat(timespec="seconds")),
            )

    def _week_daily_reserve(self, plan_store, user: str, week_start: str) -> tuple[int, bool]:
        if plan_store is None:
            return 12, False
        try:
            wv = plan_store.week_view(week_start, user)
            hw = _equal_weight_homework_score(wv, overdue=0)
            return _daily_learning_reserve(hw)
        except Exception:
            return 12, False

    def update_schedule(
        self,
        plan_store,
        user: str,
        bots_patch: list[dict],
        week_start: Optional[str] = None,
    ) -> dict:
        """教师手动修改 7 天预置推进表分数：已过日期锁定不可改，未过日期与周考分可调。"""
        now_dt = now_cn()
        ws = (week_start or monday_of(now_dt.date()).isoformat())[:10]
        locked_days, _ = _schedule_day_bounds(now_dt, ws)
        if locked_days >= 7:
            raise ValueError("历史周已封板，不能修改预置分数")
        if not isinstance(bots_patch, list) or not bots_patch:
            raise ValueError("请提供要修改的同学数据")

        cfg = self.get_settings()
        sched = self.get_or_create_schedule(user, ws, cfg)
        bot_plans = sched.get("bots") or {}
        daily_reserve, _ = self._week_daily_reserve(plan_store, user, ws)

        for item in bots_patch:
            if not isinstance(item, dict):
                continue
            bid = str(item.get("id") or "")
            if bid not in bot_plans:
                continue
            old_plan = bot_plans[bid]
            old_deltas = list(old_plan.get("daily_deltas") or [0] * 7)
            if "daily_deltas" in item and isinstance(item["daily_deltas"], list):
                raw_deltas = item["daily_deltas"]
                if len(raw_deltas) != 7:
                    raise ValueError(f"{old_plan.get('name', bid)} 必须提供 7 天分值")
                new_deltas = []
                for i in range(7):
                    if i < locked_days:
                        # 已过日期严格保持原值，不可改动
                        new_deltas.append(int(old_deltas[i]))
                    else:
                        try:
                            val = int(round(float(raw_deltas[i])))
                        except (TypeError, ValueError):
                            raise ValueError(f"{old_plan.get('name', bid)} 第 {i + 1} 天分值无效")
                        if val < 0:
                            raise ValueError(f"{old_plan.get('name', bid)} 分值不能为负数")
                        new_deltas.append(val)
                if sum(new_deltas) > HOMEWORK_MODULES_MAX:
                    raise ValueError(
                        f"{old_plan.get('name', bid)} 7 天作业模块分合计 {sum(new_deltas)} 超过上限 {HOMEWORK_MODULES_MAX}"
                    )
            else:
                new_deltas = old_deltas

            ex_score = None
            if "exam_score" in item and item["exam_score"] is not None:
                try:
                    ex_score = int(round(float(item["exam_score"])))
                except (TypeError, ValueError):
                    raise ValueError(f"{old_plan.get('name', bid)} 周考分数无效")
                if not (0 <= ex_score <= 100):
                    raise ValueError(f"{old_plan.get('name', bid)} 周考分数需在 0~100 之间")

            bot_plans[bid] = _recompute_bot_plan(
                old_plan,
                new_deltas,
                locked_days=locked_days,
                daily_reserve=daily_reserve,
                exam_score=ex_score,
            )

        sched["bots"] = bot_plans
        self._save_schedule(user, ws, sched)
        return sched

    def sprint_schedule(
        self,
        plan_store,
        user: str,
        bot_ids: Optional[list[str]] = None,
        week_start: Optional[str] = None,
    ) -> dict:
        """一键冲刺提前完成全部周作业：
        - 日期已过（< locked_days）的分数保持不变；
        - 今日（或未来周周一）冲刺完成全部剩余周作业并解锁全清满贯奖；
        - 后续每一天自动为「每日学习内容（微练习等）」预留 daily_reserve 分，周日满 600 分。
        """
        now_dt = now_cn()
        ws = (week_start or monday_of(now_dt.date()).isoformat())[:10]
        locked_days, _ = _schedule_day_bounds(now_dt, ws)
        if locked_days >= 7:
            raise ValueError("历史周已封板，不能冲刺修改")

        cfg = self.get_settings()
        sched = self.get_or_create_schedule(user, ws, cfg)
        bot_plans = sched.get("bots") or {}
        daily_reserve, _ = self._week_daily_reserve(plan_store, user, ws)

        targets = [str(b) for b in (bot_ids or []) if str(b) in bot_plans]
        if not targets:
            targets = [b["id"] for b in cfg["bots"] if b["id"] in bot_plans]

        sprint_day = locked_days
        future_days = 6 - sprint_day

        for bid in targets:
            old_plan = bot_plans[bid]
            old_deltas = list(old_plan.get("daily_deltas") or [0] * 7)
            past_deltas = [int(v) for v in old_deltas[:locked_days]]
            past_sum = sum(past_deltas)
            rem = max(0, HOMEWORK_MODULES_MAX - past_sum)

            if future_days <= 0:
                new_deltas = past_deltas + [rem]
                ac_day = 6
            elif rem >= daily_reserve * future_days:
                fut = [daily_reserve] * future_days
                sprint_delta = rem - daily_reserve * future_days
                new_deltas = past_deltas + [sprint_delta] + fut
                ac_day = sprint_day
            else:
                base, extra = divmod(rem, future_days)
                fut = [base + (1 if j < extra else 0) for j in range(future_days)]
                new_deltas = past_deltas + [0] + fut
                ac_day = sprint_day

            bot_plans[bid] = _recompute_bot_plan(
                old_plan,
                new_deltas,
                locked_days=locked_days,
                daily_reserve=daily_reserve,
                all_clear_day_override=ac_day,
            )

        sched["bots"] = bot_plans
        self._save_schedule(user, ws, sched)
        return sched

    def _simulate_bot_week(
        self, bot: dict, week_start: str, now_dt: datetime,
        wv: dict, difficulty: str, bot_plan: Optional[dict] = None,
        preview_future: bool = False,
    ) -> tuple[dict, list[dict]]:
        """按预置 7 天轨迹派生某虚拟同学截至 now_dt 的得分与动态事件。
        当 ``preview_future=True`` 且为未来周时，按周日收口全周模拟（供教师提前查看与微调下一周）。"""
        rng = _seed_rng(week_start, bot["id"])
        ws_d = date.fromisoformat(week_start)
        cur_monday = monday_of(now_dt.date()).isoformat()
        is_past = week_start < cur_monday
        is_future = week_start > cur_monday
        full_preview = is_past or (is_future and preview_future)

        if not bot_plan:
            bot_plan = self._build_week_schedule([bot], week_start, difficulty)["bots"][bot["id"]]

        deltas = bot_plan["daily_deltas"]
        all_clear_flag = bool(bot_plan.get("all_clear"))
        ac_day = int(bot_plan.get("all_clear_day", -1))

        if full_preview:
            day_idx = 6
            intra = 1.0
        elif now_dt.date() < ws_d:
            day_idx = -1
            intra = 0.0
        else:
            day_idx = min(6, (now_dt.date() - ws_d).days)
            h = now_dt.hour + now_dt.minute / 60.0
            if day_idx < 5:
                if h < 16.5:
                    intra = 0.12 if h >= 7.5 else 0.0
                elif h >= 21.5:
                    intra = 1.0
                else:
                    intra = 0.12 + 0.88 * ((h - 16.5) / 5.0)
            else:
                if h < 9.0:
                    intra = 0.0
                elif h >= 21.0:
                    intra = 1.0
                else:
                    intra = (h - 9.0) / 12.0

        if day_idx < 0:
            module_points = 0
        else:
            prev_sum = sum(deltas[:day_idx])
            today_part = round(deltas[day_idx] * intra)
            module_points = min(HOMEWORK_MODULES_MAX, prev_sum + today_part)

        ac_unlocked = bool(
            all_clear_flag and ac_day >= 0 and (
                full_preview or day_idx > ac_day or (day_idx == ac_day and intra >= 0.85)
            )
        )
        all_clear_bonus = ALL_CLEAR_BONUS if ac_unlocked else 0
        hw_points = module_points + all_clear_bonus

        # 周排位赛（400 分）：只在排定的 exam_day + exam_hour 之后出分
        ex_day = int(bot_plan.get("exam_day", 5))
        ex_hour = float(bot_plan.get("exam_hour", 15.0))
        ex_min = int(bot_plan.get("exam_minute", 20))
        ex_dt = datetime(ws_d.year, ws_d.month, ws_d.day, 0, 0, tzinfo=CN_TZ) + timedelta(
            days=ex_day, hours=ex_hour, minutes=ex_min,
        )
        exam_done = full_preview or now_dt >= ex_dt
        raw_exam = int(bot_plan.get("exam_score", 85))
        exam_score = raw_exam if exam_done else None
        exam_points = (raw_exam * 4) if exam_done else 0
        exam_duration = int(bot_plan.get("exam_duration", 480)) if exam_done else 0

        # 动态流事件（绑定当周真实课表项名称，零录音）
        feed: list[dict] = []
        pool_items = [x.get("text") for x in ((wv or {}).get("week_pool") or []) if x.get("text")]
        if not pool_items:
            pool_items = ["今日微练习", "本周新词背诵", "艾宾浩斯错词复习"]
        if exam_done:
            feed.append({
                "at": ex_dt.strftime("%m-%d %H:%M"),
                "sort_ts": ex_dt.isoformat(),
                "who": bot["name"],
                "avatar": "",
                "is_me": False,
                "text": f"完成本周周考 · {raw_exam} 分（用时 {exam_duration // 60}′{exam_duration % 60:02d}″）",
                "delta": f"+{exam_points}",
            })
        if ac_unlocked:
            ac_dt = datetime(ws_d.year, ws_d.month, ws_d.day, 20, rng.randint(5, 50), tzinfo=CN_TZ) + timedelta(days=ac_day)
            if is_past or now_dt >= ac_dt:
                feed.append({
                    "at": ac_dt.strftime("%m-%d %H:%M"),
                    "sort_ts": ac_dt.isoformat(),
                    "who": bot["name"],
                    "avatar": "",
                    "is_me": False,
                    "text": "本周计划全部清零，解锁全清满贯奖",
                    "delta": f"+{ALL_CLEAR_BONUS}",
                })
        # 取最近 1 个非拖拉日生成动态
        if day_idx >= 0:
            active_days = [i for i in range(day_idx + 1) if deltas[i] >= 25]
            for d_off in active_days[-1:]:
                hr = 18 + rng.randint(0, 3) if d_off < 5 else 10 + rng.randint(0, 9)
                ev_dt = datetime(ws_d.year, ws_d.month, ws_d.day, hr, rng.randint(3, 55), tzinfo=CN_TZ) + timedelta(days=d_off)
                if is_past or ev_dt <= now_dt:
                    item_txt = pool_items[rng.randrange(len(pool_items))]
                    feed.append({
                        "at": ev_dt.strftime("%m-%d %H:%M"),
                        "sort_ts": ev_dt.isoformat(),
                        "who": bot["name"],
                        "avatar": "",
                        "is_me": False,
                        "text": f"完成了 {item_txt}",
                        "delta": f"+{deltas[d_off]}",
                    })

        entry = {
            "id": bot["id"],
            "name": bot["name"],
            "en": bot.get("en", ""),
            "grade": bot.get("grade", "5年级"),
            "avatar": "",
            "is_me": False,
            "hw_points": hw_points,
            "module_points": module_points,
            "all_clear_bonus": all_clear_bonus,
            "all_clear": ac_unlocked,
            "exam_score": exam_score,
            "exam_points": exam_points,
            "exam_duration": exam_duration,
            "total": hw_points + exam_points,
        }
        return entry, feed

    # ---- 周排行榜主接口 ----
