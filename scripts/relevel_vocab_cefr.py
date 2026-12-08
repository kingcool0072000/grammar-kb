#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按 CEFR + 词频优化 vocab_word 的 L0–L7 分级，同时严格保护已有学生学习进度。

设计原则：
1. 锁定保护：
   - L0、L1 保持原词不动（已学完 L0/L1 的学生不会突然多出未背新词，100% 进度不回退）。
   - 所有已在 fce.db recite_word_progress / recite_review 中出现过的 L2 词锁定留在 L2，
     保证孩子正在背的 L2 进度一词不掉。
2. 消除沙漏畸形与 L6/L7 难度倒挂（重排其余词，即未学过的 L2–L7 词）：
   - L2（PET / B1 + A1/A2 补漏）：保留已学 L2 词 + 捞回 L2–L7 中所有 A1/A2/B1 词 + 超高频无 CEFR 词（wordfreq <= 3000）
   - L3（FCE / B2 核心 · 上）：原 L2/L3 的 B2 词 + 高频无 CEFR 词（wordfreq 3001..5500）
   - L4（FCE / B2 完备 · 下）：原 L4–L7 剩余的所有 B2 词 + 中频无 CEFR 词（wordfreq 5501..8000）
     => 背完 L0–L4 即覆盖全库 100% 的 A1–B2（FCE 完整闭环）
   - L5（CAE / C1 进阶 · 上）：较常用 C1 词（按原级别与 wordfreq 排序，取前半 ~1150 词）
   - L6（CAE / C1–C2 拓展 · 下）：其余 C1 + 全部 C2 词
   - L7（超纲 / 专业低频储备）：剩余无 CEFR 低频/专业词
3. 两库同步：落库时自动同步 fce.db 中 recite_word_progress.level 与 recite_review.level。

用法：
    python3 scripts/relevel_vocab_cefr.py --dry-run
    python3 scripts/relevel_vocab_cefr.py --apply
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_wordfreq(path: Path) -> dict[str, int]:
    ranks: dict[str, int] = {}
    if not path.is_file():
        return ranks
    for idx, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), start=1):
        w = line.strip().split()[0].lower() if line.strip() else ""
        if w and w not in ranks:
            ranks[w] = idx
    return ranks


def compute_new_levels(grammar_db: Path, fce_db: Path, wordfreq_path: Path):
    gconn = sqlite3.connect(str(grammar_db))
    gconn.row_factory = sqlite3.Row
    fconn = sqlite3.connect(str(fce_db))
    fconn.row_factory = sqlite3.Row

    # 1. 读取已学习/在复习的词，保护 L2 正在学的词不被移走
    touched_words: set[str] = set()
    for tbl in ("recite_word_progress", "recite_review"):
        try:
            for r in fconn.execute(f"SELECT DISTINCT lower(word) FROM {tbl}"):
                if r[0]:
                    touched_words.add(r[0])
        except sqlite3.Error:
            pass

    # 2. 读取 vocab_atlas CEFR
    atlas_cefr: dict[str, str] = {}
    try:
        for r in gconn.execute("SELECT lower(word) w, cefr FROM vocab_atlas WHERE cefr != ''"):
            atlas_cefr[r["w"]] = (r["cefr"] or "").strip().upper()
    except sqlite3.Error:
        pass

    wf = load_wordfreq(wordfreq_path)
    rows = gconn.execute("SELECT word, level, extra FROM vocab_word").fetchall()

    new_level: dict[str, int] = {}
    cefr_map: dict[str, str] = {}
    old_level: dict[str, int] = {}
    c1_pool: list[tuple[int, int, str]] = []  # (orig_lv, wf_rank, word)

    for r in rows:
        w = r["word"]
        wl = w.lower()
        lv = int(r["level"])
        old_level[w] = lv
        ex = {}
        try:
            ex = json.loads(r["extra"] or "{}")
        except Exception:
            pass
        cefr = (ex.get("cefr") or atlas_cefr.get(wl) or "").strip().upper()
        cefr_map[w] = cefr
        rank = wf.get(wl, 999999)

        # 保护规则 1：L0 / L1 全量锁定不动（确保已完成级别 100% 不回退）
        if lv in (0, 1):
            new_level[w] = lv
            continue

        # 保护规则 2：孩子已背过的 L2 词锁定留在 L2
        if lv == 2 and wl in touched_words:
            new_level[w] = 2
            continue

        # 其余（未背过的 L2–L7 词）按 CEFR + 词频归位
        if cefr in ("A1", "A2", "B1"):
            new_level[w] = 2
        elif cefr == "B2":
            # 原 L2/L3 的 B2（最贴近高中/四级高频）→ L3；原 L4–L7 的 B2 → L4
            new_level[w] = 3 if lv in (2, 3) else 4
        elif cefr == "C1":
            c1_pool.append((lv, rank, w))
        elif cefr == "C2":
            new_level[w] = 6
        else:
            # 无 CEFR 标签词：按 wordfreq 词频分桶，彻底消除 L7 难度倒挂
            if rank <= 3000:
                new_level[w] = 2
            elif rank <= 5500:
                new_level[w] = 3
            elif rank <= 8000:
                new_level[w] = 4
            elif rank <= 10000:
                new_level[w] = 5
            else:
                new_level[w] = 7

    # 把 C1 词按「词频优先 + 原级别」切为两半：较常用进 L5，较难进 L6
    c1_pool.sort(key=lambda x: (x[1], x[0], x[2]))
    split_idx = min(len(c1_pool), 1000)
    for idx, (_, _, w) in enumerate(c1_pool):
        new_level[w] = 5 if idx < split_idx else 6

    gconn.close()
    fconn.close()
    return old_level, new_level, cefr_map, touched_words


