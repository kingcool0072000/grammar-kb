#!/usr/bin/env python3
"""将 fce.db 三张录音表（reading_recordings / nce2_submission / video_retell）中的
历史 audio_b64 幂等迁出到磁盘 data/audio/submissions/{kind}/，并可选执行 VACUUM 回收库体积。
"""
from __future__ import annotations

import argparse
import base64
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from grammar_kb import dbreg  # noqa: E402
from grammar_kb.audioutil import save_submission_audio  # noqa: E402
from grammar_kb.store_base import add_column  # noqa: E402

TABLES = (
    ("reading_recordings", "reading"),
    ("nce2_submission", "nce2"),
    ("video_retell", "video_retell"),
)


def migrate_db_audio_to_disk(db_path: str, *, dry_run: bool = False, vacuum: bool = False) -> dict:
    p = Path(db_path)
    if not p.exists():
        return {"before_mb": 0.0, "after_mb": 0.0, "migrated": {}}
    before_mb = round(p.stat().st_size / (1024 * 1024), 2)
    migrated: dict[str, int] = {}

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        existing_tables = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        for tbl, kind in TABLES:
            if tbl not in existing_tables:
                continue
            if not dry_run:
                add_column(
                    conn, tbl, "audio_path",
                    f"ALTER TABLE {tbl} ADD COLUMN audio_path TEXT NOT NULL DEFAULT ''",
                )
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
            has_ap = "audio_path" in cols
            where = "audio_b64 IS NOT NULL AND LENGTH(audio_b64) > 0"
            if has_ap:
                where += " AND (audio_path IS NULL OR audio_path = '')"
            rows = conn.execute(
                f"SELECT id, mime, audio_b64 FROM {tbl} WHERE {where} ORDER BY id"
            ).fetchall()
            cnt = 0
            for r in rows:
                b64 = (r["audio_b64"] or "").strip()
                if not b64:
                    continue
                if dry_run:
                    cnt += 1
                    continue
                raw = base64.b64decode(b64)
                rel = save_submission_audio(db_path, kind, r["id"], b64, r["mime"] or "audio/webm")
                disk_file = p.resolve().parent / rel
                if not disk_file.is_file() or disk_file.stat().st_size != len(raw):
                    raise RuntimeError(f"落盘校验失败: {disk_file}")
                conn.execute(
                    f"UPDATE {tbl} SET audio_path = ?, audio_b64 = '' WHERE id = ?",
                    (rel, r["id"]),
                )
                cnt += 1
            if not dry_run:
                conn.commit()
            migrated[tbl] = cnt

        if vacuum and not dry_run:
            conn.execute("VACUUM")
    finally:
        conn.close()

    after_mb = round(p.stat().st_size / (1024 * 1024), 2)
    return {"before_mb": before_mb, "after_mb": after_mb, "migrated": migrated}


def main() -> int:
    parser = argparse.ArgumentParser(description="将 SQLite 录音 Base64 迁出落盘")
    parser.add_argument("--db", default=None, help="fce.db 路径（缺省走 dbreg.fce_db_path()）")
    parser.add_argument("--dry-run", action="store_true", help="仅统计待迁移条数，不写盘不改库")
    parser.add_argument("--vacuum", action="store_true", help="迁移后执行 VACUUM 立即收缩库文件体积")
    args = parser.parse_args()
    db_path = args.db or dbreg.fce_db_path()
    res = migrate_db_audio_to_disk(db_path, dry_run=args.dry_run, vacuum=args.vacuum)
    print(
        f"[{'DRY-RUN' if args.dry_run else 'DONE'}] {db_path}: "
        f"{res['before_mb']} MB -> {res['after_mb']} MB | migrated={res['migrated']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
