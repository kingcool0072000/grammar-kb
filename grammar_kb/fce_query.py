"""FCE 真题查询层（data/fce.db 只读，配合 server /fce-papers 端点）。

库由 :mod:`grammar_kb.fce_paper` 入库（4 Test × 87 题）；本模块只做读取拼装：
- ``list_papers()``：概览（4 套 Test 各 paper 的题数）
- ``get_paper(test_id)``：单套 Test 全部分区 + 题目（选项 JSON 已解为数组，
  答案随题目返回；stem 为空的 RUE P1 题，题干在分区的 passage 里）。
"""
from __future__ import annotations

import json
import re as _re
import sqlite3
from datetime import datetime, timezone as _tz
from pathlib import Path
from typing import Optional

from . import dbreg
from .store_base import add_column, connect, loads_json
from .wordutil import (_FUNCTION_WORDS, _IRREG_FORMS, _lemma_candidates,
                       _vocab_level_map, _vocab_pos_map, _proper_nouns)

# paper 展示顺序与中文名
PAPER_ORDER = [
    "Reading and Use of English",
    "Writing",
    "Listening",
    "Speaking",
]
PAPER_CN = {
    "Reading and Use of English": "读写（Reading and Use of English）",
    "Writing": "写作（Writing）",
    "Listening": "听力（Listening）",
    "Speaking": "口语（Speaking）",
}


