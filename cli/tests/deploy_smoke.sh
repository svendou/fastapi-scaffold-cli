#!/usr/bin/env bash
# Run with bash 4.3 or newer. Docker calls are recorded in an isolated project.
set -eu
root=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cp "$root/deploy.sh" "$work/"
cd "$work"
touch compose.yml .env
mkdir bin python-only
ln -s "$(command -v python3)" python-only/python3
cat > bin/docker <<'DOCKER'
#!/bin/sh
printf '%s\n' "$*" >> "$CALLS"
case "$*" in
    'compose -f compose.yml config --images api') echo registry.test:5000/orders:latest ;;
    'image inspect -f '*':latest') echo sha256:old ;;
    'image ls '*) printf '%s\n' latest previous 1 2 3 4 5 6 ;;
esac
case "$*" in
    *"${FAIL_MATCH:-never matches}"*) exit 1 ;;
esac
DOCKER
chmod +x bin/docker
export CALLS="$work/calls" PATH="$work/bin:$PATH" MIN_FREE_GB=0
run() { : > "$CALLS"; "$BASH" ./deploy.sh "$@" >log 2>&1; }

DATABASE__ENABLED=true DATABASE__MIGRATE_ON_DEPLOY=true run deploy
if grep -q migrate "$CALLS"; then exit 1; fi
grep -Fxq 'compose -f compose.yml build api' "$CALLS"
grep -Eq '^image inspect registry.test:5000/orders:[0-9a-f]+$' "$CALLS"
run deploy --no-cache
if grep -q migrate "$CALLS"; then exit 1; fi
grep -Fxq 'compose -f compose.yml build --pull --no-cache api' "$CALLS"
if FAIL_MATCH='build api' run deploy; then exit 1; fi
if grep -q 'run --rm' "$CALLS"; then exit 1; fi
run migrate
grep -Fxq 'compose -f compose.yml --profile tools run --rm --no-deps migrate python -m src.migrate --force' "$CALLS"
if FAIL_MATCH='up -d' run deploy; then exit 1; fi
grep -Fxq 'tag registry.test:5000/orders:previous registry.test:5000/orders:latest' "$CALLS"
if FAIL_MATCH='tag ' run rollback; then exit 1; fi
if grep -q 'compose -f compose.yml up ' "$CALLS"; then exit 1; fi
MIN_FREE_GB=99999999 run rollback
run prune
grep -Fxq 'image rm registry.test:5000/orders:6' "$CALLS"
if FAIL_MATCH='image rm' run prune; then exit 1; fi

(
    # Import the same JSON writer that the mirror action uses; no host files are touched.
    merge() {
        "$BASH" -c 'source "$0" help >/dev/null; PATH=$1 write_mirror_config "$2" "$3"' \
            "$work/deploy.sh" "$1" "$mirror" "$2"
    }
    mirror=https://docker.m.daocloud.io
    merge "$work/empty" "$work/missing" > "$work/fresh.json"
    printf '{"debug":true,"registry-mirrors":["https://other.test","%s/"]}\n' "$mirror" > "$work/original"
    merge "$work/python-only" "$work/original" > "$work/merged.json"
    python3 - "$work" "$mirror" <<'PY'
import json
import sys
from pathlib import Path

work, mirror = Path(sys.argv[1]), sys.argv[2]
assert json.loads((work / "fresh.json").read_text()) == {"registry-mirrors": [mirror]}
assert json.loads((work / "merged.json").read_text()) == {
    "debug": True, "registry-mirrors": [mirror, "https://other.test"]
}
PY
    echo 'invalid JSON' > "$work/original"
    if merge "$work/python-only" "$work/original" >/dev/null 2>&1; then exit 1; fi
)
echo "Deployment script checks passed ($BASH_VERSION)"
