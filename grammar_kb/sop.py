"""FCE 做题 SOP 错题断点贴标 + 教师端 5 大原子能力覆盖率审计。

表 sop_error_tags 存 fce.db：
- 学生交卷后对错题做 10 秒三分类贴标（process=没按步骤 / knowledge=词句不认识 / trap=掉进干扰坑）；
- 教师端 audit() 自动汇总近 N 天 FCE 真题、Non-Fiction、听力微精听、语用微操（固定搭配/词形变形）的
  真实做题数据与断点贴标，输出 5 大原子能力覆盖率/错题占比预警与定向补丁建议。
"""
from __future__ import annotations

from datetime import timedelta
from typing import Optional

from . import dbreg
from .clock import now_cn

SCHEMA = """
CREATE TABLE IF NOT EXISTS sop_error_tags (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user         TEXT NOT NULL,
    source       TEXT NOT NULL,
    item_key     TEXT NOT NULL,
    atomic_skill TEXT NOT NULL,
    break_type   TEXT NOT NULL,
    trap_tag     TEXT NOT NULL DEFAULT '',
    prompt_text  TEXT NOT NULL DEFAULT '',
    note         TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL,
    UNIQUE(user, source, item_key)
);
"""

ATOMIC_SKILLS = [
    {
        "id": "collocation",
        "label": "高频搭配与短语动词",
        "parts": "UOE Part 1 / 2 / 4",
        "patch_route": "uoeDrillAdmin",
        "patch_label": "排入「固定搭配与短语动词」微训练",
    },
    {
        "id": "wordform",
        "label": "词法变形与功能词",
        "parts": "UOE Part 2 / 3 / 4",
        "patch_route": "uoeDrillAdmin",
        "patch_label": "排入「词形变形高频微训练」",
    },
    {
        "id": "cohesion",
        "label": "语篇衔接与逻辑信号",
        "parts": "Reading P6 · Listening P1 / P4",
        "patch_route": "microListenAdmin",
        "patch_label": "排入听力 Part 1 / 4 微切片练转折与改口",
    },
    {
        "id": "paraphrase",
        "label": "同义替换（Paraphrasing）",
        "parts": "Reading P5 / P7 · Listening P3 / P4",
        "patch_route": "microListenAdmin",
        "patch_label": "排入听力 Part 3 微切片 + Non-Fiction 精读",
    },
    {
        "id": "listening_spell",
        "label": "听辨预测与精确拼写",
        "parts": "Listening Part 2",
        "patch_route": "microListenAdmin",
        "patch_label": "排入听力 Part 2 填空微切片卡拼写单复数",
    },
]

VALID_SKILLS = {s["id"] for s in ATOMIC_SKILLS}

BREAK_TYPES = {
    "process": "没按步骤（流程违规）",
    "knowledge": "词句不认识（知识盲区）",
    "trap": "掉进干扰坑（陷阱中招）",
}


def _fce_part_to_skill(paper: str, part: int) -> str:
    p = str(paper or "").lower()
    if "listening" in p:
        if part == 2:
            return "listening_spell"
        if part == 3:
            return "paraphrase"
        return "cohesion"
    if "reading" in p or "use of english" in p:
        if part == 1:
            return "collocation"
        if part in (2, 3, 4):
            return "wordform"
        if part == 6:
            return "cohesion"
        return "paraphrase"
    return "paraphrase"