class FcePaperStore:
    """fce.db 只读访问。db 不存在时各方法返回空结果（端点给 404/空列表）。"""

    @staticmethod
    def _lookup_lemma_in(word: str, lookup) -> str:
        """lookup(word) → (level, lemma) 的第二返回值（掌握判定用原形）。"""
        return lookup(word)[1]

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or dbreg.fce_db_path()

    def _connect(self):
        return connect(self.db_path, readonly=True)

    def list_papers(self) -> list[dict]:
        """概览：每套 Test 的 paper/part → 题数。库不存在返回 []。"""
        if not Path(self.db_path).exists():
            return []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT test_id, paper, part, COUNT(*) AS n"
                " FROM fce_question GROUP BY test_id, paper, part"
                " ORDER BY test_id, paper, part"
            ).fetchall()
        tests: dict[int, dict] = {}
        for r in rows:
            t = tests.setdefault(
                r["test_id"], {"test_id": r["test_id"], "title": f"Test {r['test_id']}", "papers": {}}
            )
            t["papers"].setdefault(r["paper"], []).append({"part": r["part"], "questions": r["n"]})
        return [tests[k] for k in sorted(tests)]

    def listening_vocab(self, test_id: int, user: str, mastered_getter) -> Optional[list[dict]]:
        """某 Test 的听力预习词表：按 Part 分组的「学生未掌握词」。

        mastered_getter(user) → 已掌握词集合（recite_word_progress）。
        每词带词库级别 + 简明释义（vocab_word gloss），按 (级别, 词序) 排序；
        transcript 未入库的 Part 跳过。返回 [{"part": 1, "words": [...]}, ...]
        或 None（Test 不存在）。
        """
        if not Path(self.db_path).exists():
            return None
        with self._connect() as conn:
            if not conn.execute(
                    "SELECT 1 FROM fce_test WHERE id = ?", (test_id,)).fetchone():
                return None
            cols = {r[1] for r in conn.execute("PRAGMA table_info(fce_section)")}
            if "transcript" not in cols:
                return []
            rows = conn.execute(
                "SELECT part, transcript FROM fce_section"
                " WHERE test_id = ? AND paper = 'Listening' AND transcript != ''"
                " ORDER BY part", (test_id,),
            ).fetchall()
        if not rows:
            return []
        vm = _vocab_level_map()
        pm = _vocab_pos_map()
        # 释义（点击词时前端展示）：vocab_word gloss 第一义项
        gm: dict[str, str] = {}
        try:
            gpath = dbreg.grammar_db_path()
            if Path(gpath).exists():
                with sqlite3.connect(f"file:{gpath}?mode=ro", uri=True) as gconn:
                    for wd, gl in gconn.execute(
                            "SELECT word, gloss FROM vocab_word"):
                        g = (gl or "").split(",")[0].strip()
                        if g:
                            gm[wd] = g
        except sqlite3.Error:
            pass
        mastered = mastered_getter(user) or set()

        def lookup(w: str):
            if w in vm:
                return vm[w], w
            base = _IRREG_FORMS.get(w)
            if base is not None and base in vm:
                return vm[base], base
            for c in _lemma_candidates(w):
                if c in vm:
                    return vm[c], c
            return None, w

        out = []
        for r in rows:
            text = r["transcript"] or ""
            proper = _proper_nouns(text)
            counts: dict[str, int] = {}
            for m in _re.finditer(r"[A-Za-z'’-]+", text):
                lw = m.group(0).lower().replace("’", "'")
                if lw in _FUNCTION_WORDS or lw in proper or len(lw) < 3:
                    continue
                counts[lw] = counts.get(lw, 0) + 1
            # 词形归并：屈折形（invented/freezers）归到原形（invent/freezer），
            # 计数累加——展示与词库/错题本口径一致
            lem: dict[str, dict] = {}
            for lw, freq in counts.items():
                lv, lemma = lookup(lw)
                if lemma in mastered:
                    continue
                e = lem.setdefault(lemma, {"level": lv, "freq": 0,
                                           "pos": (pm.get(lemma) or "") if lemma in vm else "",
                                           "gloss": gm.get(lemma, "")})
                e["freq"] += freq
            words = [{"word": k, **v} for k, v in lem.items()]
            # 排序分三档：L2+ 生词（预习价值最高）→ 库外词 → L0/L1 未掌握
            #（多是自己词表里还没背到的，少量提示即可）；档内高频在前
            def rank(w):
                lv = w["level"]
                if lv is None:
                    return (1, 0, -w["freq"])
                if lv >= 2:
                    return (0, lv, -w["freq"])
                return (2, lv, -w["freq"])
            words.sort(key=rank)
            # 预习量可控：高价值档（L2+/库外）全给，L0/L1 只带前 8 个
            hi = [w for w in words if w["level"] is None or w["level"] >= 2]
            lo = [w for w in words if w["level"] is not None and w["level"] < 2][:8]
            out.append({"part": r["part"],
                        "total": len(counts), "new": len(words),
                        "words": (hi + lo)[:40]})
        return out

    def get_paper(self, test_id: int) -> Optional[dict]:
        """单套 Test：sections + questions（选项转数组、按 paper/part 排序）。"""
        if not Path(self.db_path).exists():
            return None
        with self._connect() as conn:
            test = conn.execute(
                "SELECT id, title FROM fce_test WHERE id = ?", (test_id,)
            ).fetchone()
            if test is None:
                return None
            sections = conn.execute(
                "SELECT id, paper, part, instruction, passage, page_start, page_end"
                " FROM fce_section WHERE test_id = ? ORDER BY ord",
                (test_id,),
            ).fetchall()
            questions = conn.execute(
                "SELECT paper, part, qnum, type, stem, stem2, keyword,"
                " options_json, answer FROM fce_question"
                " WHERE test_id = ? ORDER BY paper, part, qnum",
                (test_id,),
            ).fetchall()

        def paper_rank(p: str) -> tuple[int, str]:
            try:
                return (PAPER_ORDER.index(p), p)
            except ValueError:
                return (len(PAPER_ORDER), p)

        out_sections = []
        for s in sorted(sections, key=lambda s: (paper_rank(s["paper"]), s["part"])):
            d = dict(s)
            d["paper_cn"] = PAPER_CN.get(s["paper"], s["paper"])
            qs = [
                q
                for q in questions
                if q["paper"] == s["paper"] and q["part"] == s["part"]
            ]
            d["questions"] = [_question_out(q) for q in qs]
            out_sections.append(d)
        return {"test_id": test_id, "title": test["title"], "sections": out_sections}


