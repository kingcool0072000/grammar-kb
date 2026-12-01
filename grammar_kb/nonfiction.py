"""Non-Fiction 精读短文（FCE 备考阅读：每周 3 篇 · NCE 2 倍长度 · 每篇 2 道 FCE 风格理解题）。

文章素材存仓库静态 JSON（data/nonfiction/articles.json），作答记录落 fce.db
的 nonfiction_attempts 表（按 (user, article_id) 记录最新/最高正确率与完成时间）。
前端复用泛读馆划词查词组件（library/lookup.js）实现点击/双击任意英文词即查 ECDICT。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from . import dbreg
from .clock import now_cn
from .paths import data_path

SCHEMA = """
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
"""


def _articles_path() -> Path:
    return data_path("nonfiction") / "articles.json"


def load_articles() -> list[dict]:
    p = _articles_path()
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError, TypeError):
        return []


class NonFictionStore:
    """Non-Fiction 短文列表、详情、提交判分与周完成统计。"""

    def __init__(self, fce_db_path: Optional[str] = None):
        self.db_path = fce_db_path or dbreg.fce_db_path()
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def _connect(self):
        return dbreg.connect(self.db_path)

    def list_articles(self, user: str) -> dict:
        articles = load_articles()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT article_id, correct_n, total_n, duration_sec, submitted_at"
                " FROM nonfiction_attempts WHERE user = ?",
                (user,),
            ).fetchall()
        done_map = {r["article_id"]: dict(r) for r in rows}
        out = []
        for a in articles:
            aid = a["id"]
            att = done_map.get(aid)
            body = a.get("body") or ""
            word_count = a.get("word_count") or len(body.split())
            out.append({
                "id": aid,
                "week": a.get("week", 1),
                "order": a.get("order", 1),
                "topic": a.get("topic", "Non-Fiction"),
                "title": a.get("title", ""),
                "subtitle": a.get("subtitle", ""),
                "word_count": word_count,
                "question_count": len(a.get("questions") or []),
                "done": att is not None,
                "correct_n": att["correct_n"] if att else 0,
                "total_n": att["total_n"] if att else len(a.get("questions") or []),
                "submitted_at": att["submitted_at"] if att else None,
            })
        return {
            "user": user,
            "total": len(out),
            "done_count": sum(1 for x in out if x["done"]),
            "items": out,
        }

    def get_article(self, user: str, article_id: str) -> Optional[dict]:
        art = next((a for a in load_articles() if a.get("id") == article_id), None)
        if not art:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT answers_json, correct_n, total_n, duration_sec, submitted_at"
                " FROM nonfiction_attempts WHERE user = ? AND article_id = ?",
                (user, article_id),
            ).fetchone()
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
        for q in art.get("questions") or []:
            if attempt:
                qs.append(q)
            else:
                qs.append({k: v for k, v in q.items() if k not in ("answer", "explain")})
        body = art.get("body") or ""
        return {
            "id": art["id"],
            "week": art.get("week", 1),
            "topic": art.get("topic", "Non-Fiction"),
            "title": art.get("title", ""),
            "subtitle": art.get("subtitle", ""),
            "word_count": art.get("word_count") or len(body.split()),
            "body": body,
            "questions": qs,
            "attempt": attempt,
        }

    def submit(self, user: str, article_id: str, answers: dict,
               duration_sec: int = 0) -> dict:
        art = next((a for a in load_articles() if a.get("id") == article_id), None)
        if not art:
            raise ValueError("文章不存在")
        qs = art.get("questions") or []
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
