"""录音音频工具：base64 体积上限 + Safari 兼容转码（webm/opus → mp3）。

精读朗读（reading）与视频复述（video_study）同一套约束；此前 video
跨模块 import reading 的私有符号，收拢为独立小模块。
"""
from __future__ import annotations

import base64
from pathlib import Path

MAX_AUDIO_B64 = 12 * 1024 * 1024  # 12MB base64（约 9MB 音频，5 分钟 webm 足够）


def transcode_for_safari(audio_b64: str, mime: str) -> tuple[str, str]:
    """webm/opus → mp3(libmp3lame)。

    学生端多为 Chrome（MediaRecorder 产 webm/opus），教师端若用 Safari/
    WebKit 打开，<audio> 不支持 webm/opus——表现为「听不见」。系统有
    ffmpeg 时统一转成 mp3（Safari/Chrome 双端原生可播，也方便外部工具
    直接打开）；无 ffmpeg 或转码失败则原样存（Chrome 教师端仍可播）。
    历史 m4a 录音按库内存的 mime 回放，不受影响。
    """
    if "webm" not in (mime or "").lower():
        return audio_b64, mime
    import shutil
    import subprocess
    import tempfile

    if not shutil.which("ffmpeg"):
        return audio_b64, mime
    try:
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "in.webm"
            dst = Path(td) / "out.mp3"
            src.write_bytes(base64.b64decode(audio_b64))
            r = subprocess.run(
                ["ffmpeg", "-v", "error", "-y", "-i", str(src),
                 "-c:a", "libmp3lame", "-b:a", "64k", str(dst)],
                capture_output=True, timeout=60,
            )
            if r.returncode == 0 and dst.exists() and dst.stat().st_size > 0:
                return base64.b64encode(dst.read_bytes()).decode(), "audio/mpeg"
    except Exception:  # noqa: BLE001
        pass
    return audio_b64, mime


def submissions_audio_dir(db_path: str) -> Path:
    """录音落盘根目录：跟随 db_path 所在数据目录下的 audio/submissions/。
    既兼容生产机 /opt/grammar-kb/data/audio/（天然被 prod_backup_to_mac.sh 增量备份），
    又保证 pytest 的 tmp_path/fce.db 完全隔离不串目录。
    """
    return Path(db_path).resolve().parent / "audio" / "submissions"


def ext_for_mime(mime: str) -> str:
    m = (mime or "").lower()
    if "mpeg" in m or "mp3" in m:
        return ".mp3"
    if "mp4" in m or "m4a" in m:
        return ".m4a"
    if "wav" in m:
        return ".wav"
    if "ogg" in m:
        return ".ogg"
    return ".webm"


def save_submission_audio(db_path: str, kind: str, row_id: int | str,
                          audio_b64: str, mime: str) -> str:
    """将 base64 音频解码并原子写入磁盘，返回相对于 db_path 父目录的相对路径。"""
    raw = base64.b64decode(audio_b64)
    base_dir = Path(db_path).resolve().parent
    sub_dir = submissions_audio_dir(db_path) / kind
    sub_dir.mkdir(parents=True, exist_ok=True)
    ext = ext_for_mime(mime)
    target = sub_dir / f"{row_id}{ext}"
    tmp = sub_dir / f".{row_id}{ext}.tmp"
    tmp.write_bytes(raw)
    tmp.replace(target)
    return target.relative_to(base_dir).as_posix()


def load_submission_audio_bytes(db_path: str, audio_path: str | None,
                                audio_b64: str | None) -> bytes:
    """优先从磁盘 audio_path 读取音频字节；不存在时无缝回退解码历史 audio_b64。"""
    rel = (audio_path or "").strip()
    if rel:
        base_dir = Path(db_path).resolve().parent
        cand = (base_dir / rel).resolve()
        # 防止路径穿越逃出 base_dir
        if str(cand).startswith(str(base_dir)) and cand.is_file():
            return cand.read_bytes()
    b64 = (audio_b64 or "").strip()
    if b64:
        return base64.b64decode(b64)
    return b""


def load_submission_audio_b64(db_path: str, audio_path: str | None,
                              audio_b64: str | None) -> str:
    """读取音频并按需编码为 base64（供兼容旧 _out(..., with_audio=True) 调用方）。"""
    rel = (audio_path or "").strip()
    if rel:
        raw = load_submission_audio_bytes(db_path, rel, None)
        if raw:
            return base64.b64encode(raw).decode("ascii")
    return (audio_b64 or "").strip()


def delete_submission_audio(db_path: str, audio_path: str | None) -> None:
    """删除记录时同步清理磁盘音频文件（容错不抛异常）。"""
    rel = (audio_path or "").strip()
    if not rel:
        return
    try:
        base_dir = Path(db_path).resolve().parent
        sub_root = submissions_audio_dir(db_path)
        cand = (base_dir / rel).resolve()
        if str(cand).startswith(str(sub_root)) and cand.is_file():
            cand.unlink()
    except OSError:
        pass
