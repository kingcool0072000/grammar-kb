#!/bin/bash
# 和爸学 · 生产全量备份拉回 Mac（手动触发）
#
# 用法：./scripts/prod_backup_to_mac.sh
#
# 流程：
#   1. SSH 到生产服务器，对全部线上数据做一致性快照（/home/ubuntu/dailybackup/manual-<STAMP>/）：
#      5 个 SQLite 库（exam/fce/grammar/library/readingmore）VACUUM INTO 一致性快照
#      + users.json / auth_secret.key / derived_articles.json / ecdict-slim.json
#      + library/（书与封面）+ topics/（专题内容）+ audio/（范读 WAV + FCE 听力 + 学生录音）
#      —— 比每日 cron 备份多覆盖 audio/ 与 topics/（hebaxue-backup.sh 不含音频，学生录音在里面）
#   2. rsync 拉回 ~/Backups/grammar-kb/prod-<时间戳>/；若本地有上一份备份则先 APFS 克隆
#      （cp -c），只传增量，整目录仍是完整全量。
#   3. 本地校验：manifest 内逐文件 md5 + 5 库 PRAGMA quick_check，任一不过则报错退出
#      （保留服务器快照供排查）；全部通过后清理服务器临时快照，并按 KEEP 清理旧本地备份。
#
# 不入库的静态资源（可由仓库重建，省 45M+）：ecdict.db / ocr_cache / wordfreq-10k.txt。
set -euo pipefail

SSH_KEY="$HOME/Desktop/keys/ali_genbaxue.pem"
HOST="root@139.224.136.47"
REMOTE_DATA="/opt/grammar-kb/data"
REMOTE_WORK="/home/ubuntu/dailybackup"
BACKUP_ROOT="$HOME/Backups/grammar-kb"
KEEP=10  # 本地保留 prod-* 备份份数（含本次）

STAMP="$(date +%Y%m%d-%H%M)"
DEST_LOCAL="$BACKUP_ROOT/prod-$STAMP"
REMOTE_DIR="$REMOTE_WORK/manual-$STAMP"
SSH_OPTS=(-i "$SSH_KEY" -o ConnectTimeout=15)

log() { printf '\033[1;36m[%s]\033[0m %s\n' "$(date +%H:%M:%S)" "$*"; }
die() { printf '\033[1;31m[失败]\033[0m %s\n' "$*" >&2; exit 1; }

command -v rsync >/dev/null || die "Mac 缺 rsync"
command -v python3 >/dev/null || die "Mac 缺 python3"
[ -f "$SSH_KEY" ] || die "找不到 SSH 密钥 $SSH_KEY"

# ---------- 1. 服务器端：一致性快照 ----------
log "① SSH 到 $HOST 做线上数据一致性快照 → $REMOTE_DIR"

ssh "${SSH_OPTS[@]}" "$HOST" bash -s -- "$STAMP" <<'REMOTE_EOF'
set -euo pipefail
STAMP="$1"
SRC="/opt/grammar-kb/data"
DEST="/home/ubuntu/dailybackup/manual-$STAMP"

# 清掉一天前的残留手动快照（失败重试遗留）
find /home/ubuntu/dailybackup -maxdepth 1 -type d -name 'manual-*' -mtime +1 -exec rm -rf {} + 2>/dev/null || true

rm -rf "$DEST"  # 同分钟内重跑兜底（VACUUM INTO 目标文件已存在会报错）
mkdir -p "$DEST"

ok=1
for db in exam fce grammar library readingmore; do
  if [ ! -f "$SRC/$db.db" ]; then
    echo "缺库：$db.db" >&2; ok=0; continue
  fi
  sqlite3 "$SRC/$db.db" "VACUUM INTO '$DEST/$db.db'" || { echo "VACUUM 失败：$db" >&2; ok=0; }
done

for f in users.json auth_secret.key derived_articles.json ecdict-slim.json; do
  [ -f "$SRC/$f" ] && cp -p "$SRC/$f" "$DEST/"
done

for d in library topics audio; do
  [ -d "$SRC/$d" ] && cp -a "$SRC/$d" "$DEST/"
done

python3 - "$DEST" "$ok" <<'PY'
import sys, json, hashlib, sqlite3, datetime, os
dest, ok = sys.argv[1], sys.argv[2] == "1"

files = {}
for root, _dirs, names in os.walk(dest):
    for n in names:
        p = os.path.join(root, n)
        rel = os.path.relpath(p, dest)
        if rel == "manifest.json":
            continue
        h = hashlib.md5()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        files[rel] = {"bytes": os.path.getsize(p), "md5": h.hexdigest()}

