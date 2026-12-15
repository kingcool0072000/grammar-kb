"""今日闭环聚合（v3.0.0 设计 §2.1）：纯派生，不落库。

四格口径：
- 背词拆成两格，不能互相代替：``review`` 看到期+逾期是否清完
  （``clear`` 仍是这一格，历史日按 recite_review 的 next_review 回看）；
  ``new_words`` 看「背词 n 词」是否按新掌握达标，周一到周日都摊。
  今天不排新词时 new_words.done 为真，不拿复习清零冒充新词完成。
  连击里的背词格 = 复习清完 且 新词格达标。
- 微练习：本周计划开着时，周一到周日都要打卡；没开时不挡连击；
- 泛读：当日有效泛读词数 vs week_daily_tasks 泛读行当日摊派（books.py
  「今日 +N 词」同一公式）；拿不到目标（没配书/全部已达成）时
  target_words=None，ok=当日有有效泛读会话（或已全部达成）；
- 提升档：当日课程表派生出的 boost 行（week_daily_tasks 同一来源），
  非提升日=None，完成与否走 plan/boost.day_done。

streak（连续全绿天数）从查询日往前回溯，复习清完且新词达标 + micro done +
reading ok 三项（boost 不计入），全部用历史信号重算、无落库；历史日的
泛读额度无法精确回放（目标词数随当前读位漂移），回看口径=当日有有效
泛读会话。回溯上限 60 天。
"""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from .. import dbreg
from ..clock import cn_dt, monday_of, today_cn
from . import boost as plan_boost


def _default_store():
    from .store import PlanStore
    return PlanStore()


def _default_recite():
    from ..recite import ReciteStore
    return ReciteStore(dbreg.fce_db_path())


def _default_micro():
    from ..micro import MicroStore
    return MicroStore(dbreg.fce_db_path())


# 回溯上限（天）：连击最多往回查 60 天
STREAK_MAX_DAYS = 60


def loop_status(user: str, day: str, *, store=None, recite=None,
                micro=None) -> dict:
    """某生某北京日的闭环状态（字段契约见模块 docstring / 设计 §2.1）。

    ``store/recite/micro``：调用方已有的三个 store（my-week 端点传入，
    避免按默认路径重开库）；缺省自建默认实例。结果每次现算，不做跨请求缓存。
    """
    user = (user or "").strip()[:60]
    d = date.fromisoformat(str(day)[:10])
    day_iso = d.isoformat()
    ws = monday_of(d).isoformat()
    nxt = (d + timedelta(days=1)).isoformat()
    store = store or _default_store()
    recite = recite or _default_recite()
    micro = micro or _default_micro()

    # ---- 背词：今天用 review_summary 口径，历史日同口径直算 ----
    if day_iso == today_cn().isoformat():
        rs = recite.review_summary(user)
        due = int(rs.get("due_today") or 0)
        overdue = int(rs.get("overdue") or 0)
        daily_cap = int(rs.get("daily_review_cap") or 0)
        reviewed_today = int(rs.get("reviewed_today") or 0)
        today_remaining = int(rs.get("today_review_remaining") or 0)
        deferred = int(rs.get("deferred_count") or 0)
        review_clear = bool(rs.get("today_review_done"))
    else:
        due, overdue = _recite_counts(recite, user, day_iso)
        daily_cap = 0
        reviewed_today = 0
        today_remaining = due + overdue
        deferred = 0
        review_clear = due + overdue == 0
    new_words = _new_word_day(store, user, day_iso)

    # ---- 微练习：计划开着则七天都是打卡日 ----
    st = micro.day_status(user, day_iso)
    micro_done = bool(st.get("done"))
    micro_slot = _micro_on(store, user, d)

    # ---- 泛读：当日词数 vs 当日摊派额度 ----
    words, has_reading = _day_readings(store, user, day_iso, nxt)
    target, quota_applies, week_tasks = _reading_target(
        store, user, ws, day_iso)
    if not quota_applies:
        reading_ok = has_reading  # 拿不到目标：有有效泛读会话即算
    elif target is None:
        reading_ok = True         # 各书目标都已达成：无额度可摊
    else:
        reading_ok = words >= target

    # ---- 提升档：本周任务哪天都能做（课表上的提升日只是建议）----
    derived = store.week_daily_tasks(ws, for_date=day_iso, user=user)
    boost_out: dict | None = None
    boost_rows = [r for r in derived if r.get("type") == "boost"]
    if boost_rows:
        refs = [str((r.get("boost") or {}).get("item_ref") or "")
                for r in boost_rows]
        refs = [x for x in refs if x]
        label = str(boost_rows[0].get("text") or "⭐ 提升任务")
        configured = bool((boost_rows[0].get("boost") or {}).get("configured", True))
        if not refs:
            boost_out = {"scheduled": True, "done": True, "label": label,
                         "configured": False}
        else:
            done, state = _boost_week_state(user, ws, refs)
            boost_out = {
                "scheduled": True, "done": done, "state": state,
                "passed": state == "passed", "label": label,
                "configured": configured,
            }
    else:
        # 非建议日也要能做：本周（以及更早未过关的）提升项从 today_items 来。
        items = plan_boost.today_items(user, day_iso) or []
        refs = [r for r in (plan_boost.item_ref_of(it) for it in items
                            if isinstance(it, dict)) if r]
        if refs:
            done, state = _boost_week_state(user, ws, refs)
            boost_out = {
                "scheduled": True, "done": done, "state": state,
                "passed": state == "passed",
                "label": "⭐ 提升任务",
                "configured": True,
            }

    # ---- 连击：从今天往前回溯连续全绿天数（boost 不计入）----
    # 复习清了不等于今天的新词也做完。两格都达标，连击才把背词算绿。
    # 这周没开微练习：缺卡不打断连击。开了则周一到周日没打都打断。
    streak_micro = micro_done or not micro_slot
    streak = _streak(store, recite, micro, user, d,
                     today_green=(review_clear and new_words["done"]
                                  and streak_micro and reading_ok))

    return {
        "recite": {
            "clear": review_clear, "due": due, "overdue": overdue,
            "daily_cap": daily_cap, "reviewed_today": reviewed_today,
            "today_remaining": today_remaining, "deferred": deferred,
            "new_words": new_words,
        },
        "micro": {
            "done": micro_done,
            "answered": int(st.get("n") or 0),
            "total": int(st.get("total") or 0) or (3 if micro_slot else 0),
            "slot": micro_slot,
            "status": ("done" if micro_done else "open") if micro_slot else (
                "done" if micro_done else "off"),
        },
        "reading": {"ok": reading_ok, "today_words": words,
                    "target_words": target},
        "boost": boost_out,
        "streak": streak,
        "next_queue": {
            "recite_words": _recite_due_count(recite, user, nxt),
            "micro_questions": _micro_wrong_open(micro, user, day_iso),
        },
    }


