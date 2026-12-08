"""FCE 听力微精听（每日 1~2 分钟短音频片段拆坑：盲听做题 → 原文拆坑 + 同义替换 + 查词 → 1.0x 复听打卡）。

片段存 fce.db 的 fce_listen_clips 表（首次初始化自动从 data/fce_micro_listen/clips.json
播种；音频短切片存 data/audio/fce_clips/{id}.m4a）。学生仅能访问已排入其 plan_weeks
（micro_listen_ids）的片段；教师可在备课中心查看、试听与编辑全部片段。
"""
from __future__ import annotations

import base64
import json
import os
import sqlite3
import subprocess
import uuid
from pathlib import Path
from typing import Optional

from . import dbreg
from .audioutil import MAX_AUDIO_B64, transcode_for_safari
from .clock import now_cn
from .paths import data_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS fce_listen_clips (
    id                TEXT PRIMARY KEY,
    test_id           INTEGER NOT NULL DEFAULT 1,
    part              INTEGER NOT NULL DEFAULT 1,
    clip_no           INTEGER NOT NULL DEFAULT 1,
    ord               INTEGER NOT NULL DEFAULT 1,
    title             TEXT NOT NULL,
    source_audio      TEXT NOT NULL DEFAULT '',
    start_sec         REAL NOT NULL DEFAULT 0,
    end_sec           REAL NOT NULL DEFAULT 0,
    duration_sec      INTEGER NOT NULL DEFAULT 0,
    transcript        TEXT NOT NULL DEFAULT '',
    answer_spans_json TEXT NOT NULL DEFAULT '[]',
    trap_spans_json   TEXT NOT NULL DEFAULT '[]',
    trap_note         TEXT NOT NULL DEFAULT '',
    paraphrases_json  TEXT NOT NULL DEFAULT '[]',
    questions_json    TEXT NOT NULL DEFAULT '[]',
    enabled           INTEGER NOT NULL DEFAULT 1,
    updated_at        TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fce_listen_attempts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user         TEXT NOT NULL,
    clip_id      TEXT NOT NULL,
    answers_json TEXT NOT NULL DEFAULT '{}',
    correct_n    INTEGER NOT NULL DEFAULT 0,
    total_n      INTEGER NOT NULL DEFAULT 0,
    relistened   INTEGER NOT NULL DEFAULT 0,
    duration_sec INTEGER NOT NULL DEFAULT 0,
    submitted_at TEXT NOT NULL,
    UNIQUE(user, clip_id)
);
"""


def _seed_path() -> Path:
    return data_path("fce_micro_listen") / "clips.json"


def clips_audio_dir() -> Path:
    env = os.environ.get("GRAMMAR_KB_FCE_CLIPS_DIR")
    return Path(env) if env else data_path("audio", "fce_clips")


def _fce_src_audio_dir() -> Path:
    env = os.environ.get("GRAMMAR_KB_FCE_AUDIO_DIR")
    return Path(env) if env else data_path("audio", "fce")


def _safe_json_list(raw) -> list:
    try:
        v = json.loads(raw or "[]")
        return v if isinstance(v, list) else []
    except (ValueError, TypeError):
        return []


def _row_to_clip(r: sqlite3.Row) -> dict:
    return {
        "id": r["id"],
        "test_id": int(r["test_id"] or 1),
        "part": int(r["part"] or 1),
        "clip_no": int(r["clip_no"] or 1),
        "ord": int(r["ord"] or 1),
        "title": r["title"] or "",
        "source_audio": r["source_audio"] or "",
        "start_sec": float(r["start_sec"] or 0),
        "end_sec": float(r["end_sec"] or 0),
        "duration_sec": int(r["duration_sec"] or 0),
        "transcript": r["transcript"] or "",
        "answer_spans": _safe_json_list(r["answer_spans_json"]),
        "trap_spans": _safe_json_list(r["trap_spans_json"]),
        "trap_note": r["trap_note"] or "",
        "paraphrases": _safe_json_list(r["paraphrases_json"]),
        "questions": _safe_json_list(r["questions_json"]),
        "enabled": bool(r["enabled"]),
        "updated_at": r["updated_at"] or "",
    }


def _normalize_questions(raw_qs) -> list[dict]:
    out = []
    for i, q in enumerate(raw_qs or [], 1):
        if not isinstance(q, dict):
            continue
        stem = str(q.get("stem") or "").strip()
        qtype = str(q.get("type") or "").strip()[:16]
        opts = [str(o).strip() for o in (q.get("options") or []) if str(o).strip()]
        hints = [str(h).strip() for h in (q.get("hints") or []) if str(h).strip()]
        if not stem:
            continue
        if qtype == "gapFill" or not opts:
            ans = str(q.get("answer") or "").strip()[:160]
            if not ans:
                continue
            out.append({
                "id": str(q.get("id") or f"q{i}")[:16],
                "qnum": int(q.get("qnum") or i),
                "type": "gapFill",
                "stem": stem,
                "options": [],
                "hints": hints[:4],
                "answer": ans,
                "explain": str(q.get("explain") or "").strip(),
            })
            continue
        if len(opts) < 2:
            continue
        ans = str(q.get("answer") or "A").strip()[:1].upper()
        if ans not in ("A", "B", "C", "D"):
            ans = "A"
        out.append({
            "id": str(q.get("id") or f"q{i}")[:16],
            "qnum": int(q.get("qnum") or i),
            "type": qtype or ("mcq4" if len(opts) == 4 else "mcq3"),
            "stem": stem,
            "options": opts[:4],
            "hints": hints[:4],
            "answer": ans,
            "explain": str(q.get("explain") or "").strip(),
        })
    return out


def _gap_match(got_raw: str, exp_raw: str) -> bool:
    """FCE Part 2 填空判分：忽略大小写/多余空格，支持斜杠多解与括号可选词。"""
    import re as _re

    def _norm(s: str) -> str:
        s = _re.sub(r"[^a-z0-9\s'-]+", " ", str(s or "").lower())
        return " ".join(s.split())

    got = _norm(got_raw)
    if not got:
        return False
    accepted = set()
    for part in str(exp_raw or "").split("/"):
        p = part.strip()
        if not p:
            continue
        # 带括号完整写法（去括号）与省略括号内容写法均判对
        with_opt = _norm(_re.sub(r"[()]", "", p))
        without_opt = _norm(_re.sub(r"\([^)]*\)", "", p))
        if with_opt:
            accepted.add(with_opt)
        if without_opt:
            accepted.add(without_opt)
    return got in accepted


def _normalize_paraphrases(raw_ps) -> list[dict]:
    out = []
    for p in raw_ps or []:
        if not isinstance(p, dict):
            continue
        audio = str(p.get("audio") or "").strip()
        option = str(p.get("option") or "").strip()
        note = str(p.get("note") or "").strip()
        if audio or option:
            out.append({"audio": audio, "option": option, "note": note})
    return out


def _normalize_spans(raw_spans) -> list[str]:
    return [str(s).strip() for s in (raw_spans or []) if str(s).strip()]


def _reslice_audio(clip_id: str, source_audio: str, start_sec: float, end_sec: float) -> Optional[int]:
    """若源音频和 ffmpeg 就位，重切单段 m4a 切片并返回最新时长（秒）。"""
    if not source_audio or end_sec <= start_sec:
        return None
    src = _fce_src_audio_dir() / source_audio
    if not src.is_file():
        return None
    dst = clips_audio_dir() / f"{clip_id}.m4a"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dur = max(1.0, float(end_sec) - float(start_sec))
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{float(start_sec):.2f}",
            "-i", str(src),
            "-t", f"{dur:.2f}",
            "-vn",
            "-c:a", "aac", "-b:a", "64k", "-ac", "1",
            "-movflags", "+faststart",
            str(dst),
        ],
        check=True,
    )
    return max(1, round(dur))


class FceMicroListenStore:
    """FCE 听力微精听片段 CRUD、排课门控、判分与复听打卡。"""

    def __init__(self, fce_db_path: Optional[str] = None, audio_dir: Optional[Path] = None):
        self.db_path = fce_db_path or dbreg.fce_db_path()
        self._audio_dir = Path(audio_dir) if audio_dir else None
        with self._connect() as conn:
            conn.executescript(SCHEMA)
            self._migrate_attempts(conn)
            self._seed_if_empty(conn)

    @staticmethod
    def _migrate_attempts(conn: sqlite3.Connection) -> None:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(fce_listen_attempts)").fetchall()}
        for col, ddl in (
            ("note_audio_b64", "TEXT NOT NULL DEFAULT ''"),
            ("note_mime", "TEXT NOT NULL DEFAULT ''"),
            ("note_sec", "INTEGER NOT NULL DEFAULT 0"),
            ("note_recorded_at", "TEXT NOT NULL DEFAULT ''"),
        ):
            if col not in cols:
                conn.execute(f"ALTER TABLE fce_listen_attempts ADD COLUMN {col} {ddl}")

    def _connect(self):
        return dbreg.connect(self.db_path)

    def audio_path(self, clip_id: str) -> Path:
        base = self._audio_dir or clips_audio_dir()
        safe = "".join(ch for ch in str(clip_id or "") if ch.isalnum() or ch in ("_", "-"))
        return base / f"{safe}.m4a"

    @staticmethod
    def _seed_if_empty(conn: sqlite3.Connection) -> None:
        """幂等补种 clips.json 中新增的片段（INSERT OR IGNORE，不覆盖教师已编辑项）。"""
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
        for idx, c in enumerate(items, 1):
            if not isinstance(c, dict) or not c.get("id") or not c.get("title"):
                continue
            conn.execute(
                "INSERT OR IGNORE INTO fce_listen_clips"
                " (id, test_id, part, clip_no, ord, title, source_audio, start_sec, end_sec,"
                "  duration_sec, transcript, answer_spans_json, trap_spans_json, trap_note,"
                "  paraphrases_json, questions_json, enabled, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
                (
                    str(c["id"])[:40],
                    int(c.get("test_id") or 1),
                    int(c.get("part") or 1),
                    int(c.get("clip_no") or idx),
                    int(c.get("ord") or idx),
                    str(c.get("title") or "")[:160],
                    str(c.get("source_audio") or "")[:120],
                    float(c.get("start_sec") or 0),
                    float(c.get("end_sec") or 0),
                    int(c.get("duration_sec") or 0),
                    str(c.get("transcript") or ""),
                    json.dumps(c.get("answer_spans") or [], ensure_ascii=False),
                    json.dumps(c.get("trap_spans") or [], ensure_ascii=False),
                    str(c.get("trap_note") or ""),
                    json.dumps(c.get("paraphrases") or [], ensure_ascii=False),
                    json.dumps(c.get("questions") or [], ensure_ascii=False),
                    now,
                ),
            )

    def assigned_ids(self, user: str) -> set[str]:
        """该生在所有 plan_weeks 中被排课开放过的 FCE 听力微精听片段 ID 集合。"""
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
                for cid in t.get("micro_listen_ids") or []:
                    s = str(cid or "").strip()
                    if s:
                        out.add(s)
        except sqlite3.Error:
            pass
        return out

    def list_clips(self, user: str, role: str = "student") -> dict:
        with self._connect() as conn:
            clip_rows = conn.execute(
                "SELECT * FROM fce_listen_clips ORDER BY ord, test_id, part, clip_no, id"
            ).fetchall()
            att_rows = conn.execute(
                "SELECT clip_id, correct_n, total_n, relistened, duration_sec, submitted_at,"
                " (CASE WHEN length(COALESCE(note_audio_b64, '')) > 0 THEN 1 ELSE 0 END) AS has_note_audio,"
                " COALESCE(note_sec, 0) AS note_sec,"
                " COALESCE(note_recorded_at, '') AS note_recorded_at"
                " FROM fce_listen_attempts WHERE user = ?",
                (user,),
            ).fetchall()
        done_map = {r["clip_id"]: dict(r) for r in att_rows}
        allowed = None if role == "teacher" else self.assigned_ids(user)
        out = []
        for r in clip_rows:
            c = _row_to_clip(r)
            cid = c["id"]
            if role != "teacher" and not c["enabled"]:
                continue
            if allowed is not None and cid not in allowed:
                continue
            att = done_map.get(cid)
            out.append({
                "id": cid,
                "test_id": c["test_id"],
                "part": c["part"],
                "clip_no": c["clip_no"],
                "ord": c["ord"],
                "title": c["title"],
                "duration_sec": c["duration_sec"],
                "question_count": len(c["questions"]),
                "has_audio": self.audio_path(cid).is_file(),
                "enabled": c["enabled"],
                "done": att is not None,
                "relistened": bool(att["relistened"]) if att else False,
                "has_note_audio": bool(att["has_note_audio"]) if att else False,
                "note_sec": int(att["note_sec"] or 0) if att else 0,
                "note_recorded_at": att["note_recorded_at"] if att else "",
                "correct_n": att["correct_n"] if att else 0,
                "total_n": att["total_n"] if att else len(c["questions"]),
                "submitted_at": att["submitted_at"] if att else None,
            })
        return {
            "user": user,
            "assigned_only": role != "teacher",
            "total": len(out),
            "done_count": sum(1 for x in out if x["done"]),
            "relistened_count": sum(1 for x in out if x["relistened"]),
            "items": out,
        }

    def get_clip(self, user: str, clip_id: str, role: str = "student") -> Optional[dict]:
        with self._connect() as conn:
            r = conn.execute(
                "SELECT * FROM fce_listen_clips WHERE id = ?", (clip_id,)
            ).fetchone()
            if not r:
                return None
            if role != "teacher":
                if not r["enabled"] or clip_id not in self.assigned_ids(user):
                    raise PermissionError("该片段尚未排入你的周计划，排课后开放")
            row = conn.execute(
                "SELECT answers_json, correct_n, total_n, relistened, duration_sec, submitted_at,"
                " (CASE WHEN length(COALESCE(note_audio_b64, '')) > 0 THEN 1 ELSE 0 END) AS has_note_audio,"
                " COALESCE(note_sec, 0) AS note_sec,"
                " COALESCE(note_recorded_at, '') AS note_recorded_at"
                " FROM fce_listen_attempts WHERE user = ? AND clip_id = ?",
                (user, clip_id),
            ).fetchone()
        c = _row_to_clip(r)
        attempt = None
        if row:
            attempt = {
                "answers": json.loads(row["answers_json"] or "{}"),
                "correct_n": row["correct_n"],
                "total_n": row["total_n"],
                "relistened": bool(row["relistened"]),
                "has_note_audio": bool(row["has_note_audio"]),
                "note_sec": int(row["note_sec"] or 0),
                "note_recorded_at": row["note_recorded_at"] or "",
                "duration_sec": row["duration_sec"],
                "submitted_at": row["submitted_at"],
            }
        reveal = bool(attempt) or role == "teacher"
        qs = []
        for q in c["questions"]:
            if reveal:
                qs.append(q)
            else:
                qs.append({k: v for k, v in q.items() if k not in ("answer", "explain")})
        return {
            "id": c["id"],
            "test_id": c["test_id"],
            "part": c["part"],
            "clip_no": c["clip_no"],
            "ord": c["ord"],
            "title": c["title"],
            "source_audio": c["source_audio"] if role == "teacher" else "",
            "start_sec": c["start_sec"] if role == "teacher" else 0,
            "end_sec": c["end_sec"] if role == "teacher" else 0,
            "duration_sec": c["duration_sec"],
            "has_audio": self.audio_path(c["id"]).is_file(),
            "enabled": c["enabled"],
            "transcript": c["transcript"] if reveal else "",
            "answer_spans": c["answer_spans"] if reveal else [],
            "trap_spans": c["trap_spans"] if reveal else [],
            "trap_note": c["trap_note"] if reveal else "",
            "paraphrases": c["paraphrases"] if reveal else [],
            "questions": qs,
            "attempt": attempt,
        }

    def check_audio_access(self, user: str, clip_id: str, role: str = "student") -> Path:
        with self._connect() as conn:
            r = conn.execute(
                "SELECT id, enabled FROM fce_listen_clips WHERE id = ?", (clip_id,)
            ).fetchone()
        if not r:
            raise FileNotFoundError("片段不存在")
        if role != "teacher":
            if not r["enabled"] or clip_id not in self.assigned_ids(user):
                raise PermissionError("该片段尚未排入你的周计划，排课后开放")
        path = self.audio_path(clip_id)
        if not path.is_file():
            raise FileNotFoundError("音频切片尚未生成")
        return path

    def submit(self, user: str, clip_id: str, answers: dict,
               duration_sec: int = 0, role: str = "student") -> dict:
        with self._connect() as conn:
            r = conn.execute(
                "SELECT * FROM fce_listen_clips WHERE id = ?", (clip_id,)
            ).fetchone()
        if not r:
            raise ValueError("片段不存在")
        if role != "teacher":
            if not r["enabled"] or clip_id not in self.assigned_ids(user):
                raise PermissionError("该片段尚未排入你的周计划，排课后开放")
        c = _row_to_clip(r)
        qs = c["questions"]
        ans_map = answers if isinstance(answers, dict) else {}
        correct_n = 0
        details = []
        for q in qs:
            qid = str(q["id"])
            if q.get("type") == "gapFill":
                got = str(ans_map.get(qid, "") or "").strip()
                exp = str(q.get("answer", "")).strip()
                ok = _gap_match(got, exp)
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
            prev = conn.execute(
                "SELECT relistened, note_audio_b64, note_mime, note_sec, note_recorded_at"
                " FROM fce_listen_attempts WHERE user = ? AND clip_id = ?",
                (user, clip_id),
            ).fetchone()
            prev_rel = int(prev["relistened"]) if prev else 0
            prev_nb64 = prev["note_audio_b64"] if prev else ""
            prev_nmime = prev["note_mime"] if prev else ""
            prev_nsec = int(prev["note_sec"] or 0) if prev else 0
            prev_nts = prev["note_recorded_at"] if prev else ""
            conn.execute(
                "INSERT OR REPLACE INTO fce_listen_attempts"
                " (user, clip_id, answers_json, correct_n, total_n, relistened, duration_sec,"
                "  submitted_at, note_audio_b64, note_mime, note_sec, note_recorded_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (user, clip_id, json.dumps(ans_map, ensure_ascii=False),
                 correct_n, len(qs), prev_rel, dur, now,
                 prev_nb64, prev_nmime, prev_nsec, prev_nts),
            )
        return {
            "clip_id": clip_id,
            "correct_n": correct_n,
            "total_n": len(qs),
            "score": round(100 * correct_n / max(1, len(qs))),
            "relistened": bool(prev_rel),
            "has_note_audio": bool(prev_nb64),
            "note_sec": prev_nsec,
            "note_recorded_at": prev_nts,
            "duration_sec": dur,
            "submitted_at": now,
            "transcript": c["transcript"],
            "answer_spans": c["answer_spans"],
            "trap_spans": c["trap_spans"],
            "trap_note": c["trap_note"],
            "paraphrases": c["paraphrases"],
            "questions": details,
        }

    def mark_relistened(self, user: str, clip_id: str, role: str = "student") -> dict:
        if role != "teacher" and clip_id not in self.assigned_ids(user):
            raise PermissionError("该片段尚未排入你的周计划，排课后开放")
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE fce_listen_attempts SET relistened = 1 WHERE user = ? AND clip_id = ?",
                (user, clip_id),
            )
            if cur.rowcount == 0:
                raise ValueError("请先盲听交卷后再完成复听打卡")
        return {"clip_id": clip_id, "relistened": True}

    def submit_note_audio(
        self,
        user: str,
        clip_id: str,
        *,
        audio_b64: str,
        mime: str = "audio/webm",
        duration_sec: int = 0,
        role: str = "student",
    ) -> dict:
        """提交「干扰项避坑解析 + 同义替换对照」朗读录音，强化记忆。"""
        if role != "teacher" and clip_id not in self.assigned_ids(user):
            raise PermissionError("该片段尚未排入你的周计划，排课后开放")
        raw = (audio_b64 or "").strip()
        if not raw:
            raise ValueError("录音内容为空")
        if len(raw) > MAX_AUDIO_B64:
            raise ValueError("录音文件过大，请控制在 5 分钟以内")
        try:
            base64.b64decode(raw, validate=True)
        except Exception as e:
            raise ValueError(f"录音编码无效: {e}")
        b64_out, mime_out = transcode_for_safari(raw, mime or "audio/webm")
        sec = max(1, min(600, int(duration_sec or 1)))
        now = now_cn().isoformat(timespec="seconds")
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE fce_listen_attempts"
                " SET note_audio_b64 = ?, note_mime = ?, note_sec = ?, note_recorded_at = ?"
                " WHERE user = ? AND clip_id = ?",
                (b64_out, mime_out, sec, now, user, clip_id),
            )
            if cur.rowcount == 0:
                raise ValueError("请先盲听交卷，展开拆坑解析后再提交朗读录音")
        return {
            "clip_id": clip_id,
            "has_note_audio": True,
            "note_sec": sec,
            "note_recorded_at": now,
        }

    def get_note_audio(self, user: str, clip_id: str) -> tuple[bytes, str]:
        with self._connect() as conn:
            r = conn.execute(
                "SELECT note_audio_b64, note_mime FROM fce_listen_attempts"
                " WHERE user = ? AND clip_id = ?",
                (user, clip_id),
            ).fetchone()
        if not r or not r["note_audio_b64"]:
            raise FileNotFoundError("暂无拆坑朗读录音")
        return base64.b64decode(r["note_audio_b64"]), (r["note_mime"] or "audio/mpeg")

    def list_note_recordings(self, user: Optional[str] = None, limit: int = 80) -> list[dict]:
        clauses = []
        params: list = []
        if user:
            clauses.append("a.user = ?")
            params.append(user)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = (
            "SELECT a.user, a.clip_id, a.correct_n, a.total_n, a.relistened,"
            " a.duration_sec, a.submitted_at,"
            " (CASE WHEN length(COALESCE(a.note_audio_b64, '')) > 0 THEN 1 ELSE 0 END) AS has_note_audio,"
            " COALESCE(a.note_sec, 0) AS note_sec,"
            " COALESCE(a.note_recorded_at, '') AS note_recorded_at,"
            " c.title, c.test_id, c.part"
            " FROM fce_listen_attempts a"
            " LEFT JOIN fce_listen_clips c ON c.id = a.clip_id"
            f"{where}"
            " ORDER BY COALESCE(NULLIF(a.note_recorded_at, ''), a.submitted_at) DESC"
            " LIMIT ?"
        )
        params.append(max(1, min(200, int(limit or 80))))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            {
                "user": r["user"],
                "clip_id": r["clip_id"],
                "title": r["title"] or r["clip_id"],
                "test_id": int(r["test_id"] or 1),
                "part": int(r["part"] or 1),
                "correct_n": int(r["correct_n"] or 0),
                "total_n": int(r["total_n"] or 0),
                "relistened": bool(r["relistened"]),
                "has_note_audio": bool(r["has_note_audio"]),
                "note_sec": int(r["note_sec"] or 0),
                "note_recorded_at": r["note_recorded_at"] or "",
                "submitted_at": r["submitted_at"] or "",
            }
            for r in rows
        ]

    def create_clip(self, data: dict) -> dict:
        title = str(data.get("title") or "").strip()[:160]
        if not title:
            raise ValueError("片段标题不能为空")
        cid = str(data.get("id") or f"clip_{uuid.uuid4().hex[:8]}").strip()[:40]
        test_id = max(1, min(99, int(data.get("test_id") or 1)))
        part = max(1, min(4, int(data.get("part") or 1)))
        clip_no = max(1, min(99, int(data.get("clip_no") or 1)))
        ord_n = max(1, min(999, int(data.get("ord") or 99)))
        source_audio = str(data.get("source_audio") or "").strip()[:120]
        start_sec = max(0.0, float(data.get("start_sec") or 0))
        end_sec = max(0.0, float(data.get("end_sec") or 0))
        dur = int(data.get("duration_sec") or (round(end_sec - start_sec) if end_sec > start_sec else 40))
        transcript = str(data.get("transcript") or "").strip()
        answer_spans = _normalize_spans(data.get("answer_spans"))
        trap_spans = _normalize_spans(data.get("trap_spans"))
        trap_note = str(data.get("trap_note") or "").strip()
        paraphrases = _normalize_paraphrases(data.get("paraphrases"))
        questions = _normalize_questions(data.get("questions"))
        enabled = 1 if data.get("enabled", True) else 0
        now = now_cn().isoformat(timespec="seconds")

        if data.get("reslice") and source_audio and end_sec > start_sec:
            new_dur = _reslice_audio(cid, source_audio, start_sec, end_sec)
            if new_dur:
                dur = new_dur

        with self._connect() as conn:
            conn.execute(
                "INSERT INTO fce_listen_clips"
                " (id, test_id, part, clip_no, ord, title, source_audio, start_sec, end_sec,"
                "  duration_sec, transcript, answer_spans_json, trap_spans_json, trap_note,"
                "  paraphrases_json, questions_json, enabled, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (cid, test_id, part, clip_no, ord_n, title, source_audio, start_sec, end_sec,
                 dur, transcript,
                 json.dumps(answer_spans, ensure_ascii=False),
                 json.dumps(trap_spans, ensure_ascii=False),
                 trap_note,
                 json.dumps(paraphrases, ensure_ascii=False),
                 json.dumps(questions, ensure_ascii=False),
                 enabled, now),
            )
            r = conn.execute("SELECT * FROM fce_listen_clips WHERE id = ?", (cid,)).fetchone()
        return _row_to_clip(r)

    def update_clip(self, clip_id: str, data: dict) -> dict:
        with self._connect() as conn:
            old = conn.execute("SELECT * FROM fce_listen_clips WHERE id = ?", (clip_id,)).fetchone()
            if not old:
                raise ValueError("片段不存在")
        prev = _row_to_clip(old)
        title = str(data.get("title") if "title" in data else prev["title"]).strip()[:160]
        if not title:
            raise ValueError("片段标题不能为空")
        test_id = max(1, min(99, int(data.get("test_id", prev["test_id"]))))
        part = max(1, min(4, int(data.get("part", prev["part"]))))
        clip_no = max(1, min(99, int(data.get("clip_no", prev["clip_no"]))))
        ord_n = max(1, min(999, int(data.get("ord", prev["ord"]))))
        source_audio = str(data.get("source_audio", prev["source_audio"]) or "").strip()[:120]
        start_sec = max(0.0, float(data.get("start_sec", prev["start_sec"])))
        end_sec = max(0.0, float(data.get("end_sec", prev["end_sec"])))
        dur = int(data.get("duration_sec", prev["duration_sec"]))
        transcript = str(data.get("transcript", prev["transcript"]) or "").strip()
        answer_spans = _normalize_spans(data.get("answer_spans")) if "answer_spans" in data else prev["answer_spans"]
        trap_spans = _normalize_spans(data.get("trap_spans")) if "trap_spans" in data else prev["trap_spans"]
        trap_note = str(data.get("trap_note", prev["trap_note"]) or "").strip()
        paraphrases = _normalize_paraphrases(data.get("paraphrases")) if "paraphrases" in data else prev["paraphrases"]
        questions = _normalize_questions(data.get("questions")) if "questions" in data else prev["questions"]
        enabled = 1 if data.get("enabled", prev["enabled"]) else 0
        now = now_cn().isoformat(timespec="seconds")

        if data.get("reslice") and source_audio and end_sec > start_sec:
            new_dur = _reslice_audio(clip_id, source_audio, start_sec, end_sec)
            if new_dur:
                dur = new_dur

        with self._connect() as conn:
            conn.execute(
                "UPDATE fce_listen_clips SET test_id=?, part=?, clip_no=?, ord=?, title=?,"
                " source_audio=?, start_sec=?, end_sec=?, duration_sec=?, transcript=?,"
                " answer_spans_json=?, trap_spans_json=?, trap_note=?, paraphrases_json=?,"
                " questions_json=?, enabled=?, updated_at=? WHERE id=?",
                (test_id, part, clip_no, ord_n, title, source_audio, start_sec, end_sec, dur,
                 transcript,
                 json.dumps(answer_spans, ensure_ascii=False),
                 json.dumps(trap_spans, ensure_ascii=False),
                 trap_note,
                 json.dumps(paraphrases, ensure_ascii=False),
                 json.dumps(questions, ensure_ascii=False),
                 enabled, now, clip_id),
            )
            r = conn.execute("SELECT * FROM fce_listen_clips WHERE id = ?", (clip_id,)).fetchone()
        return _row_to_clip(r)

    def delete_clip(self, clip_id: str) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM fce_listen_clips WHERE id = ?", (clip_id,))
            conn.execute("DELETE FROM fce_listen_attempts WHERE clip_id = ?", (clip_id,))
            return cur.rowcount
