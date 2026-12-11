"""周排行榜（Leaderboard）+ 周排位验收考 + 同课表虚拟同学引擎（fce.db 同库）。

设计原则：
1. 零业务表污染：虚拟同学绝不写入 users.json / recite_* / exam_records / micro_* /
   video_retell，只在本模块的 league_* 独立表和纯函数派生层存在。
2. 同班同课表（Shared Syllabus）：实时读取学生当周 plan_weeks 的模块清单，按模块等权
   分配 520 分（词汇按周达标比例计 1 个模块，不按 1 词 1 分）+ 全清满贯奖 80 分 = 600 分；
   加上周末排位验收考 400 分（满分 100 × 4），周总分 1000 分。
3. 零定时任务拟真推进：按 (week_start, bot_id) 确定性种子 + 北京时间作息曲线
   （工作日 08:00-16:30 上学静默，17:00-21:30 与周末分批推进）实时派生。
4. 历史周榜快照：已结束周（week_start < 本周一）自动生成并持久化到 league_week_snapshots，
   方便师生回翻上周/历史各周排名与战报。
"""
from __future__ import annotations

import hashlib
import json
import random
import sqlite3
from datetime import date, datetime, timedelta
from typing import Optional

from . import dbreg
from .clock import CN_TZ, monday_of, now_cn, today_cn

# 周总分结构：平时作业 600（模块等权 520 + 全清满贯奖 80）+ 周排位赛 400 = 1000
HOMEWORK_MODULES_MAX = 520
ALL_CLEAR_BONUS = 80
EXAM_MAX = 400

DIFFICULTY_MULT = {
    "gentle": 0.88,
    "standard": 1.00,
    "hard": 1.10,
}

DEFAULT_START_WEEK = "2026-11-30"

