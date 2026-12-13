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
#!/usr/bin/env bash
set -eu
printf '%s\n' "$*" >> "$CALLS"
prefix=registry.test:5000/orders
case "$*" in
    'compose -f compose.yml config --images api')
        echo "$prefix:latest"
        ;;
    'compose -f compose.yml build '*)
        [[ $IMAGE_TAG == candidate ]]
        [[ ! -e fail-build ]] || exit 1
        cp build-id candidate
        ;;
    'image ls --no-trunc --format {{.ID}} '*)
        tag=${!#}
        if [[ -f ${tag##*:} ]]; then
            cat "${tag##*:}"
        fi
        ;;
    'tag '*)
        if [[ -f fail-tag ]]; then
            rm fail-tag
            exit 1
        fi
        printf '%s\n' "$2" > "${3##*:}"
        if [[ -f interrupt-rotation && $3 == "$prefix:previous" ]]; then
            rm interrupt-rotation
            kill -KILL "$PPID"
        fi
        ;;
    'compose -f compose.yml up -d '*)
        [[ $IMAGE_TAG == latest ]]
        cp latest running
        if [[ -f interrupt-switch ]]; then
            rm interrupt-switch
            kill -KILL "$PPID"
        fi
        if [[ -f fail-health ]]; then
            rm fail-health
            exit 1
        fi
        ;;
    'compose -f compose.yml exec -T api python -m src.healthcheck --ready')
        [[ ! -e fail-ready ]]
        ;;
    'compose -f compose.yml rm --stop --force api')
        rm -f running
        ;;
    'compose -f compose.yml --profile tools run '*)
        [[ $IMAGE_TAG == latest ]]
        ;;
    'image rm '*)
        rm "${3##*:}"
        ;;
esac
DOCKER
chmod +x bin/docker
export CALLS="$work/calls" PATH="$work/bin:$PATH" MIN_FREE_GB=0
run() { : > "$CALLS"; "$BASH" ./deploy.sh "$@" >log 2>&1; }
assert_tag() { [[ $(cat "$1") == "$2" ]]; }
id() { printf 'sha256:%064x' "$1"; }

a=$(id 1)
b=$(id 2)
x=$(id 3)
journal=.deploy.lock.transaction
printf '%s\n' "$a" > latest
printf '%s\n' "$x" > previous
printf '%s\n' "$b" > build-id
printf '%s\n' "$x" > 20261209

# Simulate SIGKILL after the container switches, then deploy the same image again.
touch interrupt-switch
if run deploy; then exit 1; fi
[[ -f $journal ]]
assert_tag latest "$b"
assert_tag previous "$x"
if run prune; then exit 1; fi
if run migrate; then exit 1; fi
DATABASE__ENABLED=true DATABASE__MIGRATE_ON_DEPLOY=true run deploy
! grep -q migrate "$CALLS" || exit 1
assert_tag latest "$b"
assert_tag previous "$a"
assert_tag 20261209 "$x"
[[ ! -e $journal && ! -e candidate ]]
run rollback
assert_tag latest "$a"
assert_tag previous "$b"
assert_tag running "$a"

# Interrupt after both tags changed but before the journal was removed.
printf '%s\n' "$x" > build-id
touch interrupt-rotation
if run deploy; then exit 1; fi
[[ -f $journal ]]
assert_tag latest "$x"
assert_tag previous "$a"
MIN_FREE_GB=99999999 run rollback
assert_tag latest "$a"
assert_tag previous "$b"
assert_tag running "$a"
[[ ! -e $journal ]]

touch fail-health
if run deploy; then exit 1; fi
assert_tag latest "$a"
assert_tag previous "$b"
assert_tag running "$a"
[[ ! -e $journal && ! -e candidate ]]

touch fail-tag
if run rollback; then exit 1; fi
assert_tag latest "$a"
assert_tag previous "$b"
assert_tag running "$a"
[[ ! -e $journal ]]

touch fail-build
if run deploy; then exit 1; fi
! grep -q ' up -d ' "$CALLS" || exit 1
rm fail-build
run deploy --no-cache
grep -Fxq 'compose -f compose.yml build --pull --no-cache api' "$CALLS"
run migrate
grep -Fxq 'compose -f compose.yml --profile tools run --rm --no-deps migrate python -m src.migrate --force' "$CALLS"

printf '%s\n' "$b" > build-id
touch fail-ready
if run deploy --strict-ready --no-cache; then exit 1; fi
grep -Fxq 'compose -f compose.yml build --pull --no-cache api' "$CALLS"
assert_tag latest "$x"
assert_tag previous "$a"
assert_tag running "$x"
[[ ! -e $journal && ! -e candidate ]]
run deploy
grep -Fq '就绪检查未通过' log
assert_tag latest "$b"
assert_tag previous "$x"
assert_tag running "$b"
[[ ! -e $journal && ! -e candidate ]]
rm fail-ready

rm latest previous running
touch fail-health
if run deploy; then exit 1; fi
[[ ! -e latest && ! -e previous && ! -e running && ! -e $journal && ! -e candidate ]]
run prune
grep -Fxq "image prune -f --filter label=io.fastapi-scaffold.image-name=registry.test:5000/orders" "$CALLS"
assert_tag 20261209 "$x"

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
    tools=("$work/python-only")
    if command -v jq >/dev/null; then
        mkdir "$work/jq-only"
        ln -s "$(command -v jq)" "$work/jq-only/jq"
        merge "$work/jq-only" "$work/original" > "$work/jq.json"
        diff <(python3 -m json.tool "$work/merged.json") <(python3 -m json.tool "$work/jq.json")
        tools+=("$work/jq-only")
    fi
    for path in "${tools[@]}"; do
        for malformed in 'invalid JSON' '[]' '{"registry-mirrors":[1]}' '{"registry-mirrors":null}'; do
            printf '%s\n' "$malformed" > "$work/original"
            if merge "$path" "$work/original" >/dev/null 2>"$work/error"; then exit 1; fi
            [[ -s "$work/error" ]]
            ! grep -Fq 'Traceback' "$work/error" || exit 1
        done
    done
)
echo "Deployment script checks passed ($BASH_VERSION)"
