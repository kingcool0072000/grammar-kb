"""线上周排位验收考：自动组卷（词库 + 微练习题库）、作答判分与错词/错题双回流。"""
from __future__ import annotations

import json
import sqlite3
from typing import Optional

from .. import dbreg
from ..clock import monday_of, now_cn
from .scoring import _exam_window_status, _seed_rng


class ExamMixin:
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
                    recite_store=None, micro_store=None) -> dict:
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
        wrong_micro: list[tuple[int, str]] = []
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
            else:
                if q.get("word"):
                    wrong_words.append(str(q["word"]).lower())
                if qid.startswith("m") and qid[1:].isdigit():
                    wrong_micro.append((int(qid[1:]), raw or "X"))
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

        recycled_questions = 0
        if wrong_micro and micro_store is not None:
            try:
                recycled_questions = micro_store.record_external_wrong(user, wrong_micro)
            except Exception:
                recycled_questions = 0

        return {
            "week_start": ws,
            "score": score,
            "exam_points": score * 4,
            "correct_n": correct_n,
            "total_n": len(qs),
            "duration_sec": dur,
            "recycled_words": recycled,
            "recycled_questions": recycled_questions,
            "questions": review_rows,
        }
