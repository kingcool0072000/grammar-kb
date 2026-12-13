"""FCE 口写 · 思维表达（Think & Express）存储层。

设计核心：
- 5 级循序渐进难度（Lv.1 说清一件事 → Lv.2 讲透因果链 → Lv.3 让步与权衡 →
  Lv.4 多视角+独立第 3 点 → Lv.5 FCE 真题实战）。
- 一题两练：同一道题包含「口语模拟录音」+「手写作文（家长 OCR 文本粘贴提交）」，
  两者独立提交、互不阻塞；服务器零图片存储。
- 按孩子定向开放 + 控最高开放档位（think_access 表）：未开放的学生看不到入口，
  且接口返回 403；教师始终可见全部题库与学生预览。
- 三档渐进脚手架（1 档视角 / 2 档骨架 / 3 档 B2 降维示范）+ 人工批改双维诊断
  （思维展开 × 表达承载），自动识别「思维卡点」vs「表达卡点」并给出晋级提示。
"""
from __future__ import annotations

import base64
import json
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Optional

from . import dbreg
from .audioutil import MAX_AUDIO_B64, transcode_for_safari
from .clock import now_cn
from .paths import data_path

LEVEL_META = {
    1: {
        "level": 1,
        "name": "Lv.1 说清一件事",
        "short": "立场 + 例子",
        "desc": "戒掉空泛形容词，用 1 个具体生活场景支撑立场（30s 口语 / 40–60 词）",
    },
    2: {
        "level": 2,
        "name": "Lv.2 讲透因果链",
        "short": "PEEL 闭环",
        "desc": "观点 → 原因/机制 → 具体例子 → 结果，单段讲透一件事（45s / 60–85 词）",
    },
    3: {
        "level": 3,
        "name": "Lv.3 让步与权衡",
        "short": "让步 + 转折",
        "desc": "先承认反面合理点再转折立论，进入 B2 成熟思维（55s / 90–115 词）",
    },
    4: {
        "level": 4,
        "name": "Lv.4 多视角 + 自拟第 3 点",
        "short": "多维论证",
        "desc": "覆盖给定角度 + 独立想出不重复的第 3 个维度（60s / 120–155 词）",
    },
    5: {
        "level": 5,
        "name": "Lv.5 FCE 真题实战",
        "short": "真题综合",
        "desc": "Part 2 对比推测 / Part 3-4 搭档接话反驳 + 完整 Essay/Article/Review（60s / 140–190 词）",
    },
}

THINK_TAGS = ("shallow", "clear", "deep")
EXPR_TAGS = ("literal", "smooth", "solid")

SCHEMA = """
CREATE TABLE IF NOT EXISTS think_access (
    user       TEXT PRIMARY KEY,
    enabled    INTEGER NOT NULL DEFAULT 0,
    max_level  INTEGER NOT NULL DEFAULT 2,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS think_items (
    id         TEXT PRIMARY KEY,
    level      INTEGER NOT NULL DEFAULT 1,
    topic      TEXT NOT NULL DEFAULT '',
    mode       TEXT NOT NULL DEFAULT 'opinion',
    ord        INTEGER NOT NULL DEFAULT 1,
    title      TEXT NOT NULL,
    data_json  TEXT NOT NULL DEFAULT '{}',
    enabled    INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS think_submissions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user            TEXT NOT NULL,
    item_id         TEXT NOT NULL,
    idea_notes      TEXT NOT NULL DEFAULT '',
    speak_audio_b64 TEXT NOT NULL DEFAULT '',
    speak_mime      TEXT NOT NULL DEFAULT '',
    speak_sec       INTEGER NOT NULL DEFAULT 0,
    speak_ts        TEXT NOT NULL DEFAULT '',
    essay_text      TEXT NOT NULL DEFAULT '',
    essay_words     INTEGER NOT NULL DEFAULT 0,
    essay_ts        TEXT NOT NULL DEFAULT '',
    hint_tier       INTEGER NOT NULL DEFAULT 0,
    speak_score     REAL,
    write_score     REAL,
    think_tag       TEXT NOT NULL DEFAULT '',
    expr_tag        TEXT NOT NULL DEFAULT '',
    rewrite_note    TEXT NOT NULL DEFAULT '',
    comment         TEXT NOT NULL DEFAULT '',
    graded_at       TEXT NOT NULL DEFAULT '',
    updated_at      TEXT NOT NULL,
    UNIQUE(user, item_id)
);
CREATE INDEX IF NOT EXISTS idx_think_sub_user ON think_submissions(user, updated_at DESC);
"""