def _question_out(q: sqlite3.Row) -> dict:
    options = loads_json(q["options_json"], {})
    qtype = q["type"] or ""
    ans = clean_ocr_answer_key(qtype, q["answer"] or "")
    return {
        "qnum": q["qnum"],
        "type": qtype,
        "stem": q["stem"] or "",
        "stem2": q["stem2"] or "",
        "keyword": q["keyword"] or "",
        # 选项数组：[["A", "text"], ...] 顺序稳定，前端无需关心 key 序
        "options": sorted(options.items()),
        "answer": ans,
    }

# --------------------------------------------------------------------------- #
# 练习记录 + 自动批改
# --------------------------------------------------------------------------- #

SUBMISSION_SCHEMA = """
CREATE TABLE IF NOT EXISTS fce_submission (
    id          INTEGER PRIMARY KEY,
    user        TEXT NOT NULL,
    test_id     INTEGER NOT NULL,
    paper       TEXT NOT NULL,
    part        INTEGER NOT NULL,
    answers_json TEXT DEFAULT '{}',
    detail_json TEXT DEFAULT '[]',
    auto_score  INTEGER DEFAULT 0,
    total       INTEGER DEFAULT 0,
    status      TEXT DEFAULT 'auto',
    teacher_score  INTEGER,
    teacher_comment TEXT DEFAULT '',
    duration_sec INTEGER,
    created_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_fce_sub_user ON fce_submission(user, created_at);
"""


def _ensure_duration_column(conn: sqlite3.Connection) -> None:
    """老库补列（duration_sec 后加的字段，ALTER 幂等）。"""
    add_column(conn, "fce_submission", "duration_sec",
               "ALTER TABLE fce_submission ADD COLUMN duration_sec INTEGER")

# 字母作答的题型（比对首字母）；作文题型不自动批改
_LETTER_TYPES = {"mcq3", "mcq4", "matchSentence", "matchPerson", "matchOpinion"}
_ESSAY_TYPES = {"essay", "essayOption"}


def _norm_word(s: str) -> str:
    """填空答案归一化：展开常见缩写后去空白/标点，小写。"""
    t = (s or "").lower().replace("’", "'").strip()
    # 常见否定与助动词缩写归一，确保 didn't == did not、would've == would have 等等价
    for pat, rep in (
        (r"\bwon't\b", "will not"),
        (r"\bcan't\b", "cannot"),
        (r"\bshan't\b", "shall not"),
        (r"n't\b", " not"),
        (r"'ve\b", " have"),
        (r"'re\b", " are"),
        (r"'ll\b", " will"),
        (r"\bi'm\b", "i am"),
    ):
        t = _re.sub(pat, rep, t)
    return _re.sub(r"[^a-z0-9]", "", t)


def clean_ocr_answer_key(qtype: str, raw: str) -> str:
    """修复剑桥 FCE 答案库中的 OCR 竖线（|）误识（如孤立 ' l ' 或非主语代词 ' I '）。"""
    s = (raw or "").strip()
    if not s or qtype != "transform":
        return s
    # 1) 两侧带空格的小写孤立 l 必为竖线 |
    s = _re.sub(r"\s+l\s+", " | ", s)
    # 2) 特例：WISH I had / 'd / paid (more) 中第二个 / 实为 |
    s = _re.sub(r"(WISH\s+I\s+had\s*/\s*'d)\s*/\s*(paid\b)", r"\1 | \2", s)
    # 3) 逐个 OR 分支检查：若分支内尚无 |，将非主语位置的孤立大写 I 还原为 |
    branches = _re.split(r"\bOR\b", s)
    fixed_branches = []
    for br in branches:
        b = br.strip()
        if "|" not in b:
            # 真正代词 I 只出现在分支开头、WISH 后、/ 后
            b = _re.sub(r"(?<!^)(?<!WISH)(?<!/)\s+I\s+", " | ", b)
            # 清理多余空格
            b = _re.sub(r"\s{2,}", " ", b).strip()
        fixed_branches.append(b)
    return " OR ".join(fixed_branches)