DEFAULT_BOTS = [
    {
        "id": "bot_lucas",
        "name": "林子轩",
        "en": "Lucas",
        "grade": "6年级",
        "avatar": "",
        "hw_rate": 0.96,
        "all_clear_p": 0.80,
        "exam_range": [88, 96],
        "pace": "steady",
        "exam_day": 5,
        "exam_hour": 10.5,
    },
    {
        "id": "bot_chloe",
        "name": "陈诺",
        "en": "Chloe",
        "grade": "6年级",
        "avatar": "",
        "hw_rate": 0.89,
        "all_clear_p": 0.55,
        "exam_range": [84, 92],
        "pace": "vocab_fast",
        "exam_day": 5,
        "exam_hour": 19.5,
    },
    {
        "id": "bot_ethan",
        "name": "周一航",
        "en": "Ethan",
        "grade": "5年级",
        "avatar": "",
        "hw_rate": 0.84,
        "all_clear_p": 0.40,
        "exam_range": [86, 95],
        "pace": "grammar_strong",
        "exam_day": 6,
        "exam_hour": 15.0,
    },
    {
        "id": "bot_mia",
        "name": "许知夏",
        "en": "Mia",
        "grade": "5年级",
        "avatar": "",
        "hw_rate": 0.72,
        "all_clear_p": 0.25,
        "exam_range": [76, 86],
        "pace": "weekend_rush",
        "exam_day": 6,
        "exam_hour": 18.5,
    },
    {
        "id": "bot_leo",
        "name": "陆宇辰",
        "en": "Leo",
        "grade": "5年级",
        "avatar": "",
        "hw_rate": 0.68,
        "all_clear_p": 0.12,
        "exam_range": [68, 80],
        "pace": "catching_up",
        "exam_day": 6,
        "exam_hour": 20.5,
    },
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS league_config (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS league_exam_attempts (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user           TEXT NOT NULL,
    week_start     TEXT NOT NULL,
    questions_json TEXT NOT NULL DEFAULT '[]',
    answers_json   TEXT NOT NULL DEFAULT '{}',
    score          INTEGER,
    correct_n      INTEGER DEFAULT 0,
    total_n        INTEGER DEFAULT 0,
    duration_sec   INTEGER DEFAULT 0,
    started_at     TEXT,
    submitted_at   TEXT,
    UNIQUE(user, week_start)
);
CREATE TABLE IF NOT EXISTS league_week_snapshots (
    week_start   TEXT NOT NULL,
    user         TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    finalized_at TEXT NOT NULL,
    PRIMARY KEY(week_start, user)
);
CREATE TABLE IF NOT EXISTS league_week_schedules (
    week_start   TEXT NOT NULL,
    user         TEXT NOT NULL,
    seed         INTEGER NOT NULL DEFAULT 0,
    plan_json    TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    PRIMARY KEY(week_start, user)
);
"""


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


class LeagueStore:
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

    def _get_exam_attempt(self, user: str, week_start: str) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM league_exam_attempts WHERE user = ? AND week_start = ?",
                (user, week_start),
            ).fetchone()
        if not row:
            return None
        return {
            "id": row["id"],
            "user": row["user"],
            "week_start": row["week_start"],
            "questions": json.loads(row["questions_json"] or "[]"),
            "answers": json.loads(row["answers_json"] or "{}"),
            "score": row["score"],
            "correct_n": row["correct_n"] or 0,
            "total_n": row["total_n"] or 0,
            "duration_sec": row["duration_sec"] or 0,
            "started_at": row["started_at"],
            "submitted_at": row["submitted_at"],
        }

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

    def preview_exam(self, user: str, week_start: Optional[str] = None) -> dict:
        """教师预览本周在线周考题目（20 题含答案与解析，不改变学生作答状态）。"""
        now_dt = now_cn()
        ws = (week_start or monday_of(now_dt.date()).isoformat())[:10]
        existing = self._get_exam_attempt(user, ws)
        qs = (existing["questions"] if (existing and existing.get("questions"))
              else self._build_exam_questions(user, ws, count=20))
        return {
            "week_start": ws,
            "user": user,
            "mode": "online",
            "time_limit_sec": 720,
            "total_n": len(qs),
            "submitted": bool(existing and existing.get("submitted_at")),
            "score": existing["score"] if (existing and existing.get("submitted_at")) else None,
            "questions": qs,
        }

    # ---- 周排位验收考（零人工备题：自动抽词库 + micro 题库） ----

    def _build_exam_questions(self, user: str, week_start: str, count: int = 20) -> list[dict]:
        """从现有词汇表（本周新词/错词本）+ micro_question（phrasal/idiom/wrong/grammar）
        自动组装 20 道纯客观/拼写题。"""
        rng = _seed_rng("exam_v1", week_start, user)
        questions: list[dict] = []
        qid = 1

        # 1) 词汇题（最多 10 题）：优先抽该生在周期错词 + 最近掌握新词
        vocab_words: list[dict] = []
        try:
            with self._connect() as fc:
                rr_words = [
                    r["word"] for r in fc.execute(
                        "SELECT word FROM recite_review WHERE user = ? AND conquered_at IS NULL"
                        " ORDER BY wrong_count DESC LIMIT 30", (user,),
                    ).fetchall()
                ]
                recent_words = [
                    r["word"] for r in fc.execute(
                        "SELECT word FROM recite_word_progress WHERE user = ?"
                        " ORDER BY last_seen DESC LIMIT 40", (user,),
                    ).fetchall()
                ]
            cand_words = list(dict.fromkeys(rr_words + recent_words))
            with dbreg.connect(self.grammar_db_path, readonly=True) as gc:
                gc.row_factory = sqlite3.Row
                all_pool = gc.execute(
                    "SELECT word, gloss FROM vocab_word"
                    " WHERE gloss IS NOT NULL AND gloss != '' AND level <= 2"
                    " ORDER BY word LIMIT 400"
                ).fetchall()
                all_glosses = [r["gloss"] for r in all_pool if r["gloss"]]
                if cand_words:
                    marks = ",".join("?" * len(cand_words))
                    rows = gc.execute(
                        f"SELECT word, gloss FROM vocab_word WHERE lower(word) IN ({marks})"
                        " AND gloss IS NOT NULL AND gloss != ''",
                        [w.lower() for w in cand_words],
                    ).fetchall()
                    vocab_words = [{"word": r["word"], "gloss": r["gloss"]} for r in rows]
                if len(vocab_words) < 10:
                    extra = [{"word": r["word"], "gloss": r["gloss"]} for r in all_pool]
                    rng.shuffle(extra)
                    have = {x["word"].lower() for x in vocab_words}
                    for x in extra:
                        if x["word"].lower() not in have:
                            vocab_words.append(x)
                            have.add(x["word"].lower())
                        if len(vocab_words) >= 12:
                            break
            rng.shuffle(vocab_words)
            for idx, item in enumerate(vocab_words[:10]):
                w = item["word"]
                g = item["gloss"]
                if idx < 5:
                    # 选释义（四选一）
                    distractors = [x for x in all_glosses if x != g]
                    rng.shuffle(distractors)
                    opts = [g] + distractors[:3]
                    rng.shuffle(opts)
                    ans_letter = "ABCD"[opts.index(g)]
                    questions.append({
                        "id": f"v{qid}",
                        "kind": "vocab_mc",
                        "tag": "词汇辨析",
                        "word": w,
                        "stem": f"选出单词「{w}」最准确的中文释义：",
                        "options": [f"{'ABCD'[i]}. {o}" for i, o in enumerate(opts)],
                        "answer": ans_letter,
                        "explain": f"{w}：{g}",
                    })
                else:
                    # 首字母拼写（防背词翻面自评假掌握）
                    hint = w[0] + "_" * max(1, len(w) - 1)
                    questions.append({
                        "id": f"v{qid}",
                        "kind": "vocab_spell",
                        "tag": "词汇拼写",
                        "word": w,
                        "stem": f"根据中文释义拼写单词：{g}（首字母提示：{hint}，共 {len(w)} 字母）",
                        "options": [],
                        "answer": w.lower(),
                        "explain": f"正确拼写：{w}（{g}）",
                    })
                qid += 1
        except Exception:
            pass

        # 2) 语法 / FCE 短语与错题（凑满 count 题，来自 micro_question）
        need = max(0, count - len(questions))
        if need > 0:
            try:
                with self._connect() as fc:
                    mrows = fc.execute(
                        "SELECT id, category, stem, options_json, answer, explain"
                        " FROM micro_question WHERE status = 'published'"
                        " ORDER BY CASE category WHEN 'wrong' THEN 0 WHEN 'grammar' THEN 1"
                        " WHEN 'tense' THEN 2 WHEN 'phrasal' THEN 3 ELSE 4 END, id"
                    ).fetchall()
                m_list = list(mrows)
                rng.shuffle(m_list)
                cat_cn = {
                    "wrong": "错题回测", "grammar": "语法选择", "tense": "时态专练",
                    "phrasal": "FCE 动词短语", "idiom": "FCE 固定搭配",
                }
                for r in m_list[:need]:
                    opts = json.loads(r["options_json"] or "[]")
                    if len(opts) < 2:
                        continue
                    questions.append({
                        "id": f"m{r['id']}",
                        "kind": "grammar_mc",
                        "tag": cat_cn.get(r["category"], "语法测验"),
                        "stem": r["stem"],
                        "options": opts,
                        "answer": str(r["answer"] or "").strip().upper(),
                        "explain": r["explain"] or "",
                    })
            except Exception:
                pass

        return questions

    def start_exam(self, user: str, week_start: Optional[str] = None) -> dict:
        """获取或创建本周排位赛试卷（不含答案，已交卷则返回含解析复盘）。"""
        now_dt = now_cn()
        ws = (week_start or monday_of(now_dt.date()).isoformat())[:10]
        cfg = self.get_settings()
        win = _exam_window_status(now_dt, ws, force_open=bool(cfg.get("exam_open_override")))
        existing = self._get_exam_attempt(user, ws)
        if existing and existing.get("submitted_at"):
            return {
                "week_start": ws,
                "submitted": True,
                "score": existing["score"],
                "correct_n": existing["correct_n"],
                "total_n": existing["total_n"],
                "duration_sec": existing["duration_sec"],
                "answers": existing["answers"],
                "questions": existing["questions"],
            }
        if not win["can_start"]:
            raise ValueError(win["hint"] or "当前不在排位赛开放时间内")
        if existing and existing.get("questions"):
            qs = existing["questions"]
        else:
            qs = self._build_exam_questions(user, ws, count=20)
            if not qs:
                raise ValueError("题库暂无可用题目，请先导入词库或微练习题")
            with self._connect() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO league_exam_attempts"
                    " (user, week_start, questions_json, started_at, total_n)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (user, ws, json.dumps(qs, ensure_ascii=False),
                     now_dt.isoformat(timespec="seconds"), len(qs)),
                )
        public_qs = [
            {k: v for k, v in q.items() if k not in ("answer", "explain")}
            for q in qs
        ]
        return {
            "week_start": ws,
            "submitted": False,
            "time_limit_sec": 720,
            "total_n": len(public_qs),
            "questions": public_qs,
        }

    def submit_exam(self, user: str, answers: dict, duration_sec: int = 0,
                    week_start: Optional[str] = None,
                    recite_store=None) -> dict:
        """提交本周排位赛：自动判分，错词回流艾宾浩斯，锁定首考周榜成绩。"""
        now_dt = now_cn()
        ws = (week_start or monday_of(now_dt.date()).isoformat())[:10]
        attempt = self._get_exam_attempt(user, ws)
        if not attempt or not attempt.get("questions"):
            raise ValueError("未找到本周排位赛记录，请先点击开考")
        if attempt.get("submitted_at"):
            raise ValueError("本周排位赛已交卷（仅首考计入排行榜）")

        qs = attempt["questions"]
        ans_map = answers if isinstance(answers, dict) else {}
        correct_n = 0
        wrong_words: list[str] = []
        review_rows = []
        for q in qs:
            qid = str(q["id"])
            raw = str(ans_map.get(qid, "") or "").strip()
            expected = str(q.get("answer", "")).strip()
            if q.get("kind") == "vocab_spell":
                ok = raw.lower() == expected.lower()
            else:
                ok = raw[:1].upper() == expected[:1].upper() and bool(raw)
            if ok:
                correct_n += 1
            elif q.get("word"):
                wrong_words.append(str(q["word"]).lower())
            review_rows.append({
                **q,
                "user_answer": raw,
                "correct": ok,
            })

        total_n = max(1, len(qs))
        score = round(100 * correct_n / total_n)
        dur = max(1, min(3600, int(duration_sec or 0)))
        with self._connect() as conn:
            conn.execute(
                "UPDATE league_exam_attempts"
                " SET answers_json=?, score=?, correct_n=?, total_n=?,"
                " duration_sec=?, submitted_at=?"
                " WHERE user=? AND week_start=?",
                (json.dumps(ans_map, ensure_ascii=False), score, correct_n,
                 len(qs), dur, now_dt.isoformat(timespec="seconds"), user, ws),
            )

        recycled = 0
        if wrong_words and recite_store is not None:
            try:
                recycled = recite_store.enter_review(user, wrong_words)
            except Exception:
                recycled = 0

        return {
            "week_start": ws,
            "score": score,
            "exam_points": score * 4,
            "correct_n": correct_n,
            "total_n": len(qs),
            "duration_sec": dur,
            "recycled_words": recycled,
            "questions": review_rows,
        }