def count(db, sql):
    try:
        return sqlite3.connect(f"{dest}/{db}.db").execute(sql).fetchone()[0]
    except Exception:
        return None

manifest = {
    "app": "hebaxue",
    "kind": "manual-full",
    "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
    "status": "ok" if ok else "partial",
    "files": files,
    "stats": {
        "exam_records": count("exam", "SELECT COUNT(*) FROM exam_records"),
        "fce_submissions": count("fce", "SELECT COUNT(*) FROM fce_submission"),
        "reading_recordings": count("fce", "SELECT COUNT(*) FROM reading_recordings"),
        "reading_articles": count("fce", "SELECT COUNT(*) FROM reading_article"),
        "recite_sessions": count("fce", "SELECT COUNT(*) FROM recite_sessions"),
        "rm_sessions": count("readingmore", "SELECT COUNT(*) FROM rm_sessions"),
    },
}
json.dump(manifest, open(f"{dest}/manifest.json", "w"), ensure_ascii=False, indent=1)
print("文件数:", len(files))
PY

echo "REMOTE_STATUS=$ok"
REMOTE_EOF

# 校验远端快照状态（stdout 最后一行 REMOTE_STATUS=）
status=$(ssh "${SSH_OPTS[@]}" "$HOST" "python3 -c \"import json;print(json.load(open('$REMOTE_DIR/manifest.json'))['status'])\"")
[ "$status" = "ok" ] || die "服务器快照不完整（status=$status），已保留 $REMOTE_DIR 供排查"
log "服务器快照完成（status=ok）"

# ---------- 2. 拉回 Mac（有上一份则 APFS 克隆，只传增量） ----------
log "② rsync 拉回 $DEST_LOCAL"

mkdir -p "$BACKUP_ROOT"
PREV=$(ls -1d "$BACKUP_ROOT"/prod-* 2>/dev/null | sort -r | head -1 || true)
if [ -n "$PREV" ] && [ "$PREV" != "$DEST_LOCAL" ]; then
  # APFS 克隆上一份作基底：未变化文件秒级就位，rsync 只传差异
  cp -c -R "$PREV" "$DEST_LOCAL" 2>/dev/null || { rm -rf "$DEST_LOCAL"; mkdir -p "$DEST_LOCAL"; }
else
  mkdir -p "$DEST_LOCAL"
fi

rsync -a --delete -e "ssh ${SSH_OPTS[*]}" "$HOST:$REMOTE_DIR/" "$DEST_LOCAL/"

# ---------- 3. 本地校验：md5 + SQLite quick_check ----------
log "③ 校验 md5 与数据库完整性"

python3 - "$DEST_LOCAL" <<'VERIFY_PY'
import sys, os, json, hashlib, sqlite3
dest = sys.argv[1]
m = json.load(open(f"{dest}/manifest.json"))
assert m["status"] == "ok", "manifest status != ok"

bad = []
for rel, meta in sorted(m["files"].items()):
    p = os.path.join(dest, rel)
    if not os.path.isfile(p):
        bad.append(f"缺失 {rel}"); continue
    if os.path.getsize(p) != meta["bytes"]:
        bad.append(f"大小不符 {rel}"); continue
    h = hashlib.md5()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    if h.hexdigest() != meta["md5"]:
        bad.append(f"md5 不符 {rel}")
if bad:
    print("\n".join(bad)); sys.exit(1)

print(f"md5 全部通过（{len(m['files'])} 个文件）")
for db in ("exam", "fce", "grammar", "library", "readingmore"):
    p = f"{dest}/{db}.db"
    if not os.path.isfile(p):
        continue
    r = sqlite3.connect(p).execute("PRAGMA quick_check").fetchone()[0]
    assert r == "ok", f"{db}.db quick_check={r}"
    print(f"  {db}.db quick_check=ok")

s = m["stats"]
print("数据统计：exam_records={exam_records} fce_submissions={fce_submissions} "
      "reading_recordings={reading_recordings} recite_sessions={recite_sessions} "
      "rm_sessions={rm_sessions}".format(**{k: s[k] for k in s}))
VERIFY_PY

# ---------- 4. 收尾：清理服务器临时快照 + 本地保留策略 ----------
ssh "${SSH_OPTS[@]}" "$HOST" "rm -rf '$REMOTE_DIR'"
log "已清理服务器临时快照"

log "本地备份体积：$(du -sh "$DEST_LOCAL" | cut -f1)"

cd "$BACKUP_ROOT"
ls -1d prod-* 2>/dev/null | sort -r | tail -n +$((KEEP + 1)) | while read -r d; do
  rm -rf "$d" && log "保留策略：删除旧备份 $d"
done

log "✅ 全量备份完成 → $DEST_LOCAL"