def clean_db_answer_keys(db_path: Optional[str] = None) -> int:
    """幂等清洗 fce.db 中 fce_question 表的 OCR 竖线误识，返回更新行数。"""
    path = db_path or dbreg.fce_db_path()
    if not Path(path).exists():
        return 0
    updated = 0
    with connect(path) as conn:
        has = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fce_question'"
        ).fetchone()
        if not has:
            return 0
        rows = conn.execute(
            "SELECT id, type, answer FROM fce_question WHERE type = 'transform' AND answer != ''"
        ).fetchall()
        for r in rows:
            cleaned = clean_ocr_answer_key(r["type"], r["answer"])
            if cleaned != r["answer"]:
                conn.execute(
                    "UPDATE fce_question SET answer = ? WHERE id = ?",
                    (cleaned, r["id"]),
                )
                updated += 1
    return updated


def _expand_parens(text: str, max_variants: int = 32) -> list[str]:
    """展开括号可选内容，如 'recording(s)' -> ['recording', 'recordings']，
    'lecturer at (a/the) university' -> 含 '' / 'a' / 'the' 三种。"""
    results = [text]
    for _ in range(5):
        next_res = []
        changed = False
        for item in results:
            m = _re.search(r"\(([^()]*)\)", item)
            if not m:
                next_res.append(item)
                continue
            changed = True
            inner = m.group(1)
            alts = [""] + [p.strip() for p in inner.split("/") if p.strip()]
            for a in alts:
                cand = item[:m.start()] + a + item[m.end():]
                if len(next_res) < max_variants:
                    next_res.append(cand)
        results = next_res
        if not changed:
            break
    return results


def _expand_slash_segment(seg: str, max_variants: int = 64) -> set[str]:
    """展开单个半句/短语内的 '/' 备选（含单双词短语如 'would have / would\\'ve / \\'d have'、
    'put / written'、'did not / didn\\'t'）以及 'd -> had/would 双解，输出归一化字符串集合。"""
    out: set[str] = set()
    for base in _expand_parens(seg):
        # 统一把 ' / ' 紧缩为 '/'，便于按空白与斜杠分组
        compact = _re.sub(r"\s*/\s*", "/", base.strip())
        if "/" not in compact:
            cands = [compact]
        else:
            # 处理多词备选：如 "would have/would've/'d have been/arrived on/in TIME"
            # 先把常见双词助动词粘成单 token（展开后再还原为空格）
            glued = compact
            for multi in (
                "would have", "could have", "should have", "might have", "must have",
                "'d have", "have not", "has not", "had not", "did not", "was not",
                "were not", "is not", "are not", "do not", "does not", "will not",
                "I had", "I would", "I could", "I'd",
            ):
                glued = _re.sub(rf"(?i)\b{_re.escape(multi)}\b", multi.replace(" ", "_"), glued)
            tokens = glued.split()
            cands_toks: list[list[str]] = [[]]
            for tok in tokens:
                opts = [o.replace("_", " ") for o in tok.split("/") if o]
                if not opts:
                    continue
                new_list = []
                for prefix in cands_toks:
                    for o in opts:
                        if len(new_list) < max_variants:
                            new_list.append(prefix + [o])
                cands_toks = new_list
            cands = [" ".join(x) for x in cands_toks]

        for c in cands:
            out.add(_norm_word(c))
            # 'd 既可能是 had 也可能是 would
            if "'d" in c.lower() or "’d" in c.lower():
                c_low = c.lower().replace("’", "'")
                out.add(_norm_word(_re.sub(r"'d\b", " had", c_low)))
                out.add(_norm_word(_re.sub(r"'d\b", " would", c_low)))
    out.discard("")
    return out


def _norm_user_variants(given: str) -> set[str]:
    """将学生输入归一化（同时兼容学生写的 'd 对应 had / would）。"""
    raw = (given or "").lower().replace("’", "'").strip()
    out = {_norm_word(raw)}
    if "'d" in raw:
        out.add(_norm_word(_re.sub(r"'d\b", " had", raw)))
        out.add(_norm_word(_re.sub(r"'d\b", " would", raw)))
    out.discard("")
    return out


