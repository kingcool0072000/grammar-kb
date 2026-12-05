#!/usr/bin/env python3
"""从 data/fce.db + data/audio/fce/1..4/ 批量构建全部 4 套 FCE 听力微精听切片配置（80 段），
保留已手工精校的 Test 1 Part 1/3/4（17 段）不变，并自动补全：
  - Test 1 Part 2（3 段）
  - Test 2~4 Part 1（24 段）
  - Test 2~4 Part 2（9 段）
  - Test 2~4 Part 3（15 段，精选 4 选 1）
  - Test 2~4 Part 4（12 段）

用法：
    python3 scripts/build_all_fce_clips.py
    python3 scripts/slice_fce_clips.py
"""
from __future__ import annotations

import json
import re
import sqlite3
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "fce.db"
AUDIO_DIR = ROOT / "data" / "audio" / "fce"
CLIPS_JSON = ROOT / "data" / "fce_micro_listen" / "clips.json"

# 手工修正 Test 2~4 Part 3 全部 A-H 选项（修复原 PDF OCR 漏字母/粘字）
P3_OPTIONS = {
    2: {
        "topic": "a family day out at an activity centre",
        "opts": {
            "A": "I bought something useful at the shop.",
            "B": "I've been given a good reason to go back regularly.",
            "C": "I enjoy the idea of being independent of my parents.",
            "D": "I didn't need to take advantage of the help that was available.",
            "E": "I was able to practise a skill I've been learning elsewhere.",
            "F": "I didn't manage to do everything I wanted to do.",
            "G": "I'd be keen to find out more about the place.",
            "H": "I'd like to do the same activity somewhere nearer home.",
        },
    },
    3: {
        "topic": "a new video game",
        "opts": {
            "A": "It's less exciting than a previous version of the same game.",
            "B": "The special effects were what made me interested in it.",
            "C": "The pace of it is rather slow.",
            "D": "It gives players some interesting choices to make.",
            "E": "At first, it's difficult to understand what you have to do.",
            "F": "It's likely to appeal to a different age group.",
            "G": "The later levels introduce some unusual elements.",
            "H": "My friend's better at it than I am.",
        },
    },
    4: {
        "topic": "the sports they take part in",
        "opts": {
            "A": "An injury stopped me doing it for a while.",
            "B": "I'm going to take a special course to improve my skills.",
            "C": "I was surprised how much time I needed for it.",
            "D": "I enjoy competitions more than training.",
            "E": "It has helped me make a lot of new friends.",
            "F": "The weather sometimes spoils my enjoyment.",
            "G": "A member of my family encouraged me to take it up.",
            "H": "My club provides all the equipment I need.",
        },
    },
}

P2_TOPICS = {
    1: "Gorillas（大猩猩研究项目）",
    2: "The History of Chocolate（巧克力的历史）",
    3: "Whale Watching（观鲸之旅）",
    4: "Greenwood Wildlife Centre（非洲野生动物中心）",
}

P4_TOPICS = {
    2: "歌手访谈与巡演经历",
    3: "青年钢琴家 Jack 访谈",
    4: "青年大厨 Roberto 访谈",
}

STOPWORDS = {
    "the", "a", "an", "to", "of", "in", "on", "at", "for", "and", "or", "but",
    "is", "are", "was", "were", "be", "been", "being", "it", "its", "that",
    "this", "with", "from", "by", "as", "about", "they", "them", "their",
    "he", "him", "his", "she", "her", "we", "our", "you", "your", "i", "my",
    "me", "not", "do", "does", "did", "have", "has", "had", "will", "would",
    "could", "should", "can", "what", "which", "who", "how", "when", "where",
    "why", "more", "most", "some", "any", "very", "just", "than", "then",
    "so", "if", "into", "out", "up", "over", "after", "before", "one", "two",
    "get", "got", "make", "made", "go", "going", "went", "been", "there",
    "here", "really", "also", "much", "many", "still", "even", "only", "first",
}