def _seed_path() -> Path:
    return data_path("fce_think") / "items.json"


def count_words(text: str) -> int:
    """统计英文词数（按字母/数字/撇号连字切分）。"""
    if not text:
        return 0
    return len(re.findall(r"[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)?", text))


def _clamp_level(v, default: int = 1) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        n = default
    return max(1, min(5, n))


def _loads_dict(raw: str) -> dict:
    try:
        d = json.loads(raw or "{}")
        return d if isinstance(d, dict) else {}
    except (ValueError, TypeError):
        return {}


def _row_to_item(r: sqlite3.Row) -> dict:
    d = _loads_dict(r["data_json"])
    lv = _clamp_level(r["level"], 1)
    return {
        "id": r["id"],
        "level": lv,
        "level_name": LEVEL_META[lv]["name"],
        "topic": r["topic"] or "",
        "mode": r["mode"] or "opinion",
        "ord": int(r["ord"] or 1),
        "title": r["title"] or "",
        "prompt_en": d.get("prompt_en") or "",
        "prompt_zh": d.get("prompt_zh") or "",
        "speak_sec": int(d.get("speak_sec") or 45),
        "speak_guide": d.get("speak_guide") or "",
        "partner_line": d.get("partner_line") or "",
        "compare_cards": d.get("compare_cards") or [],
        "write_genre": d.get("write_genre") or "微段落",
        "write_min_words": int(d.get("write_min_words") or 50),
        "write_max_words": int(d.get("write_max_words") or 90),
        "write_guide": d.get("write_guide") or "",
        "checklist": d.get("checklist") or [],
        "steps": d.get("steps") or [],
        "hints": d.get("hints") or {},
        "enabled": bool(r["enabled"]),
        "updated_at": r["updated_at"] or "",
    }


def _row_to_sub(r: sqlite3.Row, include_text: bool = True) -> dict:
    has_audio = bool(r["has_audio"]) if "has_audio" in r.keys() else bool(r["speak_audio_b64"])
    out = {
        "id": int(r["id"]),
        "user": r["user"],
        "item_id": r["item_id"],
        "idea_notes": r["idea_notes"] or "",
        "has_audio": has_audio,
        "speak_sec": int(r["speak_sec"] or 0),
        "speak_ts": r["speak_ts"] or "",
        "has_essay": bool((r["essay_text"] or "").strip()) if include_text else bool(r["has_essay"]),
        "essay_words": int(r["essay_words"] or 0),
        "essay_ts": r["essay_ts"] or "",
        "hint_tier": int(r["hint_tier"] or 0),
        "speak_score": r["speak_score"],
        "write_score": r["write_score"],
        "think_tag": r["think_tag"] or "",
        "expr_tag": r["expr_tag"] or "",
        "rewrite_note": r["rewrite_note"] or "",
        "comment": r["comment"] or "",
        "graded_at": r["graded_at"] or "",
        "updated_at": r["updated_at"] or "",
    }
    if include_text:
        out["essay_text"] = r["essay_text"] or ""
    return out


