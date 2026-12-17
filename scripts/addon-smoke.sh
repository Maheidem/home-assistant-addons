#!/usr/bin/env bash
# Test one add-on before a release: unit tests, then build + start + check on each architecture.
#
#   scripts/addon-smoke.sh pi-agent              unit tests, host arch, amd64
#   ARCHES=amd64 scripts/addon-smoke.sh pi-agent only the listed arches (host, amd64)
#
# Settings (environment): MIN_FREE_GIB=30, ARCHES="host amd64", START_TIMEOUT=240 (seconds),
# IMAGE_PREFIX=addon-smoke. EXPECT_PI_VERSION overrides the pi version read from the Dockerfile
# (use it to prove that a failure is caught).
# The generic checks (build, start, healthy) work for any add-on folder.
# The checks marked "pi-agent" are written for pi-agent only.
# No LLM call, no real secret, no contact with Home Assistant. All option values are dummies.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ADDON="${1:?usage: addon-smoke.sh <add-on folder, for example pi-agent>}"
ADDON_DIR="$ROOT/$ADDON"
MIN_FREE_GIB="${MIN_FREE_GIB:-30}"
ARCHES="${ARCHES:-host amd64}"
START_TIMEOUT="${START_TIMEOUT:-240}"
PREFIX="${IMAGE_PREFIX:-addon-smoke}"
RUN_ID="$$"
LABEL="addon-smoke=$RUN_ID"
DUMMY_TOKEN="dummy-supervisor-token-$RUN_ID"
WORK="$(mktemp -d "$HOME/.addon-smoke.XXXXXX")"   # Docker (Colima) can see only folders under $HOME
FAILS=0
SUMMARY=()
T0=$SECONDS

cleanup() {
  docker ps -aq --filter "label=$LABEL" | xargs docker rm -f >/dev/null 2>&1
  docker images -q "$PREFIX-$ADDON" | sort -u | xargs docker rmi -f >/dev/null 2>&1
  rm -rf "$WORK" 2>/dev/null || { chmod -R u+rwX "$WORK" 2>/dev/null; rm -rf "$WORK"; }
}
trap cleanup EXIT
trap 'exit 130' INT TERM

# chk "name" command...  Run the command, print one PASS or FAIL line, count failures.
chk() {
  local name="$1" out; shift
  if out=$("$@" 2>&1); then
    echo "PASS  $name"; SUMMARY+=("PASS  $name")
  else
    echo "FAIL  $name"; SUMMARY+=("FAIL  $name"); FAILS=$((FAILS + 1))
    [ -z "$out" ] || echo "$out" | tail -8 | sed 's/^/        /'
    return 1
  fi
}

# --- values read from the add-on files (never typed twice) ---------------------------------
dockerfile_arg() { sed -n "s/^ARG $1=//p" "$ADDON_DIR/Dockerfile" | head -1; }
base_image() { awk -v a="$1" '/^build_from:/{f=1;next} f&&$1==a":"{print $2;exit}' "$ADDON_DIR/build.yaml"; }
host_arch() { case "$(uname -m)" in arm64|aarch64) echo aarch64 ;; *) echo amd64 ;; esac; }

# --- generic checks ------------------------------------------------------------------------
check_disk() {
  local free; free=$(df -g /System/Volumes/Data | awk 'NR==2{print $4}')
  [ "$free" -ge "$MIN_FREE_GIB" ] || { echo "free $free GiB, need $MIN_FREE_GIB GiB"; return 1; }
}
check_amd64_runs() {
  local m; m=$(docker run --rm --platform linux/amd64 alpine uname -m 2>&1) || { echo "$m"; return 1; }
  [ "$m" = x86_64 ] || { echo "amd64 container reports '$m'. Enable QEMU or Rosetta in Colima (colima start --vm-type vz --vz-rosetta, or binfmt)."; return 1; }
}
wait_for() { # wait_for <seconds> <command...>: poll until the command succeeds
  local end=$((SECONDS + $1)); shift
  while [ $SECONDS -lt $end ]; do "$@" && return 0; sleep 3; done; return 1
}
logs_have() { local l; l=$(docker logs "$1" 2>&1); [[ $l == *"$2"* ]]; }  # no pipe: grep -q would break it under pipefail
logs_count() { docker logs "$1" 2>&1 | grep -cF -- "$2"; }
logs_more() { [ "$(logs_count "$1" "$2")" -gt "$3" ]; }  # more than $3 matching lines
healthy() { [ "$(docker inspect -f '{{.State.Health.Status}}' "$1" 2>/dev/null)" = healthy ]; }
dx() { docker exec "$@"; }