def grade_answer_detail(qtype: str, expected: str, given: str) -> dict:
    """细粒度自动判分：
    - transform（Part 4）含 '|' 时满分 2 分（左半句 1 分 + 右半句 1 分），points==2 才算 correct=True；
    - 其余题型满分 1 分。
    """
    cleaned_exp = clean_ocr_answer_key(qtype, expected or "")
    if given is None or not str(given).strip() or not cleaned_exp:
        max_pts = 2 if (qtype == "transform" and "|" in cleaned_exp) else 1
        return {"correct": False, "points": 0, "max_points": max_pts, "expected": cleaned_exp}

    if qtype in _LETTER_TYPES:
        ok = str(given).strip().upper()[:1] == cleaned_exp.strip().upper()[:1]
        return {"correct": ok, "points": 1 if ok else 0, "max_points": 1, "expected": cleaned_exp}

    g_vars = _norm_user_variants(str(given))
    if not g_vars:
        return {"correct": False, "points": 0, "max_points": 1, "expected": cleaned_exp}

    if qtype == "transform":
        has_pipe = "|" in cleaned_exp
        max_pts = 2 if has_pipe else 1
        best_pts = 0
        for alt in _re.split(r"\bOR\b", cleaned_exp):
            alt = alt.strip()
            if not alt:
                continue
            parts = [p.strip() for p in alt.split("|")] if "|" in alt else [alt]
            if len(parts) >= 2:
                left_set = _expand_slash_segment(parts[0])
                right_set = _expand_slash_segment(" ".join(parts[1:]))
                full_set = {l + r for l in left_set for r in right_set}
                if g_vars & full_set:
                    return {"correct": True, "points": 2, "max_points": 2, "expected": cleaned_exp}
                # 半句得分判定：左半句前缀命中 或 右半句后缀命中 各计 1 分（防单半句冒充全对）
                left_hit = any(g.startswith(l) for g in g_vars for l in left_set if l)
                right_hit = any(g.endswith(r) for g in g_vars for r in right_set if r)
                pts = (1 if left_hit else 0) + (1 if right_hit else 0)
                if pts == 2:
                    # 仅当左右拼接长度与作答一致才给满 2 分，中间夹杂错词最多 1 分
                    pts = 1
                best_pts = max(best_pts, pts)
            else:
                full_set = _expand_slash_segment(parts[0])
                if g_vars & full_set:
                    return {"correct": True, "points": max_pts, "max_points": max_pts, "expected": cleaned_exp}
        return {
            "correct": best_pts >= max_pts,
            "points": best_pts,
            "max_points": max_pts,
            "expected": cleaned_exp,
        }

    # cloze / wordFormation / gapFill：按 '/' 或 'OR' 切分备选，再展开每个备选内的括号可选项
    alts: set[str] = set()
    for chunk in _re.split(r"\bOR\b", cleaned_exp):
        # 注意括号内可能含 '/'（如 lecturer at (a/the) university），先展开括号再按 '/' 切分
        for expanded in _expand_parens(chunk):
            for sub in expanded.split("/"):
                n = _norm_word(sub)
                if n:
                    alts.add(n)
    ok = bool(g_vars & alts)
    return {"correct": ok, "points": 1 if ok else 0, "max_points": 1, "expected": cleaned_exp}


def grade_answer(qtype: str, expected: str, given: str) -> bool:
    """单题自动批改布尔接口（向后兼容）：完全答对返回 True。"""
    return bool(grade_answer_detail(qtype, expected, given)["correct"])