def _boost_week_state(user: str, week_start: str,
                      refs: list[str]) -> tuple[bool, str]:
    """本周周一及之后的提升档状态。done=都交过（含待批、低分）；过关看 passed。"""
    week_end = (date.fromisoformat(week_start) + timedelta(days=7)).isoformat()
    smap = plan_boost.pass_state_map(user, week_start, week_end)
    states = [(smap.get(r) or {}).get("state", "todo") for r in refs]
    if states and all(s == "passed" for s in states):
        state = "passed"
    elif "graded_low" in states:
        state = "graded_low"
    elif "pending" in states:
        state = "pending"
    else:
        state = "todo"
    done = bool(refs) and all(
        s in ("passed", "pending", "graded_low") for s in states)
    return done, state


# ---- 背词（recite_review 直算；与 review_summary 同一「在周期」口径） ----

def _recite_counts(recite, user: str, day_iso: str) -> tuple[int, int]:
    """历史日的 (due, overdue)：conquered_at 为空且 next_review 与日比。"""
    try:
        with recite._connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(next_review = ?), 0) due,"
                " COALESCE(SUM(next_review < ?), 0) overdue"
                " FROM recite_review"
                " WHERE user = ? AND conquered_at IS NULL"
                " AND next_review IS NOT NULL AND next_review <= ?",
                (day_iso, day_iso, user, day_iso),
            ).fetchone()
            return int(row["due"] or 0), int(row["overdue"] or 0)
    except sqlite3.Error:
        return 0, 0


def _recite_due_count(recite, user: str, day_iso: str) -> int:
    """next_review=该日（明天）的未攻克词数（明日回炉）。"""
    try:
        with recite._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) n FROM recite_review"
                " WHERE user = ? AND conquered_at IS NULL AND next_review = ?",
                (user, day_iso),
            ).fetchone()
            return int(row["n"] or 0)
    except sqlite3.Error:
        return 0


# ---- 微练习 ----