def clean_ocr(text: str) -> str:
    """清理 FCE PDF OCR 常见错字（l've -> I've, | -> I, 多余空行等）。"""
    s = str(text or "")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"\bl've\b", "I've", s)
    s = re.sub(r"\bl'm\b", "I'm", s)
    s = re.sub(r"\bl'd\b", "I'd", s)
    s = re.sub(r"\bl'll\b", "I'll", s)
    s = re.sub(r"\bIwant\b", "I want", s)
    s = re.sub(r"\blenjoy\b", "I enjoy", s)
    s = re.sub(r"\bIenjoy\b", "I enjoy", s)
    s = re.sub(r"\bAtfirst\b", "At first", s)
    s = re.sub(r"\bItwas\b", "It was", s)
    s = re.sub(r"\bIwas\b", "I was", s)
    s = re.sub(r"\bZ0o\b", "zoo", s)
    s = re.sub(r"(?<!\S)\|(?!\S)", "I", s)
    s = re.sub(r"\[pause\]?|lpause|\(The recording is repeated\.?\]?", "", s, flags=re.I)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def detect_silences(path: Path, d: float = 2.0, noise: int = -35,
                    ss: float | None = None, to: float | None = None) -> list[tuple[float, float, float]]:
    cmd = ["ffmpeg", "-hide_banner"]
    if ss is not None:
        cmd += ["-ss", f"{ss:.2f}"]
    if to is not None:
        cmd += ["-to", f"{to:.2f}"]
    cmd += ["-i", str(path), "-af", f"silencedetect=noise={noise}dB:d={d}", "-f", "null", "-"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    out = []
    cur = None
    offset = float(ss or 0.0)
    for line in p.stderr.splitlines():
        m1 = re.search(r"silence_start:\s*([0-9.]+)", line)
        m2 = re.search(r"silence_end:\s*([0-9.]+)\s*\|\s*silence_duration:\s*([0-9.]+)", line)
        if m1:
            cur = float(m1.group(1))
        if m2 and cur is not None:
            out.append((round(offset + cur, 2), round(offset + float(m2.group(1)), 2), round(float(m2.group(2)), 2)))
            cur = None
    return out


def nearest_pause(target: float, pauses: list[tuple[float, float, float]], window: float = 12.0) -> float:
    best = target
    best_score = -1.0
    for s, e, dur in pauses:
        mid = (s + e) / 2.0
        dist = abs(mid - target)
        if dist <= window:
            # 综合考虑距离近 + 停顿长
            score = dur / (1.0 + dist * 0.35)
            if score > best_score:
                best_score = score
                best = mid
    return round(best, 2)


def find_answer_spans(transcript: str, hints: list[str], max_spans: int = 2) -> list[str]:
    """在原文中定位与答案/关键词重合度最高的句子，用于绿底高亮。"""
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", transcript) if len(s.strip()) >= 12]
    if not sents:
        return []
    out = []
    for h in hints:
        kws = {w for w in re.findall(r"[a-zA-Z]{3,}", str(h).lower()) if w not in STOPWORDS}
        if not kws:
            continue
        best_sent = ""
        best_hit = 0
        for s in sents:
            low = s.lower()
            hit = sum(1 for w in kws if w in low)
            if hit > best_hit:
                best_hit = hit
                best_sent = s
        if best_sent and best_sent not in out and best_hit >= 1:
            out.append(best_sent)
            if len(out) >= max_spans:
                break
    return out


def parse_part1_segments(transcript: str) -> list[str]:
    """按 One..Eight 切分 Part 1 的 8 段独立原文。"""
    words = ["One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight"]
    t = clean_ocr(transcript)
    # 截掉结尾
    end_m = re.search(r"That is the end of Part One\.?", t, re.I)
    if end_m:
        t = t[:end_m.start()]
    positions = []
    for i, w in enumerate(words, 1):
        # 匹配 "One. You hear" 或 "Question 1 One." 或行首 "One."
        m = re.search(rf"(?:^|\n)(?:Question\s+{i}\s+)?{w}\.\s+You\s+", t, re.I)
        if not m:
            m = re.search(rf"\b{w}\.\s+You\s+", t, re.I)
        positions.append((i, m.start() if m else -1))
    segs = []
    for idx, (qno, start) in enumerate(positions):
        if start < 0:
            segs.append("")
            continue
        end = positions[idx + 1][1] if idx + 1 < len(positions) and positions[idx + 1][1] > start else len(t)
        raw = t[start:end]
        # 去掉导语行（直到第一个说话人标签如 Man: / Woman: / Boy: / Girl: / Interviewer:）
        sp = re.search(r"\b(Man|Woman|Boy|Girl|Interviewer|Presenter|Teacher|Guide|Speaker|Announcer)\s*:", raw)
        if sp:
            raw = raw[sp.start():]
        raw = re.sub(r"\bQuestion\s+\d+\b", "", raw).strip()
        # 把说话人标签前统一换行，其他单行软换行拼回流畅段落
        raw = re.sub(r"\n+", " ", raw)
        raw = re.sub(r"\s+((?:Man|Woman|Boy|Girl|Interviewer|Presenter|Teacher|Guide|Speaker|Announcer)\s*:)", r"\n\1", raw)
        segs.append(raw.strip())
    return segs


def parse_part3_segments(transcript: str) -> list[str]:
    t = clean_ocr(transcript)
    end_m = re.search(r"Now you'll [hb]ear Part Three again|That is the end of Part Three", t, re.I)
    if end_m:
        t = t[:end_m.start()]
    segs = []
    for i in range(1, 6):
        m = re.search(rf"Speaker\s+{i}\b", t)
        if not m:
            segs.append("")
            continue
        nxt = re.search(rf"Speaker\s+{i + 1}\b", t[m.end():]) if i < 5 else None
        chunk = t[m.start(): m.end() + nxt.start()] if nxt else t[m.start():]
        chunk = re.sub(r"\n+", " ", chunk)
        chunk = re.sub(r"^Speaker\s+(\d+)\s*", r"Speaker \1: ", chunk)
        segs.append(chunk.strip())
    return segs


def parse_part4_turns(transcript: str) -> list[str]:
    """按 Interviewer: 把 Part 4 拆成 7 个问答回合。"""
    t = clean_ocr(transcript)
    m0 = re.search(r"You now have one minute to look at Part Four\.?", t, re.I)
    if m0:
        t = t[m0.end():]
    m1 = re.search(r"Now you'll hear Part Four again|That is the end of Part Four", t, re.I)
    if m1:
        t = t[:m1.start()]
    # 找出所有 Interviewer: 位置
    starts = [m.start() for m in re.finditer(r"(?:^|\n)\s*Interviewer\s*:", t)]
    raw_turns = []
    for i, st in enumerate(starts):
        ed = starts[i + 1] if i + 1 < len(starts) else len(t)
        block = t[st:ed].strip()
        block = re.sub(r"\n+", " ", block)
        block = re.sub(r"\s+([A-Z][a-z]+\s*:)", r"\n\1", block)
        raw_turns.append(block.strip())
    # 如果最后一条只是 "Interviewer: Thanks very much..." 并入上一条
    if len(raw_turns) > 7 and len(raw_turns[-1].split()) < 20:
        raw_turns[-2] = raw_turns[-2] + "\n" + raw_turns[-1]
        raw_turns.pop()
    # 如果仍有 >7 条，合并最短的追问到下一条
    while len(raw_turns) > 7:
        min_i = min(range(len(raw_turns) - 1), key=lambda k: len(raw_turns[k].split()))
        raw_turns[min_i] = raw_turns[min_i] + "\n" + raw_turns[min_i + 1]
        raw_turns.pop(min_i + 1)
    return raw_turns


def parse_part2_sentences(instruction: str, passage: str, qs: list[dict]) -> list[dict]:
    """从 Part 2 的 instruction + passage 重建 Q9~Q18 完整填空句。"""
    full = clean_ocr((instruction or "") + "\n" + (passage or ""))
    # 找到正文标题/第 9 题附近
    m_start = re.search(r"complete the sentences[^.\n]*\.?", full, re.I)
    if m_start:
        full = full[m_start.end():].strip()
    full_line = re.sub(r"\s+", " ", full)

    out = []
    # 逐题按题号 9..18 定位
    positions = []
    for q in qs:
        qn = int(q["qnum"])
        m = re.search(rf"(?<!\d){qn}(?!\d)", full_line)
        positions.append((q, m.start() if m else -1, m.end() if m else -1))

    for idx, (q, st, ed) in enumerate(positions):
        qn = int(q["qnum"])
        ans = clean_ocr(q["answer"])
        if st >= 0:
            # 往前找句子开头（上一题句号或起点）
            prev_end = positions[idx - 1][2] if idx > 0 and positions[idx - 1][2] >= 0 else 0
            left_chunk = full_line[prev_end:st]
            # 取最后一个句号之后作为本句前半段
            dot_idx = left_chunk.rfind(".")
            before = left_chunk[dot_idx + 1:].strip() if dot_idx >= 0 else left_chunk.strip()
            # 往后找到本句句号（或在下一题前截止）
            next_st = positions[idx + 1][1] if idx + 1 < len(positions) and positions[idx + 1][1] > ed else len(full_line)
            right_chunk = full_line[ed:next_st]
            r_dot = right_chunk.find(".")
            after = right_chunk[:r_dot + 1].strip() if r_dot >= 0 else right_chunk.strip()
            stem = f"{before} (_____) {after}".strip()
            stem = re.sub(r"\s+", " ", stem)
            stem = re.sub(r"^[•·\-]+\s*", "", stem)
        else:
            stem = clean_ocr(q["stem"]) + " (_____)"
        # 兜底：如果 stem 太短（如 Q9 被截断），拼上原 stem
        if len(stem) < 18 and q.get("stem"):
            raw_st = clean_ocr(q["stem"])
            if raw_st and raw_st not in stem:
                stem = f"{raw_st} (_____) {stem}".strip()
        out.append({
            "id": f"q{qn}",
            "qnum": qn,
            "type": "gapFill",
            "stem": stem,
            "options": [],
            "hints": [],
            "answer": ans,
            "explain": f"参考答案：{ans}",
        })
    return out


def split_part2_transcript(transcript: str) -> list[str]:
    """把 Part 2 独白原文大致按 3:4:3 句子比例分成 3 段（对应 Q9-11, Q12-15, Q16-18）。"""
    t = clean_ocr(transcript)
    m0 = re.search(r"You now have forty-five seconds to look at Part Two\.?", t, re.I)
    if m0:
        t = t[m0.end():]
    m1 = re.search(r"Now you'll hear Part Two again|That is the end of Part Two", t, re.I)
    if m1:
        t = t[:m1.start()]
    t = re.sub(r"\n+", " ", t).strip()
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", t) if s.strip()]
    n = len(sents)
    if n < 3:
        return [t, t, t]
    c1 = max(1, round(n * 0.30))
    c2 = max(c1 + 1, round(n * 0.70))
    return [
        " ".join(sents[:c1]),
        " ".join(sents[c1:c2]),
        " ".join(sents[c2:]),
    ]


def build_all():
    existing = json.loads(CLIPS_JSON.read_text(encoding="utf-8")) if CLIPS_JSON.exists() else []
    handcrafted = {c["id"]: c for c in existing if c["id"].startswith("t1_p1_") or c["id"].startswith("t1_p3_") or c["id"].startswith("t1_p4_")}

    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row

    all_clips = []
    ord_counter = 1

    for tid in (1, 2, 3, 4):
        # -------- PART 1 (8 clips) --------
        sec1 = con.execute(
            "SELECT * FROM fce_section WHERE test_id=? AND paper='Listening' AND part=1", (tid,)
        ).fetchone()
        qs1 = con.execute(
            "SELECT * FROM fce_question WHERE section_id=? ORDER BY qnum", (sec1["id"],)
        ).fetchall()
        sils1 = detect_silences(AUDIO_DIR / str(tid) / "listening_p1.m4a", d=2.0)
        # 找全部 >=7.5s 的读题停顿，每条后面紧跟第一遍播放直到下一条 >=1.8s 静音
        q_starts = [i for i, s in enumerate(sils1) if s[2] >= 7.5]
        segs1 = parse_part1_segments(sec1["transcript"])

        for idx, q in enumerate(qs1):
            cid = f"t{tid}_p1_q{idx + 1}"
            if cid in handcrafted:
                c = dict(handcrafted[cid])
                c["ord"] = ord_counter
                all_clips.append(c)
                ord_counter += 1
                continue
            si = q_starts[idx]
            start_s = max(0.0, sils1[si][1] - 0.25)
            end_s = sils1[si + 1][0] + 0.25 if si + 1 < len(sils1) else start_s + 40.0
            opts_dict = json.loads(q["options_json"] or "{}")
            opts_list = [f"{k}. {clean_ocr(opts_dict[k])}" for k in ("A", "B", "C") if k in opts_dict]
            ans = str(q["answer"] or "A").strip()[:1].upper()
            ans_text = clean_ocr(opts_dict.get(ans, ""))
            tr = segs1[idx] if idx < len(segs1) else ""
            ans_spans = find_answer_spans(tr, [ans_text], max_spans=1)
            stem = clean_ocr(q["stem"])
            short_topic = re.sub(r"^You (?:hear|overhear) ", "", stem, flags=re.I)
            short_topic = short_topic.split(".")[0][:42]
            all_clips.append({
                "id": cid,
                "test_id": tid,
                "part": 1,
                "clip_no": idx + 1,
                "ord": ord_counter,
                "title": f"Test {tid} · Part 1 · Q{idx + 1}：{short_topic}",
                "source_audio": f"{tid}/listening_p1.m4a",
                "start_sec": round(start_s, 2),
                "end_sec": round(end_s, 2),
                "duration_sec": max(1, round(end_s - start_s)),
                "transcript": tr,
                "answer_spans": ans_spans,
                "trap_spans": [],
                "trap_note": f"正确答案 {ans}（{ans_text}）。听 Part 1 时注意转折词（but / though / actually）后才是说话人的真实态度，避免被原词复现的干扰项带偏。",
                "paraphrases": [],
                "questions": [{
                    "id": f"q{q['qnum']}",
                    "qnum": int(q["qnum"]),
                    "type": "mcq3",
                    "stem": stem,
                    "options": opts_list,
                    "hints": [],
                    "answer": ans,
                    "explain": f"正确选项为 {ans}：{ans_text}。",
                }],
            })
            ord_counter += 1

        # -------- PART 2 (3 clips: Q9-11, Q12-15, Q16-18) --------
        sec2 = con.execute(
            "SELECT * FROM fce_section WHERE test_id=? AND paper='Listening' AND part=2", (tid,)
        ).fetchone()
        qs2 = con.execute(
            "SELECT * FROM fce_question WHERE section_id=? ORDER BY qnum", (sec2["id"],)
        ).fetchall()
        sils2 = detect_silences(AUDIO_DIR / str(tid) / "listening_p2.m4a", d=2.0)
        read_idx2 = next(i for i, s in enumerate(sils2) if s[2] >= 35.0)
        p2_start = sils2[read_idx2][1] - 0.2
        p2_end = sils2[read_idx2 + 1][0] + 0.2
        p2_fine = detect_silences(AUDIO_DIR / str(tid) / "listening_p2.m4a", d=0.55, noise=-32, ss=p2_start, to=p2_end)
        p2_qs = parse_part2_sentences(sec2["instruction"], sec2["passage"], [dict(q) for q in qs2])
        p2_trs = split_part2_transcript(sec2["transcript"])
        p2_dur = p2_end - p2_start
        cut1 = nearest_pause(p2_start + p2_dur * 0.31, p2_fine)
        cut2 = nearest_pause(p2_start + p2_dur * 0.69, p2_fine)
        p2_groups = [
            (1, "Q9-11", p2_start, cut1, p2_trs[0], p2_qs[0:3]),
            (2, "Q12-15", cut1, cut2, p2_trs[1], p2_qs[3:7]),
            (3, "Q16-18", cut2, p2_end, p2_trs[2], p2_qs[7:10]),
        ]
        for cno, qrange, st, ed, tr, qslice in p2_groups:
            cid = f"t{tid}_p2_c{cno}"
            ans_words = [q["answer"].split("/")[0].replace("(", "").replace(")", "").strip() for q in qslice]
            ans_spans = find_answer_spans(tr, ans_words, max_spans=len(qslice))
            all_clips.append({
                "id": cid,
                "test_id": tid,
                "part": 2,
                "clip_no": cno,
                "ord": ord_counter,
                "title": f"Test {tid} · Part 2 · 片段 {cno}（{qrange}）：{P2_TOPICS[tid]}",
                "source_audio": f"{tid}/listening_p2.m4a",
                "start_sec": round(st, 2),
                "end_sec": round(ed, 2),
                "duration_sec": max(1, round(ed - st)),
                "transcript": tr,
                "answer_spans": ans_spans,
                "trap_spans": [],
                "trap_note": "Part 2 填空题要求写下听到的原词（1~3 个词），不需要改写词形；注意先扫一眼空前空后的词性提示（名词单复数/数字/形容词）。",
                "paraphrases": [],
                "questions": qslice,
            })
            ord_counter += 1

        # -------- PART 3 (5 clips, 精选 4 选 1) --------
        sec3 = con.execute(
            "SELECT * FROM fce_section WHERE test_id=? AND paper='Listening' AND part=3", (tid,)
        ).fetchone()
        qs3 = con.execute(
            "SELECT * FROM fce_question WHERE section_id=? ORDER BY qnum", (sec3["id"],)
        ).fetchall()
        sils3 = detect_silences(AUDIO_DIR / str(tid) / "listening_p3.m4a", d=2.0)
        read_idx3 = next(i for i, s in enumerate(sils3) if s[2] >= 25.0)
        segs3 = parse_part3_segments(sec3["transcript"])

        for idx, q in enumerate(qs3):
            cid = f"t{tid}_p3_s{idx + 1}"
            if cid in handcrafted:
                c = dict(handcrafted[cid])
                c["ord"] = ord_counter
                all_clips.append(c)
                ord_counter += 1
                continue
            st = max(0.0, sils3[read_idx3 + idx][1] - 0.2)
            ed = sils3[read_idx3 + idx + 1][0] + 0.2
            p3_cfg = P3_OPTIONS[tid]
            orig_ans = str(q["answer"] or "A").strip()[:1].upper()
            all_letters = list(p3_cfg["opts"].keys())
            distractors = [k for k in all_letters if k != orig_ans]
            # 轮换挑选 3 个不同干扰项，避免每题干扰项完全一样
            rot = (idx * 2) % len(distractors)
            picked_d = (distractors[rot:] + distractors[:rot])[:3]
            chosen_orig = sorted([orig_ans] + picked_d)
            # 映射为干净的 A/B/C/D
            new_letters = ["A", "B", "C", "D"]
            opts_list = [f"{nl}. {p3_cfg['opts'][ol]}" for nl, ol in zip(new_letters, chosen_orig)]
            new_ans = new_letters[chosen_orig.index(orig_ans)]
            ans_text = p3_cfg["opts"][orig_ans]
            tr = segs3[idx] if idx < len(segs3) else ""
            ans_spans = find_answer_spans(tr, [ans_text], max_spans=1)
            all_clips.append({
                "id": cid,
                "test_id": tid,
                "part": 3,
                "clip_no": idx + 1,
                "ord": ord_counter,
                "title": f"Test {tid} · Part 3 · Speaker {idx + 1}（{p3_cfg['topic']}）",
                "source_audio": f"{tid}/listening_p3.m4a",
                "start_sec": round(st, 2),
                "end_sec": round(ed, 2),
                "duration_sec": max(1, round(ed - st)),
                "transcript": tr,
                "answer_spans": ans_spans,
                "trap_spans": [],
                "trap_note": f"本段精选 4 选 1，正确答案 {new_ans}（{ans_text}）。Part 3 很少照搬选项原词，重点抓说话人用同义表达总结的真实感受。",
                "paraphrases": [],
                "questions": [{
                    "id": f"q{q['qnum']}",
                    "qnum": int(q["qnum"]),
                    "type": "mcq4",
                    "stem": f"Speaker {idx + 1} is talking about {p3_cfg['topic']}. Which opinion does the speaker express?",
                    "options": opts_list,
                    "hints": [],
                    "answer": new_ans,
                    "explain": f"正确答案 {new_ans}：{ans_text}",
                }],
            })
            ord_counter += 1

        # -------- PART 4 (4 clips: Q24-25, Q26-27, Q28-29, Q30) --------
        sec4 = con.execute(
            "SELECT * FROM fce_section WHERE test_id=? AND paper='Listening' AND part=4", (tid,)
        ).fetchone()
        qs4 = con.execute(
            "SELECT * FROM fce_question WHERE section_id=? ORDER BY qnum", (sec4["id"],)
        ).fetchall()
        sils4 = detect_silences(AUDIO_DIR / str(tid) / "listening_p4.m4a", d=2.0)
        read_idx4 = next(i for i, s in enumerate(sils4) if s[2] >= 45.0)
        p4_start = sils4[read_idx4][1] - 0.2
        p4_end = sils4[read_idx4 + 1][0] + 0.2
        p4_fine = detect_silences(AUDIO_DIR / str(tid) / "listening_p4.m4a", d=0.65, noise=-32, ss=p4_start, to=p4_end)
        turns4 = parse_part4_turns(sec4["transcript"])

        # 按词数比例 + 附近最长停顿切 4 段（2+2+2+1 题）
        word_counts = [max(1, len(t.split())) for t in turns4]
        total_w = max(1, sum(word_counts))
        p4_dur = p4_end - p4_start

        def turn_cut(end_turn_idx: int) -> float:
            ratio = sum(word_counts[:end_turn_idx]) / total_w
            return nearest_pause(p4_start + p4_dur * ratio, p4_fine, window=14.0)

        t_cuts = [p4_start, turn_cut(2), turn_cut(4), turn_cut(6), p4_end]
        p4_slices = [
            (1, "Q24-25", (0, 2), (0, 2)),
            (2, "Q26-27", (2, 4), (2, 4)),
            (3, "Q28-29", (4, 6), (4, 6)),
            (4, "Q30", (6, 7), (6, 7)),
        ]
        for cno, qrange, (ta, tb), (qa, qb) in p4_slices:
            cid = f"t{tid}_p4_c{cno}"
            if cid in handcrafted:
                c = dict(handcrafted[cid])
                c["ord"] = ord_counter
                all_clips.append(c)
                ord_counter += 1
                continue
            st, ed = t_cuts[cno - 1], t_cuts[cno]
            tr = "\n".join(turns4[ta:tb])
            q_items = []
            ans_hints = []
            for q in qs4[qa:qb]:
                opts_dict = json.loads(q["options_json"] or "{}")
                opts_list = [f"{k}. {clean_ocr(opts_dict[k])}" for k in ("A", "B", "C") if k in opts_dict]
                ans = str(q["answer"] or "A").strip()[:1].upper()
                ans_text = clean_ocr(opts_dict.get(ans, ""))
                ans_hints.append(ans_text)
                q_items.append({
                    "id": f"q{q['qnum']}",
                    "qnum": int(q["qnum"]),
                    "type": "mcq3",
                    "stem": clean_ocr(q["stem"]),
                    "options": opts_list,
                    "hints": [],
                    "answer": ans,
                    "explain": f"正确答案 {ans}：{ans_text}",
                })
            ans_spans = find_answer_spans(tr, ans_hints, max_spans=len(q_items))
            all_clips.append({
                "id": cid,
                "test_id": tid,
                "part": 4,
                "clip_no": cno,
                "ord": ord_counter,
                "title": f"Test {tid} · Part 4 · 片段 {cno}（{qrange}）：{P4_TOPICS[tid]}",
                "source_audio": f"{tid}/listening_p4.m4a",
                "start_sec": round(st, 2),
                "end_sec": round(ed, 2),
                "duration_sec": max(1, round(ed - st)),
                "transcript": tr,
                "answer_spans": ans_spans,
                "trap_spans": [],
                "trap_note": "Part 4 访谈题按主持人的问题严格顺序出题；每听到一个新问题就立刻把视线移到下一题，重点防范「先提干扰项再否定/转折」的陷阱。",
                "paraphrases": [],
                "questions": q_items,
            })
            ord_counter += 1

    CLIPS_JSON.write_text(json.dumps(all_clips, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已生成 {len(all_clips)} 段配置 -> {CLIPS_JSON}")
    # 简要体检
    bad = [c["id"] for c in all_clips if not c["transcript"] or not c["questions"] or c["duration_sec"] < 15 or c["duration_sec"] > 120]
    if bad:
        print("需要注意的异常片段:", bad)
    else:
        print("体检通过：全部片段均有原文、题目且时长在 15~120 秒内。")


if __name__ == "__main__":
    build_all()