class FceSubmissionStore:
    """练习提交（fce.db 同库，独立表；需与 FcePaperStore 同一 db 路径）。"""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or dbreg.fce_db_path()
        with self._connect() as conn:
            conn.executescript(SUBMISSION_SCHEMA)
            _ensure_duration_column(conn)

    def _connect(self):
        return connect(self.db_path)

    def submit(
        self, user: str, test_id: int, paper: str, part: int, answers: dict,
        duration_sec: Optional[int] = None,
    ) -> dict:
        """提交一次大题练习：自动批改并落库，返回记录 + 逐题明细。"""
        with self._connect() as conn:
            qs = conn.execute(
                "SELECT qnum, type, answer FROM fce_question"
                " WHERE test_id=? AND paper=? AND part=? ORDER BY qnum",
                (test_id, paper, part),
            ).fetchall()
        if not qs:
            raise KeyError(f"题目不存在: Test {test_id} {paper} Part {part}")

        is_essay = all(q["type"] in _ESSAY_TYPES for q in qs)
        detail = []
        score = total = 0
        for q in qs:
            given = answers.get(str(q["qnum"]), answers.get(q["qnum"], ""))
            if is_essay:
                continue  # 作文不打分，整单待批改
            if not (q["answer"] or "").strip():
                continue  # 无标准答案的题不计数
            total += 1
            res = grade_answer_detail(q["type"], q["answer"], str(given))
            ok = res["correct"]
            score += 1 if ok else 0
            detail.append({
                "qnum": q["qnum"],
                "given": str(given),
                "expected": res["expected"],
                "correct": ok,
                "points": res["points"],
                "max_points": res["max_points"],
            })

        status = "pending" if is_essay else "auto"
        now = datetime.now(_tz.utc).isoformat(timespec="seconds")
        dur = int(duration_sec) if duration_sec and int(duration_sec) > 0 else None
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO fce_submission (user, test_id, paper, part, answers_json,"
                " detail_json, auto_score, total, status, duration_sec, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (user, test_id, paper, part, json.dumps(answers, ensure_ascii=False),
                 json.dumps(detail, ensure_ascii=False), score, total, status, dur, now),
            )
            row = conn.execute(
                "SELECT * FROM fce_submission WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
        return _sub_out(row)

    def list(self, user: Optional[str] = None, status: Optional[str] = None,
             limit: int = 100) -> list[dict]:
        sql = "SELECT * FROM fce_submission"
        conds, args = [], []
        if user:
            conds.append("user = ?")
            args.append(user)
        if status:
            conds.append("status = ?")
            args.append(status)
        if conds:
            sql += " WHERE " + " AND ".join(conds)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        with self._connect() as conn:
            return [_sub_out(r) for r in conn.execute(sql, args).fetchall()]

    def get(self, sub_id: int) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM fce_submission WHERE id = ?", (sub_id,)
            ).fetchone()
        return _sub_out(row) if row else None

    def grade(self, sub_id: int, teacher_score: Optional[int],
              teacher_comment: str) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id FROM fce_submission WHERE id = ?", (sub_id,)
            ).fetchone()
            if row is None:
                return None
            sets, args = ["status = 'graded'", "teacher_comment = ?"], [teacher_comment or ""]
            if teacher_score is not None:
                sets.append("teacher_score = ?")
                args.append(teacher_score)
            args.append(sub_id)
            conn.execute(
                f"UPDATE fce_submission SET {', '.join(sets)} WHERE id = ?", args
            )
            row = conn.execute(
                "SELECT * FROM fce_submission WHERE id = ?", (sub_id,)
            ).fetchone()
        return _sub_out(row)

    def delete(self, sub_id: int) -> bool:
        """删除一条练习提交（教师清理数据）。"""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM fce_submission WHERE id = ?", (sub_id,))
            return cur.rowcount > 0


def _sub_out(r: sqlite3.Row) -> dict:
    return {
        "id": r["id"], "user": r["user"], "test_id": r["test_id"],
        "paper": r["paper"], "part": r["part"],
        "answers": loads_json(r["answers_json"], {}),
        "detail": loads_json(r["detail_json"], []),
        "auto_score": r["auto_score"], "total": r["total"],
        "status": r["status"],
        "teacher_score": r["teacher_score"], "teacher_comment": r["teacher_comment"],
        "duration_sec": r["duration_sec"],
        "created_at": r["created_at"],
    }