def _micro_wrong_open(micro, user: str, day: str) -> int:
    """明日回炉题数（与 micro._pick_daily 优先级①同一集合，见
    micro.wrong_open_qids：category=wrong ∪ 近 3 天答错未翻正）。"""
    try:
        return len(micro.wrong_open_qids(user, day))
    except Exception:
        return 0


def _micro_done_days(micro, user: str, lo: str, hi: str) -> set[str]:
    """[lo, hi] 内 micro_daily 整组做完（done=1）的北京日。"""
    try:
        with micro._connect() as conn:
            rows = conn.execute(
                "SELECT date FROM micro_daily"
                " WHERE user = ? AND done = 1 AND date >= ? AND date <= ?",
                (user, lo, hi),
            ).fetchall()
            return {r[0] for r in rows}
    except sqlite3.Error:
        return set()


# ---- 泛读 ----

_FOCUS_COLS = (
    "module, book_title, book_id, active_sec, lookups, plays,"
    " scroll_count, chapter_navs, percent_start, percent_end,"
    " percent_track, created_at"
)


def _day_readings(store, user: str, day_iso: str,
                  nxt: str) -> tuple[int, bool]:
    """当日有效泛读 (词数合计, 是否有有效会话)——_reading_day_detail 同口径
    （章区间+轨迹几何，剔僵尸会话）。"""
    try:
        with store._connect() as conn:
            rows = conn.execute(
                f"SELECT {_FOCUS_COLS}, {cn_dt('created_at')} AS d"
                " FROM focus_sessions"
                " WHERE user = ? AND module = 'library'"
                f" AND {cn_dt('created_at')} >= ?"
                f" AND {cn_dt('created_at')} < ?",
                (user, f"{day_iso} 00:00:00", f"{nxt} 00:00:00"),
            ).fetchall()
    except sqlite3.Error:
        return 0, False
    detail = store._reading_day_detail(rows)
    return sum(int(x.get("words") or 0) for x in detail), bool(detail)


def _reading_target(store, user: str, ws: str,
                    day_iso: str) -> tuple[int | None, bool, dict]:
    """泛读当日摊派额度（books.py「今日 +N 词」同一公式）。

    返回 (target_words, quota_applies, week_tasks)：
    - 配了书且至少一本还有剩余 → (各书当日额度之和, True, tasks)
    - 配了书且全部已达成 → (None, True, tasks)
    - 没配书 / 都匹配不到 → (None, False, tasks)
    """
    from .util import add_days
    days_left = max(1, (date.fromisoformat(add_days(ws, 6))
                        - date.fromisoformat(day_iso)).days + 1)
    week = store._get_week(ws, user)
    t = week.get("tasks") or {}
    pending = 0
    any_book = False
    all_reached = True
    for book_key, goal_val in (t.get("reading") or {}).items():
        row = store._match_book(book_key, user)
        if not row:
            continue
        any_book = True
        if isinstance(goal_val, list):
            goal_words = store._chapters_words_sum({str(row["id"]): goal_val})
            done_w = store._read_words_in_chapters(user, row["id"], goal_val)
            if goal_words > 0 and done_w >= goal_words:
                continue  # 该书已读完
            all_reached = False
            pending += max(1, round(max(0, goal_words - done_w) / days_left))
        else:
            goal_pct = float(goal_val or 100)
            stt = store._book_reading_state(row["id"], goal_pct, user)
            if not stt:
                continue
            if stt["percent"] >= (stt.get("goal_percent") or goal_pct) - 0.05:
                continue  # 目标已达成（与 completion goal_reached 同口径）
            all_reached = False
            pending += max(1, round((stt.get("remaining_words") or 0)
                                    / days_left))
    if not any_book:
        return None, False, t
    if all_reached:
        return None, True, t
    return pending, True, t


def _reading_session_days(store, user: str, lo: str, hi: str) -> set[str]:
    """[lo, hi) 各北京日是否有有效（非僵尸）泛读会话（连击回看口径：
    历史日的当日额度无法精确回放，有真读即算该格绿）。"""
    try:
        with store._connect() as conn:
            rows = conn.execute(
                f"SELECT {_FOCUS_COLS}, {cn_dt('created_at')} AS d"
                " FROM focus_sessions"
                " WHERE user = ? AND module = 'library'"
                f" AND {cn_dt('created_at')} >= ?"
                f" AND {cn_dt('created_at')} < ?",
                (user, f"{lo} 00:00:00", f"{hi} 00:00:00"),
            ).fetchall()
    except sqlite3.Error:
        return set()
    out: set[str] = set()
    for r in rows:
        if store._zombie_reading(r) or not store._reading_session_valid(r):
            continue
        day = str(r["d"] or "")[:10]
        if day:
            out.add(day)
    return out


