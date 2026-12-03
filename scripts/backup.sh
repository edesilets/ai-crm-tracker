#!/bin/sh
# Back up both databases and the photo folder into one dated folder.
# Run with:  docker compose run --rm backup
# Keeps the newest $BACKUP_KEEP backups (default 14) and deletes older ones.
set -eu

KEEP="${BACKUP_KEEP:-14}"
BACKUPS="${BACKUP_DIR:-/backups}"
PHOTOS="${PHOTO_DIR:-/photos}"
STAMP="$(date +%Y-%m-%d_%H%M%S)"
DEST="$BACKUPS/$STAMP"
TMP="$BACKUPS/.in-progress-$STAMP"

mkdir -p "$TMP"
trap 'rm -rf "$TMP"' EXIT

for db in crm tracking; do
  echo "Dumping database $db"
  pg_dump --format=custom --no-owner --file="$TMP/$db.dump" "$db"
done

echo "Archiving photos"
tar -czf "$TMP/photos.tar.gz" -C "$PHOTOS" .

mv "$TMP" "$DEST"
trap - EXIT
echo "Backup written to data/backups/$STAMP"

# Delete the oldest backups beyond the newest $KEEP.
ls -1d "$BACKUPS"/20??-??-??_?????? 2>/dev/null | sort -r | tail -n +"$((KEEP + 1))" |
  while read -r old; do
    echo "Removing old backup $(basename "$old")"
    rm -rf "$old"
  done
