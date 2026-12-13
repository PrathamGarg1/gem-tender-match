#!/bin/bash
# Owner-triggered point-in-time restore of the SQLite database from the Litestream replica,
# run through scripts/deploy/restore_sqlite.sh. The current database is kept beside the
# restored one, never deleted.
#
#   restore-db.sh [RFC3339 timestamp]
set -euo pipefail
DATA_DIR=/var/lib/onbusiness-gem
DB="$DATA_DIR/app.db"
CONFIG=/etc/litestream.yml
TIMESTAMP="${1:-}"
APP_UID=10001
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
staged="$DATA_DIR/app.db.restore-$stamp"

args=(restore -config "$CONFIG" -o "$staged")
[ -n "$TIMESTAMP" ] && args+=(-timestamp "$TIMESTAMP")
if ! id -u onbusiness >/dev/null 2>&1; then
  echo "system user onbusiness is missing; run install.sh" >&2
  exit 1
fi
sudo -u onbusiness /usr/local/bin/litestream "${args[@]}" "$DB"

result="$(sqlite3 "$staged" 'PRAGMA integrity_check;')"
if [ "$result" != "ok" ]; then
  echo "restored copy failed integrity_check ($result); the live database was not touched" >&2
  exit 1
fi
echo "restored copy verified: $(sqlite3 "$staged" 'SELECT COUNT(*) FROM schema_migrations;') migrations"

systemctl stop onbusiness-gem.service litestream.service
for suffix in "" -wal -shm; do
  if [ -e "$DB$suffix" ]; then mv "$DB$suffix" "$DATA_DIR/app.db.before-restore-$stamp$suffix"; fi
done
mv "$staged" "$DB"
chown "$APP_UID:$APP_UID" "$DB"
systemctl start litestream.service onbusiness-gem.service
echo "database restored${TIMESTAMP:+ to $TIMESTAMP}; previous copy kept as app.db.before-restore-$stamp"
exec /opt/onbusiness-gem/instance/update.sh
