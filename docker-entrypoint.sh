#!/bin/sh
# Start script for Docker / Railway.
# On Railway the app gets one persistent volume: papers and templates are kept on it,
# so nothing is lost when the app is redeployed or restarted.
set -e

if [ -n "$RAILWAY_VOLUME_MOUNT_PATH" ]; then
  export DATA_DIR="${DATA_DIR:-$RAILWAY_VOLUME_MOUNT_PATH/data}"
  export TEMPLATES_DIR="${TEMPLATES_DIR:-$RAILWAY_VOLUME_MOUNT_PATH/templates}"
fi

# Copy the templates shipped with the app (bjai, bjiot, ...) into the persistent
# template folder, without overwriting templates that were edited on the site.
if [ -n "$TEMPLATES_DIR" ] && [ "$TEMPLATES_DIR" != "/app/templates_store" ]; then
  mkdir -p "$TEMPLATES_DIR"
  for t in /app/templates_store/*/; do
    [ -d "$t" ] || continue
    name=$(basename "$t")
    [ -d "$TEMPLATES_DIR/$name" ] || cp -r "$t" "$TEMPLATES_DIR/$name"
  done
fi
mkdir -p "${DATA_DIR:-/app/data}"

exec gunicorn -w 2 --threads 4 -t 300 -b "0.0.0.0:${PORT:-8000}" app:app