class SopStore:
    """SOP 错题断点贴标与教师端 5 大原子能力审计。"""

    def __init__(self, fce_db_path: Optional[str] = None):
        self.db_path = fce_db_path or dbreg.fce_db_path()
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def _connect(self):
        return dbreg.connect(self.db_path)

    def save_tag(
        self,
        user: str,
        source: str,
        item_key: str,
        atomic_skill: str,
        break_type: str,
        trap_tag: str = "",
        prompt_text: str = "",
        note: str = "",
    ) -> dict:
        src = str(source or "").strip()[:32]
        key = str(item_key or "").strip()[:80]
        skill = str(atomic_skill or "paraphrase").strip()
        if skill not in VALID_SKILLS:
            skill = "paraphrase"
        bt = str(break_type or "").strip()
        if bt not in BREAK_TYPES:
            raise ValueError("断点类型必须为 process / knowledge / trap")
        if not src or not key:
            raise ValueError("source 与 item_key 不能为空")
        now = now_cn().isoformat(timespec="seconds")
        tt = str(trap_tag or "").strip()[:32]
        pt = str(prompt_text or "").strip()[:200]
        nt = str(note or "").strip()[:240]
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO sop_error_tags"
                " (user, source, item_key, atomic_skill, break_type, trap_tag, prompt_text, note, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (user, src, key, skill, bt, tt, pt, nt, now),
            )
        return {
            "user": user,
            "source": src,
            "item_key": key,
            "atomic_skill": skill,
            "break_type": bt,
            "trap_tag": tt,
            "prompt_text": pt,
            "note": nt,
            "created_at": now,
        }

    def list_tags(self, user: str, source: Optional[str] = None, prefix: Optional[str] = None) -> list[dict]:
        clauses = ["user = ?"]
        params: list = [user]
        if source:
            clauses.append("source = ?")
            params.append(source)
        if prefix:
            clauses.append("item_key LIKE ?")
            params.append(f"{prefix}%")
        sql = (
            "SELECT id, user, source, item_key, atomic_skill, break_type, trap_tag,"
            " prompt_text, note, created_at FROM sop_error_tags"
            f" WHERE {' AND '.join(clauses)} ORDER BY created_at DESC LIMIT 200"
        )
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def audit(self, user: str, days: int = 28) -> dict:
        days = max(7, min(180, int(days or 28)))
        since = (now_cn() - timedelta(days=days)).isoformat(timespec="seconds")
        since_date = since[:10]

        stats = {
            s["id"]: {
                "id": s["id"],
                "label": s["label"],
                "parts": s["parts"],
                "patch_route": s["patch_route"],
                "patch_label": s["patch_label"],
                "total_q": 0,
                "correct_q": 0,
                "wrong_q": 0,
                "sources": {},
            }
            for s in ATOMIC_SKILLS
        }

        def add_stat(skill_id: str, total_q: int, correct_q: int, src_name: str):
            if skill_id not in stats or total_q <= 0:
                return
            st = stats[skill_id]
            st["total_q"] += total_q
            st["correct_q"] += max(0, min(total_q, correct_q))
            st["wrong_q"] += max(0, total_q - correct_q)
            st["sources"][src_name] = st["sources"].get(src_name, 0) + total_q

        with self._connect() as conn:
            tables = {
                r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }

            # 1) FCE 真题提交（fce_submission 自带 paper / part / created_at）
            if "fce_submission" in tables:
                rows = conn.execute(
                    "SELECT paper, part, auto_score, total, created_at"
                    " FROM fce_submission"
                    " WHERE user = ? AND created_at >= ? AND total > 0",
                    (user, since_date),
                ).fetchall()
                for r in rows:
                    sk = _fce_part_to_skill(r["paper"], int(r["part"] or 0))
                    add_stat(sk, int(r["total"] or 0), int(r["auto_score"] or 0), "FCE真题")

            # 2) Non-Fiction 精读
            if "nonfiction_attempts" in tables:
                rows = conn.execute(
                    "SELECT correct_n, total_n FROM nonfiction_attempts"
                    " WHERE user = ? AND submitted_at >= ? AND total_n > 0",
                    (user, since_date),
                ).fetchall()
                for r in rows:
                    add_stat("paraphrase", int(r["total_n"] or 0), int(r["correct_n"] or 0), "Non-Fiction")

            # 3) FCE 听力微精听
            if "fce_listen_attempts" in tables and "fce_listen_clips" in tables:
                rows = conn.execute(
                    "SELECT c.part, a.correct_n, a.total_n"
                    " FROM fce_listen_attempts a"
                    " JOIN fce_listen_clips c ON c.id = a.clip_id"
                    " WHERE a.user = ? AND a.submitted_at >= ? AND a.total_n > 0",
                    (user, since_date),
                ).fetchall()
                for r in rows:
                    part = int(r["part"] or 1)
                    sk = "listening_spell" if part == 2 else ("paraphrase" if part == 3 else "cohesion")
                    add_stat(sk, int(r["total_n"] or 0), int(r["correct_n"] or 0), "听力微精听")

            # 4) 语用微操（固定搭配 / 词形变形）
            if "uoe_drill_attempts" in tables and "uoe_drill_sets" in tables:
                rows = conn.execute(
                    "SELECT s.category, a.correct_n, a.total_n"
                    " FROM uoe_drill_attempts a"
                    " JOIN uoe_drill_sets s ON s.id = a.set_id"
                    " WHERE a.user = ? AND a.submitted_at >= ? AND a.total_n > 0",
                    (user, since_date),
                ).fetchall()
                for r in rows:
                    cat = str(r["category"] or "collocation")
                    sk = "wordform" if cat == "wordform" else "collocation"
                    label = "词形微训练" if sk == "wordform" else "固定搭配"
                    add_stat(sk, int(r["total_n"] or 0), int(r["correct_n"] or 0), label)

            # 5) 错题 SOP 断点贴标
            tag_rows = conn.execute(
                "SELECT id, source, item_key, atomic_skill, break_type, trap_tag,"
                " prompt_text, note, created_at FROM sop_error_tags"
                " WHERE user = ? AND created_at >= ? ORDER BY created_at DESC",
                (user, since_date),
            ).fetchall()

        total_wrong = sum(st["wrong_q"] for st in stats.values())
        skills_out = []
        for s in ATOMIC_SKILLS:
            st = stats[s["id"]]
            tot = st["total_q"]
            cor = st["correct_q"]
            wrg = st["wrong_q"]
            acc = round(100 * cor / tot) if tot > 0 else None
            w_share = round(100 * wrg / total_wrong) if total_wrong > 0 else 0
            coverage_gap = tot == 0
            high_error = (total_wrong >= 3 and w_share >= 30) or (tot >= 4 and (acc or 0) < 65)
            status = "gap" if coverage_gap else ("alert" if high_error else "ok")
            if coverage_gap:
                advice = f"近 {days} 天暂无练习覆盖，建议下周{st['patch_label']}。"
            elif high_error:
                advice = f"错题占比 {w_share}%（正确率 {acc}%），建议接下来 2 周打定向补丁：{st['patch_label']}。"
            else:
                advice = f"覆盖正常（正确率 {acc}%），保持当前节奏即可。"
            skills_out.append({
                **st,
                "accuracy": acc,
                "wrong_share": w_share,
                "status": status,
                "advice": advice,
            })

        break_counts = {"process": 0, "knowledge": 0, "trap": 0}
        trap_counts: dict[str, int] = {}
        recent_tags = []
        for r in tag_rows:
            bt = r["break_type"]
            if bt in break_counts:
                break_counts[bt] += 1
            tt = (r["trap_tag"] or "").strip()
            if tt:
                trap_counts[tt] = trap_counts.get(tt, 0) + 1
            if len(recent_tags) < 25:
                recent_tags.append(dict(r))

        tag_total = sum(break_counts.values())
        break_summary = [
            {
                "id": k,
                "label": BREAK_TYPES[k],
                "count": break_counts[k],
                "pct": round(100 * break_counts[k] / tag_total) if tag_total > 0 else 0,
            }
            for k in ("process", "knowledge", "trap")
        ]

        if tag_total == 0:
            top_diagnosis = "尚无错题断点贴标记录：孩子在 Non-Fiction、听力微精听、语用微操或 FCE 真题交卷后点选错因，此处会自动汇总。"
        else:
            top_bt = max(break_counts, key=lambda k: break_counts[k])
            if top_bt == "process":
                top_diagnosis = "主要丢分在「没按步骤（流程违规）」：不是不会，而是抢交卷或漏查单复数/词数，下周重点盯交卷前口诀自查，无需盲目加题量。"
            elif top_bt == "knowledge":
                top_diagnosis = "主要丢分在「词句不认识（知识盲区）」：固定搭配、词形变化或核心词不足，建议优先补「固定搭配」与「词形变形高频微训练」。"
            else:
                top_diagnosis = "主要丢分在「掉进干扰坑（陷阱中招）」：容易被原词复现或先说后改口带偏，建议多排「听力微精听」与「Non-Fiction」拆坑。"

        return {
            "user": user,
            "days": days,
            "since": since_date,
            "total_wrong": total_wrong,
            "skills": skills_out,
            "tag_total": tag_total,
            "breakpoints": break_summary,
            "trap_tags": sorted(
                [{"tag": k, "count": v} for k, v in trap_counts.items()],
                key=lambda x: -x["count"],
            ),
            "top_diagnosis": top_diagnosis,
            "recent_tags": recent_tags,
        }

    def recent_feedback(self, user: str, days: int = 7) -> dict:
        """汇总当周（周一至周日）所有教师批改反馈（瀑布流时间线），保留原模块直达路径。"""
        today_d = now_cn().date()
        mon = today_d - timedelta(days=today_d.weekday())
        sun = mon + timedelta(days=6)
        since_date = mon.isoformat()
        items: list[dict] = []

        with self._connect() as conn:
            tables = {
                r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }

            # 1) 视频复述 & 句型复述
            if "video_retell" in tables:
                v_titles = {}
                if "video_item" in tables:
                    for vr in conn.execute("SELECT vid, title FROM video_item"):
                        v_titles[str(vr["vid"])] = vr["title"] or str(vr["vid"])
                p_titles = {}
                if "pattern_item" in tables:
                    for pr in conn.execute("SELECT id, lecture, sentence FROM pattern_item"):
                        p_titles[str(pr["id"])] = f"第{pr['lecture']}讲 · {(pr['sentence'] or '')[:36]}"
                rows = conn.execute(
                    "SELECT id, vid, status, teacher_score, teacher_comment, graded_at, created_at, ref_kind"
                    " FROM video_retell"
                    " WHERE user = ? AND (status = 'graded' OR COALESCE(teacher_comment, '') != '' OR teacher_score IS NOT NULL)"
                    " AND COALESCE(NULLIF(graded_at, ''), created_at) >= ?",
                    (user, since_date),
                ).fetchall()
                for r in rows:
                    rk = str(r["ref_kind"] or "")
                    ts = r["graded_at"] or r["created_at"] or ""
                    if rk == "pattern":
                        pid = str(r["vid"] or "").replace("pattern:", "")
                        items.append({
                            "id": f"pat:{r['id']}",
                            "source": "pattern_retell",
                            "category": "句型复述",
                            "title": p_titles.get(pid) or f"句型复述 #{pid}",
                            "score": r["teacher_score"],
                            "comment": (r["teacher_comment"] or "").strip(),
                            "graded_at": ts,
                            "href": "#/timetable",
                        })
                    else:
                        vid = str(r["vid"] or "")
                        items.append({
                            "id": f"vid:{r['id']}",
                            "source": "video_retell",
                            "category": "视频复述",
                            "title": v_titles.get(vid) or vid,
                            "score": r["teacher_score"],
                            "comment": (r["teacher_comment"] or "").strip(),
                            "graded_at": ts,
                            "href": "#/videoStudy",
                        })

            # 2) NCE2 听力跟读批改
            if "nce2_submission" in tables:
                rows = conn.execute(
                    "SELECT id, lesson_id, kind, status, teacher_score, teacher_comment, graded_at, created_at"
                    " FROM nce2_submission"
                    " WHERE user = ? AND (status = 'graded' OR COALESCE(teacher_comment, '') != '' OR teacher_score IS NOT NULL)"
                    " AND COALESCE(NULLIF(graded_at, ''), created_at) >= ?",
                    (user, since_date),
                ).fetchall()
                for r in rows:
                    ts = r["graded_at"] or r["created_at"] or ""
                    items.append({
                        "id": f"nce2:{r['id']}",
                        "source": "nce2",
                        "category": "NCE2跟读",
                        "title": f"NCE2 第 {r['lesson_id']} 课（{'跟读' if r['kind'] == 'shadow' else '精听'}）",
                        "score": r["teacher_score"],
                        "comment": (r["teacher_comment"] or "").strip(),
                        "graded_at": ts,
                        "href": "#/nce2",
                    })

            # 3) FCE 真题教师批改/评语
            if "fce_submission" in tables:
                rows = conn.execute(
                    "SELECT id, test_id, paper, part, auto_score, total, status, teacher_score, teacher_comment, created_at"
                    " FROM fce_submission"
                    " WHERE user = ? AND (status = 'graded' OR COALESCE(teacher_comment, '') != '' OR teacher_score IS NOT NULL)"
                    " AND created_at >= ?",
                    (user, since_date),
                ).fetchall()
                for r in rows:
                    score_val = r["teacher_score"] if r["teacher_score"] is not None else (
                        f"{r['auto_score']}/{r['total']}" if r["total"] else None
                    )
                    items.append({
                        "id": f"fce:{r['id']}",
                        "source": "fce",
                        "category": "FCE真题",
                        "title": f"Test {r['test_id']} · {r['paper']} Part {r['part']}",
                        "score": score_val,
                        "comment": (r["teacher_comment"] or "").strip(),
                        "graded_at": r["created_at"] or "",
                        "href": "#/fcePapers",
                    })

            # 4) 朗读录音批改（如有）
            if "reading_recordings" in tables:
                rows = conn.execute(
                    "SELECT id, article_id, status, teacher_score, teacher_comment, graded_at, created_at"
                    " FROM reading_recordings"
                    " WHERE user = ? AND (status = 'graded' OR COALESCE(teacher_comment, '') != '' OR teacher_score IS NOT NULL)"
                    " AND COALESCE(NULLIF(graded_at, ''), created_at) >= ?",
                    (user, since_date),
                ).fetchall()
                for r in rows:
                    ts = r["graded_at"] or r["created_at"] or ""
                    items.append({
                        "id": f"read:{r['id']}",
                        "source": "reading_rec",
                        "category": "朗读批改",
                        "title": f"朗读作品 #{r['article_id']}",
                        "score": r["teacher_score"],
                        "comment": (r["teacher_comment"] or "").strip(),
                        "graded_at": ts,
                        "href": "#/timetable",
                    })

            # 5) FCE 口写 · 思维表达批改
            if "think_submissions" in tables:
                rows = conn.execute(
                    "SELECT s.id, s.item_id, s.speak_score, s.write_score, s.comment,"
                    " s.rewrite_note, s.graded_at, i.title, i.level"
                    " FROM think_submissions s"
                    " LEFT JOIN think_items i ON i.id = s.item_id"
                    " WHERE s.user = ? AND COALESCE(s.graded_at, '') != ''"
                    " AND s.graded_at >= ?",
                    (user, since_date),
                ).fetchall()
                for r in rows:
                    sc_parts = []
                    if r["speak_score"] is not None:
                        sc_parts.append(f"口{r['speak_score']}")
                    if r["write_score"] is not None:
                        sc_parts.append(f"写{r['write_score']}")
                    score_txt = " / ".join(sc_parts)
                    cmt = (r["comment"] or "").strip()
                    if r["rewrite_note"]:
                        cmt = (cmt + "\n" if cmt else "") + f"【B2改写参考】{r['rewrite_note'].strip()}"
                    lv = r["level"] or 1
                    items.append({
                        "id": f"think:{r['id']}",
                        "source": "fce_think",
                        "category": f"思维表达 Lv.{lv}",
                        "title": r["title"] or r["item_id"],
                        "score": score_txt,
                        "comment": cmt,
                        "graded_at": r["graded_at"] or "",
                        "href": "#/fceThink",
                    })

        items.sort(key=lambda x: str(x.get("graded_at") or ""), reverse=True)
        return {
            "user": user,
            "week_start": mon.isoformat(),
            "week_end": sun.isoformat(),
            "since": since_date,
            "total": len(items),
            "items": items[:60],
        }
