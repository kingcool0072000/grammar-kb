#!/usr/bin/env python3
"""幂等清洗 fce.db 中 FCE RUE Part 4 (transform) 答案里的 OCR 竖线（|）误识。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from grammar_kb import dbreg  # noqa: E402
from grammar_kb.fce_query import clean_db_answer_keys  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="清洗 fce_question 答案中的 OCR 竖线误识")
    parser.add_argument("--db", default=None, help="fce.db 路径（缺省走 dbreg.fce_db_path()）")
    args = parser.parse_args()
    db_path = args.db or dbreg.fce_db_path()
    n = clean_db_answer_keys(db_path)
    print(f"cleaned {n} transform answer keys in {db_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