# --- pi-agent checks -----------------------------------------------------------------------
write_dummy_options() { # $1 = arch work dir
  cat > "$1/data/options.json" <<'JSON'
{
  "default_provider": "dummy", "default_model": "dummy-model",
  "builtin_api_keys": [], "restrict_sensitive_files": true,
  "custom_providers": [{"name": "dummy", "base_url": "http://dummy.invalid/v1", "api_key": "dummy-key", "models": ["dummy-model"]}],
  "enable_mcp": true, "ha_mcp_url": "http://dummy.invalid/mcp-dummy-secret-path",
  "firecrawl_mcp_url": "https://dummy.invalid/firecrawl-dummy/mcp",
  "session_persistence": true, "terminal_font_size": 14, "terminal_theme": "dark",
  "working_directory": "/homeassistant"
}
JSON
  printf 'homeassistant:\n  name: Test\n' > "$1/ha/configuration.yaml"
}
pi_version_ok() { local v; v=$(dx "$1" pi --version 2>&1); [ "$v" = "$PI_EXPECT" ] || { echo "pi --version is '$v', expected '$PI_EXPECT'"; return 1; }; }
pi_start_log_ok() {
  local want
  for want in "Pi $PI_EXPECT; agent dir: /data/pi-agent" "MCP servers: homeassistant, ha, firecrawl" "Permission policy written" "Custom provider: dummy"; do
    logs_have "$1" "$want" || { echo "missing log line: $want"; docker logs "$1" 2>&1 | tail -12; return 1; }
  done
}
pi_runtime_ok() { [ "$(dx "$1" curl -s -m 10 -o /dev/null -w '%{http_code}' http://127.0.0.1:8504/api/pi-web/runtime)" = 200 ]; }
pi_session_ok() { # sessiond socket exists and pi-web runtime API answers 200
  wait_for 60 dx "$1" test -S /data/pi-web/sessiond.sock || { echo "no /data/pi-web/sessiond.sock"; return 1; }
  wait_for 60 pi_runtime_ok "$1" || { echo "pi-web runtime API did not answer 200"; return 1; }
}
pi_nginx_ok() { # nginx answers 200 with HTML
  local code
  code=$(dx "$1" curl -s -m 10 -o /tmp/index.html -w '%{http_code}' http://127.0.0.1:7681/)
  [ "$code" = 200 ] || { echo "nginx answered $code"; return 1; }
  dx "$1" grep -qiE '<!doctype html>|<html' /tmp/index.html || { echo "nginx response is not HTML"; return 1; }
}
pi_web_projects_ok() { # /api/projects answers 200 JSON containing /homeassistant
  local code
  code=$(dx "$1" curl -s -m 10 -o /tmp/projects.json -w '%{http_code}' http://127.0.0.1:7681/api/projects)
  [ "$code" = 200 ] || { echo "/api/projects answered $code"; return 1; }
  dx "$1" jq -e '(if type == "array" then . else (.projects // []) end) | any(.path == "/homeassistant")' /tmp/projects.json >/dev/null \
    || { echo "/api/projects does not contain /homeassistant"; return 1; }
}
pi_files_ok() {
  local f
  for f in /data/pi-agent/models.json /data/pi-agent/settings.json /data/pi-agent/pi-permissions.jsonc /data/pi-agent/mcp-manager/config.json /etc/pi-web/defaults.json /data/pi-web/projects.json; do
    dx "$1" test -s "$f" || { echo "missing $f"; return 1; }
  done
  [ "$(dx "$1" stat -c %a /data/pi-agent/mcp-manager/config.json)" = 600 ] || { echo "mcp-manager/config.json mode is not 600"; return 1; }
  dx "$1" jq -e '.servers.firecrawl.oauth.clientRegistration=="dcr" and (.servers.firecrawl.url|contains("dummy.invalid/firecrawl-dummy")) and (.enabledServers|index("homeassistant")!=null) and (.enabledServers|index("ha")!=null) and (.enabledServers|index("firecrawl")!=null)' /data/pi-agent/mcp-manager/config.json >/dev/null \
    || { echo "mcp-manager/config.json missing firecrawl oauth or enabledServers"; return 1; }
}
pi_no_token_ok() { # the dummy Supervisor token must be in no file
  ! dx "$1" grep -rlF -- "$DUMMY_TOKEN" /data /config /homeassistant /root 2>/dev/null | grep .
}
pi_models_ok() { dx -e PI_CODING_AGENT_DIR=/data/pi-agent "$1" pi --list-models 2>&1 | grep -q 'dummy.*dummy-model'; }
pi_packages_ok() { # package pins come from the Dockerfile
  local list pkg; list=$(dx -e PI_CODING_AGENT_DIR=/data/pi-agent "$1" pi list 2>&1)
  for pkg in $PI_PINS; do echo "$list" | grep -qF -- "$pkg" || { echo "pi list lacks $pkg"; return 1; }; done
  ! echo "$list" | grep -qF rpiv-web-tools || { echo "pi list still shows rpiv-web-tools"; return 1; }
}
pi_restart_ok() { # user toggles/keys survive a restart, connection keys are rebuilt, token file and projects.json stay intact
  local c=$1 n
  dx "$c" sh -c "jq '.enabledServers |= map(select(. != \"ha\")) | .servers.ha.url=\"http://changed.invalid\" | .servers.firecrawl.exposure=\"direct\" | .servers.firecrawl.oauth={clientRegistration:\"cimd\"} | .servers.mine={command:\"true\"}' /data/pi-agent/mcp-manager/config.json > /tmp/m && cat /tmp/m > /data/pi-agent/mcp-manager/config.json && echo '{\"dummy\":\"token-file\"}' > /data/pi-agent/mcp-auth.json" || return 1
  n=$(logs_count "$c" "MCP servers: homeassistant, ha, firecrawl")
  docker restart "$c" >/dev/null || return 1
  wait_for "$START_TIMEOUT" logs_more "$c" 'MCP servers: homeassistant, ha, firecrawl' "$n" || { echo "no start log after restart"; return 1; }
  pi_session_ok "$c" || return 1
  dx "$c" jq -e '.servers.mine.command=="true" and ((.enabledServers|index("ha"))==null) and (.servers.ha.url|contains("dummy.invalid/mcp-dummy")) and .servers.firecrawl.exposure=="direct" and .servers.firecrawl.oauth.clientRegistration=="dcr"' /data/pi-agent/mcp-manager/config.json >/dev/null \
    || { echo "mcp-manager/config.json after restart: user key/toggle lost or connection key not rebuilt"; return 1; }
  dx "$c" jq -e '.dummy=="token-file"' /data/pi-agent/mcp-auth.json >/dev/null || { echo "mcp-auth.json changed by the restart"; return 1; }
  dx "$c" jq -e '(if type == "array" then . else (.projects // []) end) | any(.path == "/homeassistant")' /data/pi-web/projects.json >/dev/null \
    || { echo "projects.json after restart does not contain /homeassistant"; return 1; }
}

# --- one architecture: build, start, check, restart, remove ---------------------------------
run_arch() {
  local arch=$1 plat=() tag c base d
  [ "$arch" = host ] && arch=$(host_arch)
  [ "$arch" = amd64 ] && plat=(--platform linux/amd64)
  [ "$arch" = aarch64 ] && plat=(--platform linux/arm64)
  tag="$PREFIX-$ADDON:$arch"; c="$PREFIX-$ADDON-$arch-$RUN_ID"; d="$WORK/$arch"
  base=$(base_image "$arch"); echo "== $arch (base $base) =="
  [ "$arch" = amd64 ] && { chk "[$arch] amd64 containers run on this host" check_amd64_runs || true; }
  chk "[$arch] docker build" docker build "${plat[@]}" --build-arg "BUILD_FROM=$base" -t "$tag" "$ADDON_DIR" || return
  mkdir -p "$d"/{data,config,ha}; write_dummy_options "$d"
  # The Supervisor mounts /data, /config and /homeassistant and sets SUPERVISOR_TOKEN.
  chk "[$arch] container starts" docker run -d "${plat[@]}" --name "$c" --label "$LABEL" -e "SUPERVISOR_TOKEN=$DUMMY_TOKEN" \
    -v "$d/data:/data" -v "$d/config:/config" -v "$d/ha:/homeassistant" "$tag" || return
  chk "[$arch] start log written" wait_for "$START_TIMEOUT" logs_have "$c" "Permission policy written" || { docker logs "$c" 2>&1 | tail -15; return; }
  chk "[$arch] container healthy" wait_for "$START_TIMEOUT" healthy "$c"
  if [ "$ADDON" = pi-agent ]; then
    chk "[$arch] pi-agent: pi --version = $PI_EXPECT" pi_version_ok "$c"
    chk "[$arch] pi-agent: start log lines" pi_start_log_ok "$c"
    chk "[$arch] pi-agent: sessiond socket exists and pi-web runtime answers 200" pi_session_ok "$c"
    chk "[$arch] pi-agent: nginx answers 200 with HTML" pi_nginx_ok "$c"
    chk "[$arch] pi-agent: /api/projects answers 200 with /homeassistant" pi_web_projects_ok "$c"
    chk "[$arch] pi-agent: generated files, mcp-manager/config.json mode 600" pi_files_ok "$c"
    chk "[$arch] pi-agent: Supervisor token in no file" pi_no_token_ok "$c"
    chk "[$arch] pi-agent: pi --list-models shows the dummy model" pi_models_ok "$c"
    chk "[$arch] pi-agent: pi list shows the pinned packages" pi_packages_ok "$c"
    chk "[$arch] pi-agent: restart keeps user toggles/keys in mcp-manager/config.json and projects.json" pi_restart_ok "$c"
  fi
  docker rm -f "$c" >/dev/null 2>&1
}

# --- main ------------------------------------------------------------------------------------
[ -f "$ADDON_DIR/config.yaml" ] || { echo "no add-on folder: $ADDON_DIR" >&2; exit 2; }
PI_EXPECT="${EXPECT_PI_VERSION:-$(dockerfile_arg PI_VERSION)}"
PI_PINS=$(grep -o 'pi install npm:[^ ]*' "$ADDON_DIR/Dockerfile" | sed 's/pi install npm://')
echo "add-on $ADDON, version $(sed -n 's/^version: *"\{0,1\}\([^"]*\).*/\1/p' "$ADDON_DIR/config.yaml")"

chk "disk: at least $MIN_FREE_GIB GiB free" check_disk
if [ -d "$ADDON_DIR/tests" ]; then
  chk "unit tests" bash -c "cd '$ADDON_DIR' && uv run --no-project --with pytest --with pyyaml pytest -q tests; r=\$?; find . -name __pycache__ -prune -exec rm -rf {} +; rm -rf .pytest_cache; exit \$r"
fi
for a in $ARCHES; do run_arch "$a"; done

echo; echo "== summary ($((SECONDS - T0)) s) =="
printf '%s\n' "${SUMMARY[@]}"
[ "$FAILS" -eq 0 ] && echo "RESULT: PASS" || echo "RESULT: FAIL ($FAILS failed)"
exit "$((FAILS > 0))"