def _normalize_payload(payload: dict, existing_id: Optional[str] = None) -> tuple[str, int, str, str, int, str, dict, int]:
    item_id = (existing_id or str(payload.get("id") or "")).strip()
    if not item_id:
        item_id = f"think-{uuid.uuid4().hex[:8]}"
    if not re.match(r"^[A-Za-z0-9_-]{2,64}$", item_id):
        raise ValueError("题目 ID 仅支持字母、数字、下划线和短横线（2–64 位）")
    title = str(payload.get("title") or "").strip()
    if not title:
        raise ValueError("标题不能为空")
    level = _clamp_level(payload.get("level"), 1)
    topic = str(payload.get("topic") or "校园与学习").strip()[:40]
    mode = str(payload.get("mode") or "opinion").strip()[:32]
    try:
        ord_val = int(payload.get("ord") or 1)
    except (TypeError, ValueError):
        ord_val = 1
    enabled = 1 if payload.get("enabled", True) else 0
    hints = payload.get("hints") if isinstance(payload.get("hints"), dict) else {}
    data = {
        "prompt_en": str(payload.get("prompt_en") or "").strip(),
        "prompt_zh": str(payload.get("prompt_zh") or "").strip(),
        "speak_sec": max(15, min(300, int(payload.get("speak_sec") or 45))),
        "speak_guide": str(payload.get("speak_guide") or "").strip(),
        "partner_line": str(payload.get("partner_line") or "").strip(),
        "compare_cards": payload.get("compare_cards") if isinstance(payload.get("compare_cards"), list) else [],
        "write_genre": str(payload.get("write_genre") or "微段落").strip(),
        "write_min_words": max(10, int(payload.get("write_min_words") or 40)),
        "write_max_words": max(20, int(payload.get("write_max_words") or 80)),
        "write_guide": str(payload.get("write_guide") or "").strip(),
        "checklist": [str(x).strip() for x in (payload.get("checklist") or []) if str(x).strip()],
        "steps": [str(x).strip() for x in (payload.get("steps") or []) if str(x).strip()],
        "hints": {
            "tier1_angles": [str(x).strip() for x in (hints.get("tier1_angles") or []) if str(x).strip()],
            "tier2_frames": [str(x).strip() for x in (hints.get("tier2_frames") or []) if str(x).strip()],
            "tier3_sample": str(hints.get("tier3_sample") or "").strip(),
        },
    }
    return item_id, level, topic, mode, ord_val, title, data, enabled


