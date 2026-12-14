#!/usr/bin/env bash
# 公開用サーバ（Fly.io）のデータベースの整合したコピーを取り，手元に持ってきて，戻せるかを確かめる．
# 使い方：study/scripts/fly_backup.sh [保存先のディレクトリ]（既定は ~/review-study-backups）
# アプリの名前は FLY_APP で変える（既定は fly.toml の review-study-exp）．
# コピーには参加者の記録が入る．保存先は研究者だけが読める場所にし，GitHub には置かない．
set -euo pipefail

APP="${FLY_APP:-review-study-exp}"
DEST="${1:-$HOME/review-study-backups}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
NAME="study-$STAMP.sqlite3"
REMOTE="/data/backups/$NAME"

mkdir -p "$DEST"
chmod 700 "$DEST"

# 使われていないあいだはマシンが止まっていることがあるため，起動してから入る．
for id in $(fly machines list -a "$APP" -q); do
  fly machine start "$id" -a "$APP" >/dev/null 2>&1 || true
done

fly ssh console -a "$APP" -C "study backup --out $REMOTE"
fly ssh sftp get -a "$APP" "$REMOTE" "$DEST/$NAME"
chmod 600 "$DEST/$NAME"

# サーバの中のコピーは新しい3件だけ残す（ボリュームの容量のため）．
fly ssh console -a "$APP" -C "sh -c 'ls -1t /data/backups/*.sqlite3 | tail -n +4 | xargs -r rm --'"

cd "$(dirname "$0")/.."
uv run -q study backup-check "$DEST/$NAME"
echo "保存した：$DEST/$NAME"