# ---- 连击 ----

def _micro_on(store, user: str, day: date) -> bool:
    """这一天所属周的计划是否开了微练习。"""
    try:
        ws = monday_of(day).isoformat()
        week = store._get_week(ws, user)
        return bool((week.get("tasks") or {}).get("micro"))
    except (AttributeError, TypeError, ValueError, sqlite3.Error):
        return False


def _new_word_day(store, user: str, day_iso: str) -> dict:
    """当天新掌握是否达到配额。周一到周日同一套摊法。

    没排词汇目标时 ``scheduled`` 为假、``done`` 为真：这一格不拦闭环。
    配额算法与 ``week_daily_tasks`` 相同（目标 − 周初已会 − 截至当天已新掌握，
    再摊本周还剩的日历天）。
    """
    empty = {
        "scheduled": False, "done": True,
        "gained": 0, "quota": 0,
        "week_gained": 0, "week_target": 0,
    }
    try:
        d = date.fromisoformat(str(day_iso)[:10])
    except ValueError:
        return empty
    ws = monday_of(d).isoformat()
    try:
        week = store._get_week(ws, user)
        t = week.get("tasks") or {}
        vg = int(t.get("vocab_goal") or 0)
        vnew = int(t.get("vocab_new") or 0)
    except (TypeError, ValueError, AttributeError, sqlite3.Error):
        return empty
    if vg <= 0 and vnew <= 0:
        return empty
    lv = t.get("vocab_lv")
    words = None
    if lv is not None:
        try:
            words = store._vocab_level_words(int(lv))
        except (TypeError, ValueError):
            words = None
    week_hi = (date.fromisoformat(ws) + timedelta(days=7)).isoformat()
    try:
        base = store._vocab_mastered_before(ws, user, words)
        week_gained = store._vocab_actuals(ws, week_hi, user, words)
    except (TypeError, ValueError, sqlite3.Error):
        base, week_gained = 0, 0
    if lv is None:
        week_target = vnew if vnew > 0 else vg
    else:
        week_target = max(0, vg - base)
    out = {
        "scheduled": False, "done": True,
        "gained": 0, "quota": 0,
        "week_gained": week_gained, "week_target": week_target,
    }
    if week_target > 0 and week_gained >= week_target:
        # 本周新掌握已经够：不因为没落在某一天就还显示没做完。
        out["done"] = True
        out["scheduled"] = True
        return out
    upto = (d + timedelta(days=1)).isoformat()
    try:
        rem = store._vocab_week_remaining(t, ws, upto, user)
        gained = store._vocab_actuals(d.isoformat(), upto, user, words)
    except (TypeError, ValueError, sqlite3.Error):
        return out
    ws_d = date.fromisoformat(ws)
    days_left = max(1, 7 - (d - ws_d).days)
    if rem <= 0:
        out["gained"] = gained
        return out
    quota = -(-int(rem) // days_left)
    out.update({
        "scheduled": True,
        "quota": quota,
        "gained": gained,
        "done": gained >= quota or (week_target > 0 and week_gained >= week_target),
    })
    return out


def _streak(store, recite, micro, user: str, day: date, *,
            today_green: bool) -> int:
    """从 day 往前连续全绿天数（复习清完且新词达标 + micro done + reading ok）。

    查询日当格用上面算好的三项真值（today_green）；更早的日子回看口径：
    - 背词：当前在周期 backlog（conquered_at 为空、next_review ≤ 当日为空
      ——已攻克词退出 backlog，历史「当天清没清」按现状回看，无落库近似；
    - 微练习：该周计划开着才要求 micro_daily done=1，周一到周日都算；
    - 泛读：当日有有效（非僵尸）泛读会话。
    """
    day_iso = day.isoformat()
    horizon = (day - timedelta(days=STREAK_MAX_DAYS - 1)).isoformat()
    backlog = _recite_backlog(recite, user, day_iso)
    micro_days = _micro_done_days(micro, user, horizon, day_iso)
    reading_days = _reading_session_days(store, user, horizon, day_iso)
    streak = 0
    cur = day
    while (day - cur).days < STREAK_MAX_DAYS:
        di = cur.isoformat()
        if di == day_iso:
            green = today_green
        else:
            clear = not any(x <= di for x in backlog)
            new_ok = _new_word_day(store, user, di)["done"]
            micro_ok = di in micro_days or not _micro_on(store, user, cur)
            green = (clear and new_ok and micro_ok and di in reading_days)
        if not green:
            break
        streak += 1
        cur -= timedelta(days=1)
    return streak


def upcoming_new_word_plan(store, user: str, start_day: str,
                           days: int = 14) -> dict[str, int | None]:
    """从 start_day 起连续 days 天，每天按周计划摊派的新词目标数。

    与 ``_new_word_day`` / ``week_daily_tasks`` 同一口径：
    - 本周：按本周剩余待掌握词数摊到从今天到本周日的剩余天数；
    - 未来周：若已配置 ``vocab_goal``，按该周预计需新掌握词数摊到 7 天；
    - 未配置 ``vocab_goal`` 的周返回 ``None``（前端展示为未排计划，不误报 0）。
    """
    user = (user or "").strip()[:60]
    try:
        start_d = date.fromisoformat(str(start_day)[:10])
    except ValueError:
        start_d = today_cn()
    if days <= 0 or not store or not user:
        return {}
    this_ws = monday_of(start_d).isoformat()
    upto_today = (start_d + timedelta(days=1)).isoformat()
    by_week: dict[str, list[date]] = {}
    for offset in range(days):
        d = start_d + timedelta(days=offset)
        ws = monday_of(d).isoformat()
        by_week.setdefault(ws, []).append(d)

    out: dict[str, int | None] = {}
    projected_lv_gain: dict[int, int] = {}
    lv_words_cache: dict[int, set[str] | None] = {}
    cur_mastered_cache: dict[int, int] = {}

    for ws in sorted(by_week):
        week_days = by_week[ws]
        try:
            week = store._get_week(ws, user)
            t = week.get("tasks") or {}
            vg = int(t.get("vocab_goal") or 0)
            vnew = int(t.get("vocab_new") or 0)
        except (TypeError, ValueError, AttributeError, sqlite3.Error):
            for d in week_days:
                out[d.isoformat()] = None
            continue
        if vg <= 0 and vnew <= 0:
            for d in week_days:
                out[d.isoformat()] = None
            continue
        lv_raw = t.get("vocab_lv")
        lv_int: int | None = None
        if lv_raw is not None:
            try:
                lv_int = int(lv_raw)
            except (TypeError, ValueError):
                lv_int = None

        if ws == this_ws:
            try:
                rem = int(store._vocab_week_remaining(t, ws, upto_today, user))
            except (TypeError, ValueError, AttributeError, sqlite3.Error):
                rem = 0
            days_left = max(1, 7 - (start_d - monday_of(start_d)).days)
            quota = -(-rem // days_left) if rem > 0 else 0
            if lv_int is not None and rem > 0:
                projected_lv_gain[lv_int] = projected_lv_gain.get(lv_int, 0) + rem
        else:
            if lv_int is None:
                week_rem = vnew if vnew > 0 else vg
            else:
                if lv_int not in lv_words_cache:
                    try:
                        lv_words_cache[lv_int] = store._vocab_level_words(lv_int)
                    except (TypeError, ValueError, AttributeError, sqlite3.Error):
                        lv_words_cache[lv_int] = None
                words = lv_words_cache[lv_int]
                if lv_int not in cur_mastered_cache:
                    try:
                        cur_mastered_cache[lv_int] = int(
                            store._vocab_mastered_before(upto_today, user, words)
                        )
                    except (TypeError, ValueError, AttributeError, sqlite3.Error):
                        cur_mastered_cache[lv_int] = 0
                already = cur_mastered_cache[lv_int] + projected_lv_gain.get(lv_int, 0)
                week_rem = max(0, vg - already)
                projected_lv_gain[lv_int] = projected_lv_gain.get(lv_int, 0) + week_rem
            quota = -(-week_rem // 7) if week_rem > 0 else 0

        for d in week_days:
            out[d.isoformat()] = quota
    return out


def _recite_backlog(recite, user: str, hi_iso: str) -> list[str]:
    """当前在周期（conquered_at 为空）且 next_review ≤ hi 的日程列表。"""
    try:
        with recite._connect() as conn:
            rows = conn.execute(
                "SELECT next_review FROM recite_review"
                " WHERE user = ? AND conquered_at IS NULL"
                " AND next_review IS NOT NULL AND next_review <= ?",
                (user, hi_iso),
            ).fetchall()
            return [r[0] for r in rows]
    except sqlite3.Error:
        return []