class FceThinkStore:
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or dbreg.fce_db_path()
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = dbreg.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.executescript(SCHEMA)
            self._seed_if_empty(conn)

    def _seed_if_empty(self, conn: sqlite3.Connection) -> None:
        cnt = conn.execute("SELECT COUNT(*) FROM think_items").fetchone()[0]
        if cnt > 0:
            return
        sp = _seed_path()
        if not sp.is_file():
            return
        try:
            items = json.loads(sp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(items, list):
            return
        now = now_cn().isoformat(timespec="seconds")
        for idx, raw in enumerate(items, start=1):
            if not isinstance(raw, dict):
                continue
            try:
                item_id, lv, topic, mode, ord_v, title, data, en = _normalize_payload(raw)
            except ValueError:
                continue
            conn.execute(
                "INSERT OR IGNORE INTO think_items"
                " (id, level, topic, mode, ord, title, data_json, enabled, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (item_id, lv, topic, mode, ord_v or idx, title,
                 json.dumps(data, ensure_ascii=False), en, now),
            )

    # ---- 按孩子开放权限管理 ----

    def get_access(self, user: str) -> dict:
        u = (user or "").strip()[:32]
        with self._conn() as conn:
            r = conn.execute(
                "SELECT user, enabled, max_level, updated_at FROM think_access WHERE user = ?",
                (u,),
            ).fetchone()
        if not r:
            return {"user": u, "enabled": False, "max_level": 2, "updated_at": ""}
        return {
            "user": r["user"],
            "enabled": bool(r["enabled"]),
            "max_level": _clamp_level(r["max_level"], 2),
            "updated_at": r["updated_at"] or "",
        }

    def list_access(self, students: list[str]) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT user, enabled, max_level, updated_at FROM think_access"
            ).fetchall()
        by_u = {
            r["user"]: {
                "user": r["user"],
                "enabled": bool(r["enabled"]),
                "max_level": _clamp_level(r["max_level"], 2),
                "updated_at": r["updated_at"] or "",
            }
            for r in rows
        }
        out = []
        seen = set()
        for s in students:
            if not s or s in seen:
                continue
            seen.add(s)
            out.append(by_u.get(s) or {
                "user": s, "enabled": False, "max_level": 2, "updated_at": "",
            })
        return out

    def set_access(self, user: str, enabled: bool, max_level: int = 2) -> dict:
        u = (user or "").strip()[:32]
        if not u:
            raise ValueError("用户名不能为空")
        lv = _clamp_level(max_level, 2)
        now = now_cn().isoformat(timespec="seconds")
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO think_access (user, enabled, max_level, updated_at)"
                " VALUES (?,?,?,?)"
                " ON CONFLICT(user) DO UPDATE SET"
                " enabled=excluded.enabled, max_level=excluded.max_level, updated_at=excluded.updated_at",
                (u, 1 if enabled else 0, lv, now),
            )
        return {"user": u, "enabled": bool(enabled), "max_level": lv, "updated_at": now}

    def _assigned_item_ids(self, conn: sqlite3.Connection, user: str) -> set[str]:
        """该学生在周计划（plan_weeks.tasks_json.think_ids）中被布置的思维表达题目集合。"""
        out: set[str] = set()
        try:
            has = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='plan_weeks'"
            ).fetchone()
            if not has:
                return out
            rows = conn.execute(
                "SELECT tasks_json FROM plan_weeks WHERE user = ?", (user,)
            ).fetchall()
            for r in rows:
                try:
                    t = json.loads(r["tasks_json"] or "{}")
                except Exception:
                    continue
                for tid in t.get("think_ids") or []:
                    s = str(tid or "").strip()
                    if s:
                        out.add(s)
        except sqlite3.Error:
            pass
        return out

    def _check_student_access(
        self,
        user: str,
        role: str,
        item_level: Optional[int] = None,
        item_id: Optional[str] = None,
    ) -> dict:
        if role == "teacher":
            return {"user": user, "enabled": True, "max_level": 5}
        acc = self.get_access(user)
        with self._conn() as conn:
            assigned = self._assigned_item_ids(conn, user)
        if item_id is not None and item_id in assigned:
            return acc
        if item_id is None and assigned:
            return acc
        if not acc["enabled"]:
            raise PermissionError("「FCE 口写 · 思维表达」暂未对你开放，请由老师/家长在备课中心开启")
        if item_level is not None and item_level > acc["max_level"]:
            raise PermissionError(f"当前已开放到 Lv.{acc['max_level']}，该题属于 Lv.{item_level}")
        return acc

    # ---- 题库列表与详情 ----

    def list_items(self, user: str, role: str = "student", level: Optional[int] = None) -> dict:
        acc = self._check_student_access(user, role)
        with self._conn() as conn:
            assigned = self._assigned_item_ids(conn, user) if role != "teacher" else set()
            sql = "SELECT * FROM think_items"
            params: list = []
            clauses = []
            if role != "teacher":
                clauses.append("enabled = 1")
                if acc["enabled"] and assigned:
                    marks = ",".join("?" * len(assigned))
                    clauses.append(f"(level <= ? OR id IN ({marks}))")
                    params.append(acc["max_level"])
                    params.extend(sorted(assigned))
                elif acc["enabled"]:
                    clauses.append("level <= ?")
                    params.append(acc["max_level"])
                elif assigned:
                    marks = ",".join("?" * len(assigned))
                    clauses.append(f"id IN ({marks})")
                    params.extend(sorted(assigned))
                else:
                    clauses.append("1 = 0")
            if level is not None:
                clauses.append("level = ?")
                params.append(_clamp_level(level))
            if clauses:
                sql += " WHERE " + " AND ".join(clauses)
            sql += " ORDER BY level ASC, ord ASC, id ASC"
            rows = conn.execute(sql, params).fetchall()

            sub_rows = conn.execute(
                "SELECT id, user, item_id, idea_notes,"
                " (CASE WHEN length(speak_audio_b64) > 0 THEN 1 ELSE 0 END) AS has_audio,"
                " speak_sec, speak_ts,"
                " (CASE WHEN length(trim(essay_text)) > 0 THEN 1 ELSE 0 END) AS has_essay,"
                " essay_words, essay_ts, hint_tier, speak_score, write_score,"
                " think_tag, expr_tag, rewrite_note, comment, graded_at, updated_at"
                " FROM think_submissions WHERE user = ?",
                (user,),
            ).fetchall()

        subs = {r["item_id"]: _row_to_sub(r, include_text=False) for r in sub_rows}
        items = []
        for r in rows:
            it = _row_to_item(r)
            it["submission"] = subs.get(it["id"])
            items.append(it)

        return {
            "user": user,
            "access": acc,
            "levels": [LEVEL_META[k] for k in sorted(LEVEL_META)],
            "total": len(items),
            "items": items,
        }

    def get_item(self, user: str, item_id: str, role: str = "student") -> Optional[dict]:
        with self._conn() as conn:
            r = conn.execute("SELECT * FROM think_items WHERE id = ?", (item_id,)).fetchone()
            if not r:
                return None
            it = _row_to_item(r)
            if role != "teacher":
                if not it["enabled"]:
                    raise PermissionError("该题已停用")
                self._check_student_access(user, role, item_level=it["level"], item_id=item_id)
            sub_r = conn.execute(
                "SELECT id, user, item_id, idea_notes,"
                " (CASE WHEN length(speak_audio_b64) > 0 THEN 1 ELSE 0 END) AS has_audio,"
                " speak_sec, speak_ts, essay_text, essay_words, essay_ts, hint_tier,"
                " speak_score, write_score, think_tag, expr_tag, rewrite_note, comment,"
                " graded_at, updated_at"
                " FROM think_submissions WHERE user = ? AND item_id = ?",
                (user, item_id),
            ).fetchone()
        it["submission"] = _row_to_sub(sub_r, include_text=True) if sub_r else None
        return it

    # ---- 学生一题两练提交（录音 & OCR 文本各自独立） ----

    def submit_speak(
        self,
        user: str,
        item_id: str,
        *,
        audio_b64: str,
        mime: str = "audio/webm",
        duration_sec: int = 0,
        hint_tier: int = 0,
        idea_notes: str = "",
        role: str = "student",
    ) -> dict:
        with self._conn() as conn:
            r = conn.execute("SELECT level, enabled FROM think_items WHERE id = ?", (item_id,)).fetchone()
            if not r:
                raise ValueError("题目不存在")
            if role != "teacher" and not r["enabled"]:
                raise PermissionError("该题已停用")
            self._check_student_access(user, role, item_level=int(r["level"]), item_id=item_id)

        raw = (audio_b64 or "").strip()
        if not raw:
            raise ValueError("录音内容为空")
        if len(raw) > MAX_AUDIO_B64:
            raise ValueError("录音文件过大，请控制在 5 分钟以内")
        # 校验 base64 合法性
        try:
            base64.b64decode(raw, validate=True)
        except Exception as e:
            raise ValueError(f"录音编码无效: {e}")

        b64_out, mime_out = transcode_for_safari(raw, mime or "audio/webm")
        sec = max(1, min(600, int(duration_sec or 1)))
        tier = max(0, min(3, int(hint_tier or 0)))
        notes = (idea_notes or "").strip()[:1500]
        now = now_cn().isoformat(timespec="seconds")

        with self._conn() as conn:
            existing = conn.execute(
                "SELECT id, hint_tier, idea_notes FROM think_submissions WHERE user = ? AND item_id = ?",
                (user, item_id),
            ).fetchone()
            if existing:
                new_tier = max(int(existing["hint_tier"] or 0), tier)
                new_notes = notes if notes else (existing["idea_notes"] or "")
                conn.execute(
                    "UPDATE think_submissions SET"
                    " speak_audio_b64=?, speak_mime=?, speak_sec=?, speak_ts=?,"
                    " hint_tier=?, idea_notes=?, updated_at=?"
                    " WHERE id=?",
                    (b64_out, mime_out, sec, now, new_tier, new_notes, now, existing["id"]),
                )
                sub_id = int(existing["id"])
            else:
                cur = conn.execute(
                    "INSERT INTO think_submissions"
                    " (user, item_id, idea_notes, speak_audio_b64, speak_mime, speak_sec,"
                    "  speak_ts, hint_tier, updated_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?)",
                    (user, item_id, notes, b64_out, mime_out, sec, now, tier, now),
                )
                sub_id = int(cur.lastrowid)
            row = conn.execute(
                "SELECT id, user, item_id, idea_notes,"
                " (CASE WHEN length(speak_audio_b64) > 0 THEN 1 ELSE 0 END) AS has_audio,"
                " speak_sec, speak_ts, essay_text, essay_words, essay_ts, hint_tier,"
                " speak_score, write_score, think_tag, expr_tag, rewrite_note, comment,"
                " graded_at, updated_at"
                " FROM think_submissions WHERE id = ?",
                (sub_id,),
            ).fetchone()
        return _row_to_sub(row, include_text=True)

    def submit_essay(
        self,
        user: str,
        item_id: str,
        *,
        essay_text: str,
        hint_tier: int = 0,
        idea_notes: str = "",
        role: str = "student",
    ) -> dict:
        with self._conn() as conn:
            r = conn.execute("SELECT level, enabled FROM think_items WHERE id = ?", (item_id,)).fetchone()
            if not r:
                raise ValueError("题目不存在")
            if role != "teacher" and not r["enabled"]:
                raise PermissionError("该题已停用")
            self._check_student_access(user, role, item_level=int(r["level"]), item_id=item_id)

        text = (essay_text or "").strip()
        if not text:
            raise ValueError("作文内容不能为空")
        if len(text) > 12000:
            raise ValueError("作文文本过长")
        words = count_words(text)
        tier = max(0, min(3, int(hint_tier or 0)))
        notes = (idea_notes or "").strip()[:1500]
        now = now_cn().isoformat(timespec="seconds")

        with self._conn() as conn:
            existing = conn.execute(
                "SELECT id, hint_tier, idea_notes FROM think_submissions WHERE user = ? AND item_id = ?",
                (user, item_id),
            ).fetchone()
            if existing:
                new_tier = max(int(existing["hint_tier"] or 0), tier)
                new_notes = notes if notes else (existing["idea_notes"] or "")
                conn.execute(
                    "UPDATE think_submissions SET"
                    " essay_text=?, essay_words=?, essay_ts=?,"
                    " hint_tier=?, idea_notes=?, updated_at=?"
                    " WHERE id=?",
                    (text, words, now, new_tier, new_notes, now, existing["id"]),
                )
                sub_id = int(existing["id"])
            else:
                cur = conn.execute(
                    "INSERT INTO think_submissions"
                    " (user, item_id, idea_notes, essay_text, essay_words, essay_ts,"
                    "  hint_tier, updated_at)"
                    " VALUES (?,?,?,?,?,?,?,?)",
                    (user, item_id, notes, text, words, now, tier, now),
                )
                sub_id = int(cur.lastrowid)
            row = conn.execute(
                "SELECT id, user, item_id, idea_notes,"
                " (CASE WHEN length(speak_audio_b64) > 0 THEN 1 ELSE 0 END) AS has_audio,"
                " speak_sec, speak_ts, essay_text, essay_words, essay_ts, hint_tier,"
                " speak_score, write_score, think_tag, expr_tag, rewrite_note, comment,"
                " graded_at, updated_at"
                " FROM think_submissions WHERE id = ?",
                (sub_id,),
            ).fetchone()
        return _row_to_sub(row, include_text=True)

    def get_audio(self, sub_id: int, user: str, role: str = "student") -> tuple[bytes, str]:
        with self._conn() as conn:
            r = conn.execute(
                "SELECT user, speak_audio_b64, speak_mime FROM think_submissions WHERE id = ?",
                (int(sub_id),),
            ).fetchone()
        if not r:
            raise FileNotFoundError("提交记录不存在")
        if role != "teacher" and r["user"] != user:
            raise PermissionError("无权访问他人录音")
        if not r["speak_audio_b64"]:
            raise FileNotFoundError("该记录暂无口语录音")
        return base64.b64decode(r["speak_audio_b64"]), (r["speak_mime"] or "audio/mpeg")

    # ---- 教师批改队列与诊断 ----

    def list_submissions(
        self,
        *,
        user: Optional[str] = None,
        pending_only: bool = False,
        limit: int = 80,
    ) -> list[dict]:
        clauses = []
        params: list = []
        if user:
            clauses.append("s.user = ?")
            params.append(user)
        if pending_only:
            clauses.append("(s.graded_at = '' OR s.updated_at > s.graded_at)")
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = (
            "SELECT s.id, s.user, s.item_id, s.idea_notes,"
            " (CASE WHEN length(s.speak_audio_b64) > 0 THEN 1 ELSE 0 END) AS has_audio,"
            " s.speak_sec, s.speak_ts, s.essay_text, s.essay_words, s.essay_ts,"
            " s.hint_tier, s.speak_score, s.write_score, s.think_tag, s.expr_tag,"
            " s.rewrite_note, s.comment, s.graded_at, s.updated_at,"
            " i.level AS item_level, i.topic AS item_topic, i.title AS item_title,"
            " i.mode AS item_mode, i.data_json AS item_data_json"
            " FROM think_submissions s"
            " LEFT JOIN think_items i ON i.id = s.item_id"
            f"{where}"
            " ORDER BY (CASE WHEN s.graded_at = '' OR s.updated_at > s.graded_at THEN 0 ELSE 1 END) ASC,"
            " s.updated_at DESC"
            " LIMIT ?"
        )
        params.append(max(1, min(200, int(limit or 80))))
        with self._conn() as conn:
            rows = conn.execute(sql, params).fetchall()
        out = []
        for r in rows:
            sub = _row_to_sub(r, include_text=True)
            idata = _loads_dict(r["item_data_json"] or "{}")
            lv = _clamp_level(r["item_level"], 1)
            sub["item_level"] = lv
            sub["item_level_name"] = LEVEL_META[lv]["name"]
            sub["item_topic"] = r["item_topic"] or ""
            sub["item_title"] = r["item_title"] or sub["item_id"]
            sub["item_mode"] = r["item_mode"] or "opinion"
            sub["prompt_en"] = idata.get("prompt_en") or ""
            sub["write_min_words"] = int(idata.get("write_min_words") or 50)
            sub["write_max_words"] = int(idata.get("write_max_words") or 90)
            sub["pending"] = (not sub["graded_at"]) or (sub["updated_at"] > sub["graded_at"])
            out.append(sub)
        return out

    def grade_submission(
        self,
        sub_id: int,
        *,
        speak_score: Optional[float] = None,
        write_score: Optional[float] = None,
        think_tag: str = "",
        expr_tag: str = "",
        rewrite_note: str = "",
        comment: str = "",
    ) -> dict:
        t_tag = (think_tag or "").strip()
        e_tag = (expr_tag or "").strip()
        if t_tag and t_tag not in THINK_TAGS:
            raise ValueError(f"思维标签无效: {t_tag}")
        if e_tag and e_tag not in EXPR_TAGS:
            raise ValueError(f"表达标签无效: {e_tag}")

        def _score(v):
            if v is None or v == "":
                return None
            f = float(v)
            if f < 0 or f > 10:
                raise ValueError("分数须在 0–10 之间")
            return round(f, 1)

        s_sc = _score(speak_score)
        w_sc = _score(write_score)
        now = now_cn().isoformat(timespec="seconds")
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE think_submissions SET"
                " speak_score=?, write_score=?, think_tag=?, expr_tag=?,"
                " rewrite_note=?, comment=?, graded_at=?"
                " WHERE id=?",
                (s_sc, w_sc, t_tag, e_tag,
                 (rewrite_note or "").strip()[:2000],
                 (comment or "").strip()[:2000],
                 now, int(sub_id)),
            )
            if cur.rowcount == 0:
                raise ValueError("提交记录不存在")
            row = conn.execute(
                "SELECT id, user, item_id, idea_notes,"
                " (CASE WHEN length(speak_audio_b64) > 0 THEN 1 ELSE 0 END) AS has_audio,"
                " speak_sec, speak_ts, essay_text, essay_words, essay_ts, hint_tier,"
                " speak_score, write_score, think_tag, expr_tag, rewrite_note, comment,"
                " graded_at, updated_at"
                " FROM think_submissions WHERE id = ?",
                (int(sub_id),),
            ).fetchone()
        return _row_to_sub(row, include_text=True)

    def student_diagnosis(self, user: str) -> dict:
        """汇总某学生的思维 vs 表达卡点分布 + 晋级信号。"""
        acc = self.get_access(user)
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT s.hint_tier, s.think_tag, s.expr_tag, s.graded_at,"
                " s.speak_score, s.write_score, i.level"
                " FROM think_submissions s"
                " LEFT JOIN think_items i ON i.id = s.item_id"
                " WHERE s.user = ?",
                (user,),
            ).fetchall()
        total = len(rows)
        graded = 0
        hint_counts = {0: 0, 1: 0, 2: 0, 3: 0}
        think_counts = {k: 0 for k in THINK_TAGS}
        expr_counts = {k: 0 for k in EXPR_TAGS}
        passed_at_max = 0
        for r in rows:
            ht = max(0, min(3, int(r["hint_tier"] or 0)))
            hint_counts[ht] += 1
            if r["graded_at"]:
                graded += 1
                tt = r["think_tag"] or ""
                et = r["expr_tag"] or ""
                if tt in think_counts:
                    think_counts[tt] += 1
                if et in expr_counts:
                    expr_counts[et] += 1
                lv = _clamp_level(r["level"], 1)
                if lv == acc["max_level"] and tt in ("clear", "deep") and et in ("smooth", "solid"):
                    passed_at_max += 1

        ready_promote = acc["enabled"] and acc["max_level"] < 5 and passed_at_max >= 3
        bottleneck = ""
        if graded >= 2:
            if think_counts["shallow"] > expr_counts["literal"]:
                bottleneck = "思维展开偏浅：建议多用 1 档视角卡，先口头把例子讲具体"
            elif expr_counts["literal"] > think_counts["shallow"]:
                bottleneck = "英语承载偏吃力：想法不错但易直译，建议多对照 2/3 档 B2 降维句干"
            elif think_counts["shallow"] == 0 and expr_counts["literal"] == 0:
                bottleneck = "当前档位思维与表达均较稳妥"

        return {
            "user": user,
            "access": acc,
            "total_submitted": total,
            "total_graded": graded,
            "hint_counts": hint_counts,
            "think_counts": think_counts,
            "expr_counts": expr_counts,
            "passed_at_max_level": passed_at_max,
            "ready_promote": ready_promote,
            "next_level_name": LEVEL_META[acc["max_level"] + 1]["name"] if ready_promote else "",
            "bottleneck": bottleneck,
        }

    # ---- 教师题库 CRUD ----

    def create_item(self, payload: dict) -> dict:
        item_id, lv, topic, mode, ord_v, title, data, en = _normalize_payload(payload)
        now = now_cn().isoformat(timespec="seconds")
        with self._conn() as conn:
            exists = conn.execute("SELECT 1 FROM think_items WHERE id = ?", (item_id,)).fetchone()
            if exists:
                raise ValueError(f"题目 ID {item_id} 已存在")
            conn.execute(
                "INSERT INTO think_items"
                " (id, level, topic, mode, ord, title, data_json, enabled, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (item_id, lv, topic, mode, ord_v, title,
                 json.dumps(data, ensure_ascii=False), en, now),
            )
            r = conn.execute("SELECT * FROM think_items WHERE id = ?", (item_id,)).fetchone()
        return _row_to_item(r)

    def update_item(self, item_id: str, payload: dict) -> dict:
        _, lv, topic, mode, ord_v, title, data, en = _normalize_payload(payload, existing_id=item_id)
        now = now_cn().isoformat(timespec="seconds")
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE think_items SET level=?, topic=?, mode=?, ord=?, title=?,"
                " data_json=?, enabled=?, updated_at=? WHERE id=?",
                (lv, topic, mode, ord_v, title,
                 json.dumps(data, ensure_ascii=False), en, now, item_id),
            )
            if cur.rowcount == 0:
                raise ValueError("题目不存在")
            r = conn.execute("SELECT * FROM think_items WHERE id = ?", (item_id,)).fetchone()
        return _row_to_item(r)

    def delete_item(self, item_id: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM think_items WHERE id = ?", (item_id,))
        return cur.rowcount > 0
