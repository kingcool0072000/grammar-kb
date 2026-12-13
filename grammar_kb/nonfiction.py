"""Non-Fiction 精读短文（FCE 备考阅读：每周 3 篇 · NCE 2 倍长度 · 每篇 2 道 FCE 风格理解题）。

文章存 fce.db 的 nonfiction_articles 表（首次初始化自动从 data/nonfiction/articles.json
播种 12 篇，教师可在备课中心增删改）。学生仅能访问已排入其 plan_weeks（nonfiction_ids）
的篇目；教师可查看与管理全部篇目。
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path
from typing import Optional

from . import dbreg
from .clock import now_cn
from .paths import data_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS nonfiction_articles (
    id             TEXT PRIMARY KEY,
    week           INTEGER NOT NULL DEFAULT 1,
    ord            INTEGER NOT NULL DEFAULT 1,
    topic          TEXT NOT NULL DEFAULT 'Non-Fiction',
    title          TEXT NOT NULL,
    subtitle       TEXT NOT NULL DEFAULT '',
    body           TEXT NOT NULL,
    questions_json TEXT NOT NULL DEFAULT '[]',
    updated_at     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS nonfiction_attempts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user         TEXT NOT NULL,
    article_id   TEXT NOT NULL,
    answers_json TEXT NOT NULL DEFAULT '{}',
    correct_n    INTEGER NOT NULL DEFAULT 0,
    total_n      INTEGER NOT NULL DEFAULT 0,
    duration_sec INTEGER NOT NULL DEFAULT 0,
    submitted_at TEXT NOT NULL,
    UNIQUE(user, article_id)
);
CREATE TABLE IF NOT EXISTS nonfiction_lookups (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user       TEXT NOT NULL,
    article_id TEXT NOT NULL,
    word       TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_nf_lookup_ua ON nonfiction_lookups(user, article_id);
CREATE INDEX IF NOT EXISTS idx_nf_lookup_uw ON nonfiction_lookups(user, word);
"""


def _seed_path() -> Path:
    return data_path("nonfiction") / "articles.json"


def _row_to_article(r: sqlite3.Row) -> dict:
    try:
        qs = json.loads(r["questions_json"] or "[]")
    except (ValueError, TypeError):
        qs = []
    body = r["body"] or ""
    return {
        "id": r["id"],
        "week": int(r["week"] or 1),
        "order": int(r["ord"] or 1),
        "topic": r["topic"] or "Non-Fiction",
        "title": r["title"] or "",
        "subtitle": r["subtitle"] or "",
        "body": body,
        "word_count": len(body.split()),
        "questions": qs if isinstance(qs, list) else [],
        "updated_at": r["updated_at"] or "",
    }


def _normalize_questions(raw_qs) -> list[dict]:
    out = []
    for i, q in enumerate(raw_qs or [], 1):
        if not isinstance(q, dict):
            continue
        stem = str(q.get("stem") or "").strip()
        opts = [str(o).strip() for o in (q.get("options") or []) if str(o).strip()]
        ans = str(q.get("answer") or "A").strip()[:1].upper()
        if ans not in ("A", "B", "C", "D"):
            ans = "A"
        if not stem or len(opts) < 2:
            continue
        out.append({
            "id": str(q.get("id") or f"q{i}")[:16],
            "stem": stem,
            "options": opts[:4],
            "answer": ans,
            "explain": str(q.get("explain") or "").strip(),
        })
    return out


