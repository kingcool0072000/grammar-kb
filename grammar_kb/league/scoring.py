"""周排行榜计分、时间窗口与 7 天预置轨迹纯函数工具。"""
from __future__ import annotations

import hashlib
import random
from datetime import date, datetime, timedelta
from typing import Optional

from ..clock import CN_TZ, monday_of
from .constants import ALL_CLEAR_BONUS, HOMEWORK_MODULES_MAX


def _seed_rng(*parts) -> random.Random:
    raw = "|".join(str(p) for p in parts).encode("utf-8")
    digest = hashlib.sha256(raw).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def _week_end_iso(week_start: str) -> str:
    return (date.fromisoformat(week_start) + timedelta(days=6)).isoformat()


def _schedule_day_bounds(now_dt: datetime, week_start: str) -> tuple[int, int]:
    """返回 (locked_days, today_idx)：
    - locked_days: 0..7，下标 < locked_days 的日期已过，锁定不可修改
    - today_idx: 当周 0..6，未来周 -1，历史周 7
    """
    cur_monday = monday_of(now_dt.date()).isoformat()
    if week_start < cur_monday:
        return 7, 7
    if week_start > cur_monday:
        return 0, -1
    ws_d = date.fromisoformat(week_start)
    today_idx = max(0, min(6, (now_dt.date() - ws_d).days))
    return today_idx, today_idx


def _daily_learning_reserve(hw: dict) -> tuple[int, bool]:
    """计算每天为「每日学习内容（如微练习每日打卡）」预留的作业模块分值。
    返回 (daily_reserve, has_daily_module)。
    """
    modules = (hw or {}).get("modules") or []
    total_mods = int((hw or {}).get("total_modules") or len(modules) or 0)
    has_daily = any("微练习" in str(m.get("name") or "") for m in modules)
    if total_mods > 0:
        per_mod = HOMEWORK_MODULES_MAX / total_mods
        reserve = max(5, round(per_mod / 7))
    else:
        reserve = 12
    return reserve, has_daily


def _recompute_bot_plan(
    old_plan: dict,
    new_deltas: list[int],
    locked_days: int,
    daily_reserve: int,
    all_clear_day_override: Optional[int] = None,
    exam_score: Optional[int] = None,
) -> dict:
    """按新的 7 天增量重算 cum_hw、all_clear、daily_tags，已过日期标签保持原样。"""
    plan = dict(old_plan)
    deltas = [max(0, int(v)) for v in new_deltas[:7]]
    while len(deltas) < 7:
        deltas.append(0)
    total_mod = sum(deltas)
    all_clear = total_mod == HOMEWORK_MODULES_MAX

    if not all_clear:
        ac_day = -1
    elif all_clear_day_override is not None and locked_days <= all_clear_day_override <= 6:
        ac_day = int(all_clear_day_override)
    elif old_plan.get("all_clear") and 0 <= int(old_plan.get("all_clear_day", -1)) < locked_days:
        ac_day = int(old_plan["all_clear_day"])
    else:
        # 若末尾连续几天都只是每日学习留量（<= daily_reserve），则全清日落在前面的冲刺收口日
        k = 6
        while k > locked_days and 0 < deltas[k] <= daily_reserve:
            k -= 1
        if k < 6 and deltas[k] > daily_reserve:
            ac_day = k
        else:
            nz = [i for i in range(locked_days, 7) if deltas[i] > 0]
            ac_day = nz[-1] if nz else 6

    old_tags = list(old_plan.get("daily_tags") or ["常规"] * 7)
    cum_hw: list[int] = []
    tags: list[str] = []
    acc = 0
    for d_i, dv in enumerate(deltas):
        acc += dv
        bonus_here = ALL_CLEAR_BONUS if (all_clear and ac_day >= 0 and d_i >= ac_day) else 0
        cum_hw.append(acc + bonus_here)
        if d_i < locked_days:
            tags.append(old_tags[d_i] if d_i < len(old_tags) else "常规")
        elif all_clear and d_i == ac_day:
            tags.append("全清")
        elif all_clear and ac_day >= 0 and d_i > ac_day and 0 < dv <= daily_reserve:
            tags.append("每日")
        elif dv >= 95:
            tags.append("赶工")
        elif dv <= 15:
            tags.append("拖拉")
        else:
            tags.append("常规")

    plan["daily_deltas"] = deltas
    plan["cum_hw"] = cum_hw
    plan["daily_tags"] = tags
    plan["all_clear"] = all_clear
    plan["all_clear_day"] = ac_day
    if exam_score is not None:
        plan["exam_score"] = max(0, min(100, int(exam_score)))
    return plan


