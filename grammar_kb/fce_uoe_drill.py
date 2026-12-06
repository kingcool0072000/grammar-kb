"""FCE 语用微操训练（两个独立备课板块：固定搭配与短语动词 collocation + 词形变形高频微训练 wordform）。

题组存 fce.db 的 uoe_drill_sets 表（首次初始化幂等播种 data/uoe_drills/sets.json，
教师可在备课中心增删改）；学生仅能访问已排入 plan_weeks（uoe_drill_ids）的题组，
教师可查看与预览全部题组。
"""
from __future__ import annotations

import json
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Optional

from . import dbreg
from .clock import now_cn
from .paths import data_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS uoe_drill_sets (
    id             TEXT PRIMARY KEY,
    category       TEXT NOT NULL DEFAULT 'collocation',
    ord            INTEGER NOT NULL DEFAULT 1,
    title          TEXT NOT NULL,
    subtitle       TEXT NOT NULL DEFAULT '',
    questions_json TEXT NOT NULL DEFAULT '[]',
    enabled        INTEGER NOT NULL DEFAULT 1,
    updated_at     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS uoe_drill_attempts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user         TEXT NOT NULL,
    set_id       TEXT NOT NULL,
    answers_json TEXT NOT NULL DEFAULT '{}',
    correct_n    INTEGER NOT NULL DEFAULT 0,
    total_n      INTEGER NOT NULL DEFAULT 0,
    duration_sec INTEGER NOT NULL DEFAULT 0,
    submitted_at TEXT NOT NULL,
    UNIQUE(user, set_id)
);
"""

VALID_CATEGORIES = ("collocation", "wordform")


def _seed_path() -> Path:
    return data_path("uoe_drills") / "sets.json"


def _row_to_set(r: sqlite3.Row) -> dict:
    try:
        qs = json.loads(r["questions_json"] or "[]")
    except (ValueError, TypeError):
        qs = []
    return {
        "id": r["id"],
        "category": r["category"] or "collocation",
        "ord": int(r["ord"] or 1),
        "title": r["title"] or "",
        "subtitle": r["subtitle"] or "",
        "questions": qs if isinstance(qs, list) else [],
        "enabled": bool(r["enabled"]),
        "updated_at": r["updated_at"] or "",
    }


def _normalize_questions(raw_qs, category: str) -> list[dict]:
    out = []
    for i, q in enumerate(raw_qs or [], 1):
        if not isinstance(q, dict):
            continue
        stem = str(q.get("stem") or "").strip()
        if not stem:
            continue
        qtype = str(q.get("type") or ("wordform" if category == "wordform" else "mcq4")).strip()[:16]
        opts = [str(o).strip() for o in (q.get("options") or []) if str(o).strip()]
        kw = str(q.get("keyword") or "").strip().upper()[:40]
        if qtype == "wordform" or not opts:
            ans = str(q.get("answer") or "").strip()[:120]
            if not ans:
                continue
            out.append({
                "id": str(q.get("id") or f"q{i}")[:16],
                "type": "wordform",
                "keyword": kw,
                "stem": stem,
                "options": [],
                "answer": ans,
                "explain": str(q.get("explain") or "").strip(),
            })
        else:
            ans = str(q.get("answer") or "A").strip()[:1].upper()
            if ans not in ("A", "B", "C", "D"):
                ans = "A"
            out.append({
                "id": str(q.get("id") or f"q{i}")[:16],
                "type": "mcq4",
                "keyword": kw,
                "stem": stem,
                "options": opts[:4],
                "answer": ans,
                "explain": str(q.get("explain") or "").strip(),
            })
    return out


def _wordform_match(got_raw: str, exp_raw: str) -> bool:
    def _norm(s: str) -> str:
        s = re.sub(r"[^a-z0-9\s'-]+", " ", str(s or "").lower())
        return " ".join(s.split())

    got = _norm(got_raw)
    if not got:
        return False
    accepted = {_norm(p) for p in str(exp_raw or "").split("/") if _norm(p)}
    return got in accepted


class UoeDrillStore:
    """固定搭配与词形变形微训练 CRUD、排课门控与判分。"""

    def __init__(self, fce_db_path: Optional[str] = None):
        self.db_path = fce_db_path or dbreg.fce_db_path()
        with self._connect() as conn:
            conn.executescript(SCHEMA)
            self._sync_seed(conn)

    def _connect(self):
        return dbreg.connect(self.db_path)

    @staticmethod
    def _sync_seed(conn: sqlite3.Connection) -> None:
        p = _seed_path()
        if not p.exists():
            return
        try:
            items = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return
        if not isinstance(items, list):
            return
        now = now_cn().isoformat(timespec="seconds")
        for idx, s in enumerate(items, 1):
            if not isinstance(s, dict) or not s.get("id") or not s.get("title"):
                continue
            cat = str(s.get("category") or "collocation")
            if cat not in VALID_CATEGORIES:
                cat = "collocation"
            conn.execute(
                "INSERT OR IGNORE INTO uoe_drill_sets"
                " (id, category, ord, title, subtitle, questions_json, enabled, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
                (
                    str(s["id"])[:40],
                    cat,
                    int(s.get("ord") or idx),
                    str(s.get("title") or "")[:160],
                    str(s.get("subtitle") or "")[:240],
                    json.dumps(s.get("questions") or [], ensure_ascii=False),
                    now,
                ),
            )

    def assigned_ids(self, user: str) -> set[str]:
        out: set[str] = set()
        try:
            with self._connect() as conn:
                has = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='plan_weeks'"
                ).fetchone()
                if not has:
                    return out
                rows = conn.execute(
                    "SELECT tasks FROM plan_weeks WHERE user = ?", (user,)
                ).fetchall()
            for r in rows:
                try:
                    t = json.loads(r["tasks"] or "{}")
                except (ValueError, TypeError):
                    continue
                for sid in t.get("uoe_drill_ids") or []:
                    s = str(sid or "").strip()
                    if s:
                        out.add(s)
        except sqlite3.Error:
            pass
        return out

    def list_sets(self, user: str, role: str = "student", category: Optional[str] = None) -> dict:
        with self._connect() as conn:
            if category in VALID_CATEGORIES:
                rows = conn.execute(
                    "SELECT * FROM uoe_drill_sets WHERE category = ? ORDER BY ord, id",
                    (category,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM uoe_drill_sets ORDER BY category, ord, id"
                ).fetchall()
            att_rows = conn.execute(
                "SELECT set_id, correct_n, total_n, duration_sec, submitted_at"
                " FROM uoe_drill_attempts WHERE user = ?",
                (user,),
            ).fetchall()
        done_map = {r["set_id"]: dict(r) for r in att_rows}
        allowed = None if role == "teacher" else self.assigned_ids(user)
        out = []
        for r in rows:
            s = _row_to_set(r)
            sid = s["id"]
            if role != "teacher" and not s["enabled"]:
                continue
            if allowed is not None and sid not in allowed:
                continue
            att = done_map.get(sid)
            out.append({
                "id": sid,
                "category": s["category"],
                "ord": s["ord"],
                "title": s["title"],
                "subtitle": s["subtitle"],
                "question_count": len(s["questions"]),
                "enabled": s["enabled"],
                "done": att is not None,
                "correct_n": att["correct_n"] if att else 0,
                "total_n": att["total_n"] if att else len(s["questions"]),
                "submitted_at": att["submitted_at"] if att else None,
            })
        return {
            "user": user,
            "category": category or "all",
            "assigned_only": role != "teacher",
            "total": len(out),
            "done_count": sum(1 for x in out if x["done"]),
            "collocation_count": sum(1 for x in out if x["category"] == "collocation"),
            "wordform_count": sum(1 for x in out if x["category"] == "wordform"),
            "items": out,
        }

    def get_set(self, user: str, set_id: str, role: str = "student") -> Optional[dict]:
        with self._connect() as conn:
            r = conn.execute("SELECT * FROM uoe_drill_sets WHERE id = ?", (set_id,)).fetchone()
            if not r:
                return None
            if role != "teacher":
                if not r["enabled"] or set_id not in self.assigned_ids(user):
                    raise PermissionError("该题组尚未排入你的周计划，排课后开放")
            row = conn.execute(
                "SELECT answers_json, correct_n, total_n, duration_sec, submitted_at"
                " FROM uoe_drill_attempts WHERE user = ? AND set_id = ?",
                (user, set_id),
            ).fetchone()
        s = _row_to_set(r)
        attempt = None
        if row:
            attempt = {
                "answers": json.loads(row["answers_json"] or "{}"),
                "correct_n": row["correct_n"],
                "total_n": row["total_n"],
                "duration_sec": row["duration_sec"],
                "submitted_at": row["submitted_at"],
            }
        reveal = bool(attempt) or role == "teacher"
        qs = []
        for q in s["questions"]:
            if reveal:
                qs.append(q)
            else:
                qs.append({k: v for k, v in q.items() if k not in ("answer", "explain")})
        return {
            "id": s["id"],
            "category": s["category"],
            "ord": s["ord"],
            "title": s["title"],
            "subtitle": s["subtitle"],
            "enabled": s["enabled"],
            "questions": qs,
            "attempt": attempt,
        }

    def submit(self, user: str, set_id: str, answers: dict,
               duration_sec: int = 0, role: str = "student") -> dict:
        with self._connect() as conn:
            r = conn.execute("SELECT * FROM uoe_drill_sets WHERE id = ?", (set_id,)).fetchone()
        if not r:
            raise ValueError("题组不存在")
        if role != "teacher":
            if not r["enabled"] or set_id not in self.assigned_ids(user):
                raise PermissionError("该题组尚未排入你的周计划，排课后开放")
        s = _row_to_set(r)
        qs = s["questions"]
        ans_map = answers if isinstance(answers, dict) else {}
        correct_n = 0
        details = []
        for q in qs:
            qid = str(q["id"])
            if q.get("type") == "wordform" or not q.get("options"):
                got = str(ans_map.get(qid, "") or "").strip()
                exp = str(q.get("answer", "")).strip()
                ok = _wordform_match(got, exp)
            else:
                got = str(ans_map.get(qid, "") or "").strip()[:1].upper()
                exp = str(q.get("answer", "")).strip()[:1].upper()
                ok = bool(got) and got == exp
            if ok:
                correct_n += 1
            details.append({**q, "user_answer": got, "correct": ok})
        now = now_cn().isoformat(timespec="seconds")
        dur = max(1, min(3600, int(duration_sec or 0)))
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO uoe_drill_attempts"
                " (user, set_id, answers_json, correct_n, total_n, duration_sec, submitted_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (user, set_id, json.dumps(ans_map, ensure_ascii=False),
                 correct_n, len(qs), dur, now),
            )
        return {
            "set_id": set_id,
            "category": s["category"],
            "correct_n": correct_n,
            "total_n": len(qs),
            "score": round(100 * correct_n / max(1, len(qs))),
            "duration_sec": dur,
            "submitted_at": now,
            "questions": details,
        }

    def create_set(self, data: dict) -> dict:
        title = str(data.get("title") or "").strip()[:160]
        if not title:
            raise ValueError("题组标题不能为空")
        cat = str(data.get("category") or "collocation").strip()
        if cat not in VALID_CATEGORIES:
            cat = "collocation"
        sid = str(data.get("id") or f"{cat[:3]}_{uuid.uuid4().hex[:6]}").strip()[:40]
        ord_n = max(1, min(999, int(data.get("ord") or 99)))
        subtitle = str(data.get("subtitle") or "").strip()[:240]
        qs = _normalize_questions(data.get("questions"), cat)
        enabled = 1 if data.get("enabled", True) else 0
        now = now_cn().isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO uoe_drill_sets"
                " (id, category, ord, title, subtitle, questions_json, enabled, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (sid, cat, ord_n, title, subtitle, json.dumps(qs, ensure_ascii=False), enabled, now),
            )
            r = conn.execute("SELECT * FROM uoe_drill_sets WHERE id = ?", (sid,)).fetchone()
        return _row_to_set(r)

    def update_set(self, set_id: str, data: dict) -> dict:
        with self._connect() as conn:
            old = conn.execute("SELECT * FROM uoe_drill_sets WHERE id = ?", (set_id,)).fetchone()
            if not old:
                raise ValueError("题组不存在")
        prev = _row_to_set(old)
        title = str(data.get("title") if "title" in data else prev["title"]).strip()[:160]
        if not title:
            raise ValueError("题组标题不能为空")
        cat = str(data.get("category", prev["category"]) or "collocation").strip()
        if cat not in VALID_CATEGORIES:
            cat = prev["category"]
        ord_n = max(1, min(999, int(data.get("ord", prev["ord"]))))
        subtitle = str(data.get("subtitle", prev["subtitle"]) or "").strip()[:240]
        qs = _normalize_questions(data.get("questions"), cat) if "questions" in data else prev["questions"]
        enabled = 1 if data.get("enabled", prev["enabled"]) else 0
        now = now_cn().isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute(
                "UPDATE uoe_drill_sets SET category=?, ord=?, title=?, subtitle=?,"
                " questions_json=?, enabled=?, updated_at=? WHERE id=?",
                (cat, ord_n, title, subtitle, json.dumps(qs, ensure_ascii=False), enabled, now, set_id),
            )
            r = conn.execute("SELECT * FROM uoe_drill_sets WHERE id = ?", (set_id,)).fetchone()
        return _row_to_set(r)

    def delete_set(self, set_id: str) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM uoe_drill_sets WHERE id = ?", (set_id,))
            conn.execute("DELETE FROM uoe_drill_attempts WHERE set_id = ?", (set_id,))
            return cur.rowcount