class NonFictionStore:
    """Non-Fiction 短文 CRUD、排课门控查询与答题判分。"""

    def __init__(self, fce_db_path: Optional[str] = None):
        self.db_path = fce_db_path or dbreg.fce_db_path()
        with self._connect() as conn:
            conn.executescript(SCHEMA)
            self._seed_if_empty(conn)

    def _connect(self):
        return dbreg.connect(self.db_path)

    @staticmethod
    def _seed_if_empty(conn: sqlite3.Connection) -> None:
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
        for idx, a in enumerate(items, 1):
            if not isinstance(a, dict) or not a.get("id") or not a.get("title"):
                continue
            conn.execute(
                "INSERT OR IGNORE INTO nonfiction_articles"
                " (id, week, ord, topic, title, subtitle, body, questions_json, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    str(a["id"])[:40],
                    int(a.get("week") or 1),
                    int(a.get("order") or idx),
                    str(a.get("topic") or "Non-Fiction")[:60],
                    str(a.get("title") or "")[:160],
                    str(a.get("subtitle") or "")[:240],
                    str(a.get("body") or ""),
                    json.dumps(a.get("questions") or [], ensure_ascii=False),
                    now,
                ),
            )

    def assigned_ids(self, user: str) -> set[str]:
        """该生在所有 plan_weeks 中被排课开放过的 Non-Fiction 文章 ID 集合。"""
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
                for aid in t.get("nonfiction_ids") or []:
                    s = str(aid or "").strip()
                    if s:
                        out.add(s)
        except sqlite3.Error:
            pass
        return out

    def list_articles(self, user: str, role: str = "student") -> dict:
        with self._connect() as conn:
            art_rows = conn.execute(
                "SELECT * FROM nonfiction_articles ORDER BY week, ord, id"
            ).fetchall()
            att_rows = conn.execute(
                "SELECT article_id, correct_n, total_n, duration_sec, submitted_at"
                " FROM nonfiction_attempts WHERE user = ?",
                (user,),
            ).fetchall()
        done_map = {r["article_id"]: dict(r) for r in att_rows}
        allowed = None if role == "teacher" else self.assigned_ids(user)
        out = []
        for r in art_rows:
            a = _row_to_article(r)
            aid = a["id"]
            if allowed is not None and aid not in allowed:
                continue
            att = done_map.get(aid)
            out.append({
                "id": aid,
                "week": a["week"],
                "order": a["order"],
                "topic": a["topic"],
                "title": a["title"],
                "subtitle": a["subtitle"],
                "word_count": a["word_count"],
                "question_count": len(a["questions"]),
                "done": att is not None,
                "correct_n": att["correct_n"] if att else 0,
                "total_n": att["total_n"] if att else len(a["questions"]),
                "submitted_at": att["submitted_at"] if att else None,
            })
        return {
            "user": user,
            "assigned_only": role != "teacher",
            "total": len(out),
            "done_count": sum(1 for x in out if x["done"]),
            "items": out,
        }

    def get_article(self, user: str, article_id: str, role: str = "student") -> Optional[dict]:
        with self._connect() as conn:
            r = conn.execute(
                "SELECT * FROM nonfiction_articles WHERE id = ?", (article_id,)
            ).fetchone()
            if not r:
                return None
            if role != "teacher" and article_id not in self.assigned_ids(user):
                raise PermissionError("该篇尚未排入你的周计划，排课后开放")
            row = conn.execute(
                "SELECT answers_json, correct_n, total_n, duration_sec, submitted_at"
                " FROM nonfiction_attempts WHERE user = ? AND article_id = ?",
                (user, article_id),
            ).fetchone()
        art = _row_to_article(r)
        attempt = None
        if row:
            attempt = {
                "answers": json.loads(row["answers_json"] or "{}"),
                "correct_n": row["correct_n"],
                "total_n": row["total_n"],
                "duration_sec": row["duration_sec"],
                "submitted_at": row["submitted_at"],
            }
        qs = []
        for q in art["questions"]:
            if attempt or role == "teacher":
                qs.append(q)
            else:
                qs.append({k: v for k, v in q.items() if k not in ("answer", "explain")})
        return {
            "id": art["id"],
            "week": art["week"],
            "order": art["order"],
            "topic": art["topic"],
            "title": art["title"],
            "subtitle": art["subtitle"],
            "word_count": art["word_count"],
            "body": art["body"],
            "questions": qs,
            "attempt": attempt,
        }

    def create_article(self, data: dict) -> dict:
        title = str(data.get("title") or "").strip()[:160]
        body = str(data.get("body") or "").strip()
        if not title or not body:
            raise ValueError("标题与正文不能为空")
        qs = _normalize_questions(data.get("questions"))
        aid = str(data.get("id") or f"nf-{uuid.uuid4().hex[:8]}").strip()[:40]
        week = max(1, min(52, int(data.get("week") or 1)))
        ord_n = max(1, min(99, int(data.get("order") or 1)))
        topic = str(data.get("topic") or "Non-Fiction").strip()[:60] or "Non-Fiction"
        subtitle = str(data.get("subtitle") or "").strip()[:240]
        now = now_cn().isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO nonfiction_articles"
                " (id, week, ord, topic, title, subtitle, body, questions_json, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (aid, week, ord_n, topic, title, subtitle, body,
                 json.dumps(qs, ensure_ascii=False), now),
            )
            r = conn.execute("SELECT * FROM nonfiction_articles WHERE id = ?", (aid,)).fetchone()
        return _row_to_article(r)

    def update_article(self, article_id: str, data: dict) -> dict:
        title = str(data.get("title") or "").strip()[:160]
        body = str(data.get("body") or "").strip()
        if not title or not body:
            raise ValueError("标题与正文不能为空")
        qs = _normalize_questions(data.get("questions"))
        week = max(1, min(52, int(data.get("week") or 1)))
        ord_n = max(1, min(99, int(data.get("order") or 1)))
        topic = str(data.get("topic") or "Non-Fiction").strip()[:60] or "Non-Fiction"
        subtitle = str(data.get("subtitle") or "").strip()[:240]
        now = now_cn().isoformat(timespec="seconds")
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE nonfiction_articles SET week=?, ord=?, topic=?, title=?, subtitle=?,"
                " body=?, questions_json=?, updated_at=? WHERE id=?",
                (week, ord_n, topic, title, subtitle, body,
                 json.dumps(qs, ensure_ascii=False), now, article_id),
            )
            if cur.rowcount == 0:
                raise ValueError("文章不存在")
            r = conn.execute("SELECT * FROM nonfiction_articles WHERE id = ?", (article_id,)).fetchone()
        return _row_to_article(r)

    def delete_article(self, article_id: str) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM nonfiction_articles WHERE id = ?", (article_id,))
            conn.execute("DELETE FROM nonfiction_attempts WHERE article_id = ?", (article_id,))
            return cur.rowcount

    def submit(self, user: str, article_id: str, answers: dict,
               duration_sec: int = 0, role: str = "student") -> dict:
        with self._connect() as conn:
            r = conn.execute("SELECT * FROM nonfiction_articles WHERE id = ?", (article_id,)).fetchone()
        if not r:
            raise ValueError("文章不存在")
        if role != "teacher" and article_id not in self.assigned_ids(user):
            raise PermissionError("该篇尚未排入你的周计划，排课后开放")
        art = _row_to_article(r)
        qs = art["questions"]
        ans_map = answers if isinstance(answers, dict) else {}
        correct_n = 0
        details = []
        for q in qs:
            qid = str(q["id"])
            got = str(ans_map.get(qid, "") or "").strip()[:1].upper()
            exp = str(q.get("answer", "")).strip()[:1].upper()
            ok = bool(got) and got == exp
            if ok:
                correct_n += 1
            details.append({
                **q,
                "user_answer": got,
                "correct": ok,
            })
        now = now_cn().isoformat(timespec="seconds")
        dur = max(1, min(3600, int(duration_sec or 0)))
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO nonfiction_attempts"
                " (user, article_id, answers_json, correct_n, total_n, duration_sec, submitted_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (user, article_id, json.dumps(ans_map, ensure_ascii=False),
                 correct_n, len(qs), dur, now),
            )
        return {
            "article_id": article_id,
            "correct_n": correct_n,
            "total_n": len(qs),
            "score": round(100 * correct_n / max(1, len(qs))),
            "duration_sec": dur,
            "submitted_at": now,
            "questions": details,
        }

    # ---- 划词查词记录与教师端阅读认真度/生词分析 ----

    def record_lookup(self, user: str, article_id: str, word: str, role: str = "student") -> dict:
        w = " ".join(str(word or "").strip().lower().split())[:40]
        if not w:
            raise ValueError("单词不能为空")
        if role != "teacher" and article_id not in self.assigned_ids(user):
            raise PermissionError("该篇尚未排入你的周计划")
        now = now_cn().isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO nonfiction_lookups (user, article_id, word, created_at)"
                " VALUES (?, ?, ?, ?)",
                (user, article_id, w, now),
            )
            cnt = conn.execute(
                "SELECT COUNT(*) FROM nonfiction_lookups WHERE user = ? AND word = ?",
                (user, w),
            ).fetchone()[0]
        return {"article_id": article_id, "word": w, "created_at": now, "lookup_count": int(cnt)}

    def lookup_analytics(self, user: str, grammar_db_path: Optional[str] = None) -> dict:
        """按文章汇总阅读认真度（时长/正确率/查词数/查词列表）+ 跨文章生词频次榜。"""
        with self._connect() as conn:
            arts = {
                r["id"]: dict(r)
                for r in conn.execute(
                    "SELECT id, topic, title, week, ord FROM nonfiction_articles"
                ).fetchall()
            }
            atts = {
                r["article_id"]: dict(r)
                for r in conn.execute(
                    "SELECT article_id, correct_n, total_n, duration_sec, submitted_at"
                    " FROM nonfiction_attempts WHERE user = ?",
                    (user,),
                ).fetchall()
            }
            lrows = conn.execute(
                "SELECT article_id, word, created_at FROM nonfiction_lookups"
                " WHERE user = ? ORDER BY created_at DESC",
                (user,),
            ).fetchall()

        vocab_meta: dict[str, tuple[int, str]] = {}
        try:
            gdb = grammar_db_path or dbreg.grammar_db_path()
            with sqlite3.connect(gdb) as gconn:
                for w, lv, gl in gconn.execute("SELECT lower(word), level, gloss FROM vocab_word"):
                    vocab_meta[w] = (int(lv), gl or "")
        except Exception:
            pass

        by_art: dict[str, dict[str, int]] = {}
        by_art_last: dict[str, str] = {}
        word_counts: dict[str, int] = {}
        word_arts: dict[str, set[str]] = {}
        word_last: dict[str, str] = {}

        for r in lrows:
            aid = r["article_id"]
            w = r["word"]
            ts = r["created_at"] or ""
            by_art.setdefault(aid, {})
            by_art[aid][w] = by_art[aid].get(w, 0) + 1
            if aid not in by_art_last or ts > by_art_last[aid]:
                by_art_last[aid] = ts
            word_counts[w] = word_counts.get(w, 0) + 1
            word_arts.setdefault(w, set()).add(aid)
            if w not in word_last or ts > word_last[w]:
                word_last[w] = ts

        art_ids = set(atts.keys()) | set(by_art.keys())
        article_rows = []
        for aid in art_ids:
            meta = arts.get(aid) or {"title": aid, "topic": "Non-Fiction", "week": 0}
            att = atts.get(aid)
            wmap = by_art.get(aid) or {}
            wlist = [
                {
                    "word": w,
                    "count": cnt,
                    "level": vocab_meta[w][0] if w in vocab_meta else None,
                    "gloss": vocab_meta[w][1] if w in vocab_meta else "",
                }
                for w, cnt in sorted(wmap.items(), key=lambda kv: (-kv[1], kv[0]))
            ]
            last_ts = max(
                (att["submitted_at"] if att else ""),
                by_art_last.get(aid, ""),
            )
            article_rows.append({
                "article_id": aid,
                "title": meta["title"],
                "topic": meta["topic"],
                "submitted": att is not None,
                "correct_n": att["correct_n"] if att else 0,
                "total_n": att["total_n"] if att else 0,
                "duration_sec": att["duration_sec"] if att else 0,
                "lookup_total": sum(wmap.values()),
                "lookup_unique": len(wmap),
                "words": wlist,
                "last_at": last_ts,
            })
        article_rows.sort(key=lambda x: x["last_at"], reverse=True)

        word_rows = [
            {
                "word": w,
                "count": cnt,
                "article_count": len(word_arts.get(w) or ()),
                "level": vocab_meta[w][0] if w in vocab_meta else None,
                "gloss": vocab_meta[w][1] if w in vocab_meta else "",
                "last_at": word_last.get(w, ""),
            }
            for w, cnt in sorted(word_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ]
        return {
            "user": user,
            "total_lookups": sum(word_counts.values()),
            "unique_words": len(word_counts),
            "articles": article_rows,
            "words": word_rows,
        }