def _day_progress_ratio(now_dt: datetime, week_start: str, pace: str) -> float:
    """按北京时间计算截至当前时刻，一周内「已过去的有效学习进度比例」(0.0~1.0)。

    周一~周五白天 (08:00-16:30) 上学时段几乎不推进，17:00-21:30 放学后推进；
    周六/周日全天按 09:00-21:00 推进。已结束周恒返回 1.0，未来周返回 0.0。
    """
    ws = date.fromisoformat(week_start)
    we = ws + timedelta(days=6)
    cur_d = now_dt.date()
    if cur_d > we:
        return 1.0
    if cur_d < ws:
        return 0.0

    # 每天权重按人设略有不同，总和为 1.0
    if pace == "weekend_rush":
        weights = [0.06, 0.07, 0.07, 0.08, 0.12, 0.30, 0.30]
    elif pace == "vocab_fast":
        weights = [0.15, 0.15, 0.14, 0.14, 0.14, 0.15, 0.13]
    elif pace == "grammar_strong":
        weights = [0.10, 0.12, 0.12, 0.13, 0.15, 0.20, 0.18]
    elif pace == "catching_up":
        weights = [0.08, 0.10, 0.11, 0.12, 0.14, 0.23, 0.22]
    else:  # steady
        weights = [0.13, 0.14, 0.14, 0.14, 0.15, 0.16, 0.14]

    day_idx = (cur_d - ws).days  # 0..6
    done = sum(weights[:day_idx])
    h = now_dt.hour + now_dt.minute / 60.0
    if day_idx < 5:
        # 工作日：16:30 前几乎静默，17:00-21:30 线性释放当日进度
        if h < 16.5:
            intra = 0.05 if h >= 7.5 else 0.0
        elif h >= 21.5:
            intra = 1.0
        else:
            intra = 0.05 + 0.95 * ((h - 16.5) / 5.0)
    else:
        # 周末：09:00-21:00 线性释放
        if h < 9.0:
            intra = 0.0
        elif h >= 21.0:
            intra = 1.0
        else:
            intra = (h - 9.0) / 12.0
    return min(1.0, max(0.0, done + weights[day_idx] * intra))


def _exam_window_status(now_dt: datetime, week_start: str, force_open: bool = False) -> dict:
    """判断周排位赛开放状态：周五 18:00 ～ 周日 22:00（北京时间）。"""
    ws = date.fromisoformat(week_start)
    we = ws + timedelta(days=6)
    open_dt = datetime(ws.year, ws.month, ws.day, 18, 0, tzinfo=CN_TZ) + timedelta(days=4)
    close_dt = datetime(we.year, we.month, we.day, 22, 0, tzinfo=CN_TZ)
    cur_monday = monday_of(now_dt.date()).isoformat()

    if week_start < cur_monday:
        return {
            "status": "closed",
            "can_start": False,
            "open_at": open_dt.strftime("%Y-%m-%d %H:%M"),
            "close_at": close_dt.strftime("%Y-%m-%d %H:%M"),
            "hint": "本周已结算封板",
        }
    if force_open and week_start == cur_monday:
        return {
            "status": "open",
            "can_start": True,
            "open_at": open_dt.strftime("%Y-%m-%d %H:%M"),
            "close_at": close_dt.strftime("%Y-%m-%d %H:%M"),
            "hint": "教师已提前开放本周排位赛",
        }
    if now_dt < open_dt:
        days_left = max(0, (open_dt.date() - now_dt.date()).days)
        return {
            "status": "upcoming",
            "can_start": False,
            "open_at": open_dt.strftime("%Y-%m-%d %H:%M"),
            "close_at": close_dt.strftime("%Y-%m-%d %H:%M"),
            "hint": f"周五 18:00 开考（还有 {days_left} 天）" if days_left else "今晚 18:00 开考",
        }
    if now_dt <= close_dt:
        return {
            "status": "open",
            "can_start": True,
            "open_at": open_dt.strftime("%Y-%m-%d %H:%M"),
            "close_at": close_dt.strftime("%Y-%m-%d %H:%M"),
            "hint": "周排位赛进行中（周日 22:00 截止）",
        }
    return {
        "status": "closed",
        "can_start": False,
        "open_at": open_dt.strftime("%Y-%m-%d %H:%M"),
        "close_at": close_dt.strftime("%Y-%m-%d %H:%M"),
        "hint": "本周排位赛已截止",
    }


