#!/bin/bash
# Food Cat: install one unpacked build on this EC2 server and switch production to it.
#
#   bash install_build.sh /var/tmp/foodcat-deploy.XXXXXX/build-v1.1-7
#
# pull_latest_build.sh starts this script once it has fetched the latest build from S3.
# The installer prepares Python 3.12, the OpenMP runtime and the service account as needed.
# If the new service cannot start or become healthy, the installer restores the previous release.
set -euo pipefail

SRC=$(cd "$1" && pwd)
APP=/opt/foodcat
UNIT=/etc/systemd/system/foodcat.service
PYTHON=python3.12
CHECK_URL=http://127.0.0.1/api/version

say() { echo "[deploy] $*"; }

# 1. Prepare the server (install system packages only when missing).
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  say "First deploy: installing Python 3.12"
  dnf install -y -q python3.12 python3.12-pip >/dev/null
fi
if ! rpm -q libgomp libstdc++ >/dev/null; then
  say "Installing the OpenMP and C++ runtimes required by LightGBM"
  dnf install -y -q libgomp libstdc++ >/dev/null
fi
if ! id foodcat >/dev/null 2>&1; then
  say "First deploy: creating the foodcat user"
  useradd --system --no-create-home --home-dir /var/lib/foodcat --shell /sbin/nologin foodcat
fi
install -d -m 755 "$APP" "$APP/releases"

# 2. Put the new build next to the older ones, with its own Python packages
BUILD=$("$PYTHON" -c 'import json, sys; print(json.load(open(sys.argv[1]))["build_name"])' "$SRC/build-info.json")
DEST="$APP/releases/$BUILD-$(date -u +%Y%m%d%H%M%S)"
say "Installing $BUILD"
cp -r "$SRC" "$DEST"
"$PYTHON" -m venv "$DEST/.venv"
"$DEST/.venv/bin/pip" install --quiet --disable-pip-version-check --no-input --only-binary=:all: -r "$DEST/requirements.txt"
say "Checking candidate Gunicorn startup and artifact loading as the service user"
runuser -u foodcat -- "$DEST/.venv/bin/python" -B "$DEST/deploy/smoke.py" --gunicorn
chown -R root:root "$DEST"
chmod -R go-w "$DEST"

# 3. Switch production to the new build
PREVIOUS=$(readlink -e "$APP/current" || true)
install -m 644 "$DEST/deploy/foodcat.service" "$UNIT"
systemctl daemon-reload
systemctl enable --quiet foodcat
ln -sfn "$DEST" "$APP/current"

# 4. Check that the new build really answers
answers() {
  curl -fsS --max-time 3 "$CHECK_URL" 2>/dev/null |
    "$PYTHON" -c 'import json, sys; sys.exit(json.load(sys.stdin).get("build_name") != sys.argv[1])' "$1" 2>/dev/null
}
wait_for_build() {
  local deadline=$((SECONDS + 60))
  while (( SECONDS < deadline )); do
    if answers "$1"; then
      return 0
    fi
    sleep 2
  done
  return 1
}
if systemctl restart foodcat && wait_for_build "$BUILD"; then
  say "Production now runs $BUILD"
  # Keep the three newest builds, so there is always an older one to go back to.
  find "$APP/releases" -mindepth 1 -maxdepth 1 -type d -printf '%T@ %p\n' | sort -rn | tail -n +4 | cut -d' ' -f2- | xargs -r rm -rf
  exit 0
fi

say "$BUILD did not answer in time. The last lines of its log:"
journalctl -u foodcat -n 30 --no-pager || true
if [ -n "$PREVIOUS" ] && [ -d "$PREVIOUS" ] && [ "$PREVIOUS" != "$DEST" ]; then
  OLD=$("$PYTHON" -c 'import json, sys; print(json.load(open(sys.argv[1]))["build_name"])' "$PREVIOUS/build-info.json")
  say "Rolling back to $OLD"
  systemctl stop foodcat
  install -m 644 "$PREVIOUS/deploy/foodcat.service" "$UNIT"
  systemctl daemon-reload
  ln -sfn "$PREVIOUS" "$APP/current"
  if systemctl start foodcat && wait_for_build "$OLD"; then
    say "Rolled back: production runs $OLD again"
    rm -rf "$DEST"
  fi
else
  systemctl stop foodcat
fi
exit 1
