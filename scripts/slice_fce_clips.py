#!/usr/bin/env python3
"""从 FCE 完整听力音频（data/audio/fce/{test_id}/listening_p{part}.m4a）按起止秒数切出
40~90 秒微精听短片段，输出到 data/audio/fce_clips/{id}.m4a。

用法：
    python3 scripts/slice_fce_clips.py                # 切分全部 clips.json 中尚未生成的片段
    python3 scripts/slice_fce_clips.py --force        # 强制重切全部片段
    python3 scripts/slice_fce_clips.py --clip t1_p1_q1 --force
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED_FILE = ROOT / "data" / "fce_micro_listen" / "clips.json"
SRC_DIR = ROOT / "data" / "audio" / "fce"
OUT_DIR = ROOT / "data" / "audio" / "fce_clips"


def slice_one(src: Path, dst: Path, start_sec: float, end_sec: float) -> float:
    """使用 ffmpeg 精准切分并输出 64kbps AAC m4a（支持流式 faststart）。返回实际秒数。"""
    if not src.is_file():
        raise FileNotFoundError(f"源音频不存在: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dur = max(1.0, float(end_sec) - float(start_sec))
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{float(start_sec):.2f}",
        "-i", str(src),
        "-t", f"{dur:.2f}",
        "-vn",
        "-c:a", "aac", "-b:a", "64k", "-ac", "1",
        "-movflags", "+faststart",
        str(dst),
    ]
    subprocess.run(cmd, check=True)
    out = subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(dst),
    ], text=True).strip()
    return round(float(out or dur), 1)


def main() -> int:
    ap = argparse.ArgumentParser(description="切分 FCE 微精听短音频片段")
    ap.add_argument("--seed", default=str(SEED_FILE), help="clips.json 路径")
    ap.add_argument("--src-dir", default=str(SRC_DIR), help="FCE 完整音频目录")
    ap.add_argument("--out-dir", default=str(OUT_DIR), help="切片输出目录")
    ap.add_argument("--clip", default="", help="仅切分指定 clip id")
    ap.add_argument("--force", action="store_true", help="覆盖已存在的切片")
    args = ap.parse_args()

    items = json.loads(Path(args.seed).read_text(encoding="utf-8"))
    src_root = Path(args.src_dir)
    out_root = Path(args.out_dir)
    out_root.mkdir(parents=True, exist_ok=True)

    done = 0
    skipped = 0
    for c in items:
        cid = str(c["id"])
        if args.clip and cid != args.clip:
            continue
        dst = out_root / f"{cid}.m4a"
        if dst.is_file() and not args.force:
            skipped += 1
            continue
        src = src_root / str(c["source_audio"])
        actual = slice_one(src, dst, float(c["start_sec"]), float(c["end_sec"]))
        size_kb = dst.stat().st_size / 1024
        print(f"  [OK] {cid}: {actual:.1f}s ({size_kb:.0f} KB)")
        done += 1

    print(f"完成：新切 {done} 段，跳过已存在 {skipped} 段 -> {out_root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