def _equal_weight_homework_score(wv: dict, overdue: int = 0) -> dict:
    """按周计划模块等权计分（520）+ 全清满贯奖（80）= 600。

    彻底告别「1 个单词 = 1 分」：无论词汇目标 140 词还是语法 1 讲，
    在当周排出的 N 个模块里各占 520/N 分，按各自完成比例计分。
    """
    gp = (wv or {}).get("goal_progress") or {}
    dims = [d for d in (gp.get("dims") or []) if (d.get("total") or 0) > 0]
    pool = (wv or {}).get("week_pool") or []

    if not dims:
        return {
            "hw_points": 0,
            "module_points": 0,
            "all_clear_bonus": 0,
            "all_clear": False,
            "done_modules": 0,
            "total_modules": 0,
            "remaining_pool": [],
            "modules": [],
        }

    per_mod = HOMEWORK_MODULES_MAX / len(dims)
    modules_out = []
    mod_pts_sum = 0.0
    done_modules = 0
    for d in dims:
        tot = float(d.get("total") or 1)
        done = float(d.get("done") or 0)
        ratio = min(1.0, max(0.0, done / tot))
        pts = round(per_mod * ratio)
        mod_pts_sum += per_mod * ratio
        if ratio >= 0.999:
            done_modules += 1
        modules_out.append({
            "icon": d.get("icon") or "•",
            "name": d.get("name") or "",
            "done": d.get("done"),
            "total": d.get("total"),
            "pct": round(ratio * 100),
            "points": pts,
            "max_points": round(per_mod),
        })

    module_points = min(HOMEWORK_MODULES_MAX, round(mod_pts_sum))
    remaining_pool = [
        {"key": x.get("key"), "text": x.get("text"), "type": x.get("type")}
        for x in pool if not x.get("done")
    ]
    all_clear = bool(pool) and len(remaining_pool) == 0 and overdue == 0
    bonus = ALL_CLEAR_BONUS if all_clear else 0
    return {
        "hw_points": module_points + bonus,
        "module_points": module_points,
        "all_clear_bonus": bonus,
        "all_clear": all_clear,
        "done_modules": done_modules,
        "total_modules": len(dims),
        "remaining_pool": remaining_pool,
        "modules": modules_out,
    }


def _equal_weight_total_goal(gp: dict) -> dict:
    """总目标按模块等权进度（修掉泛读 9 万词淹没语法/FCE 分母的问题）。"""
    dims = [d for d in (gp or {}).get("dims") or [] if (d.get("total") or 0) > 0]
    if not dims:
        return {"percent": 0, "dims": [], "deadline": (gp or {}).get("deadline")}
    ratios = []
    out_dims = []
    for d in dims:
        tot = float(d["total"])
        done = float(d.get("done") or 0)
        r = min(1.0, max(0.0, done / tot))
        ratios.append(r)
        out_dims.append({
            "icon": d.get("icon") or "•",
            "name": d.get("name") or "",
            "done": d.get("done"),
            "total": d.get("total"),
            "pct": round(r * 100),
        })
    return {
        "percent": round(sum(ratios) / len(ratios) * 100),
        "dims": out_dims,
        "deadline": (gp or {}).get("deadline"),
    }