def print_report(old_level, new_level, cefr_map, touched_words):
    by_lv = Counter(new_level.values())
    cefr_by_lv = defaultdict(Counter)
    moved = sum(1 for w in old_level if old_level[w] != new_level[w])
    touched_moved = [
        (w, old_level[w], new_level[w])
        for w in old_level
        if w.lower() in touched_words and old_level[w] != new_level[w]
    ]
    for w, lv in new_level.items():
        c = cefr_map.get(w) or "NONE"
        cefr_by_lv[lv][c] += 1

    print(f"Total words: {len(new_level)} | Re-leveled: {moved} | Touched words moved: {len(touched_moved)}")
    if touched_moved:
        print("  Touched moved (all L3+):", touched_moved[:15])
    print("\nNew distribution:")
    for lv in sorted(by_lv):
        order = ["A1", "A2", "B1", "B2", "C1", "C2", "NONE"]
        parts = [f"{k}:{cefr_by_lv[lv][k]}" for k in order if cefr_by_lv[lv][k]]
        print(f"  L{lv}: {by_lv[lv]:4d} | " + ", ".join(parts))


def apply_changes(grammar_db: Path, fce_db: Path, old_level, new_level):
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    bak_g = grammar_db.with_name(f"{grammar_db.name}.bak-relevel-{stamp}")
    shutil.copy2(grammar_db, bak_g)
    print(f"Backed up grammar.db -> {bak_g}")

    updates = [(lv, w) for w, lv in new_level.items() if old_level[w] != lv]
    with sqlite3.connect(str(grammar_db)) as gconn:
        gconn.executemany("UPDATE vocab_word SET level = ? WHERE word = ?", updates)
        gconn.commit()
    print(f"Updated {len(updates)} rows in grammar.db vocab_word")

    # 同步 fce.db 中已有记录的 level 字段，保持两库一致
    lower_map = {w.lower(): lv for w, lv in new_level.items()}
    with sqlite3.connect(str(fce_db)) as fconn:
        for tbl in ("recite_word_progress", "recite_review"):
            try:
                rows = fconn.execute(f"SELECT DISTINCT word, level FROM {tbl}").fetchall()
                syncs = []
                for w, lv in rows:
                    nlv = lower_map.get((w or "").lower())
                    if nlv is not None and nlv != lv:
                        syncs.append((nlv, w))
                if syncs:
                    fconn.executemany(f"UPDATE {tbl} SET level = ? WHERE word = ?", syncs)
                    print(f"Synced {len(syncs)} rows in fce.db {tbl}")
            except sqlite3.Error:
                pass
        fconn.commit()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--grammar-db", default=str(ROOT / "data" / "grammar.db"))
    ap.add_argument("--fce-db", default=str(ROOT / "data" / "fce.db"))
    ap.add_argument("--wordfreq", default=str(ROOT / "data" / "wordfreq-10k.txt"))
    ap.add_argument("--apply", action="store_true", help="真正写入数据库（默认仅 dry-run 预览）")
    args = ap.parse_args()

    old_lv, new_lv, cefr_map, touched = compute_new_levels(
        Path(args.grammar_db), Path(args.fce_db), Path(args.wordfreq),
    )
    print_report(old_lv, new_lv, cefr_map, touched)
    if args.apply:
        apply_changes(Path(args.grammar_db), Path(args.fce_db), old_lv, new_lv)
    else:
        print("\n(dry-run mode; pass --apply to update databases)")


if __name__ == "__main__":
    main()
