#!/usr/bin/env bash
# Pi Agent add-on startup. render_config.py (in /usr/local/lib/pi-agent) does all
# configuration work; this script supervises pi-web-sessiond, pi-web-server, and nginx.
set -uo pipefail

# stdout = `export NAME=value` lines, stderr = log lines (shown in the add-on Log tab).
RENDERED=$(python3 /usr/local/lib/pi-agent/render_config.py) || { echo "[ERROR] configuration failed; not starting" >&2; exit 1; }
eval "$RENDERED"

NODE_BIN="/usr/local/lib/pi-web-node/bin/node"
[ -x "$NODE_BIN" ] || NODE_BIN="$(command -v node)"

PI_WEB_ROOT="$(npm root -g)/@jmfederico/pi-web"
SESSIOND_ENTRY="${PI_WEB_ROOT}/dist/server/sessiond.js"
SERVER_ENTRY="${PI_WEB_ROOT}/dist/server/index.js"
if [ ! -f "$SESSIOND_ENTRY" ] || [ ! -f "$SERVER_ENTRY" ]; then
  echo "[ERROR] pi-web entrypoints missing under ${PI_WEB_ROOT}" >&2
  exit 1
fi

PI_VERSION_STR="$(pi --version 2>/dev/null || echo '(version check failed)')"
PI_WEB_VERSION_STR="$("$NODE_BIN" -e 'console.log(require(process.argv[1]).version)' "${PI_WEB_ROOT}/package.json" 2>/dev/null || echo '(unknown)')"
echo "[INFO] Pi ${PI_VERSION_STR}; agent dir: ${PI_CODING_AGENT_DIR}; pi-web ${PI_WEB_VERSION_STR}"

if [ -s /root/.pi-agent-problems ]; then
  echo "[WARN] Configuration problems detected:" >&2
  cat /root/.pi-agent-problems >&2
fi

WORKDIR="${PI_UI_WORKDIR:-/homeassistant}"
[ -d "$WORKDIR" ] || { echo "[WARN] working_directory ${WORKDIR} missing; using /" >&2; WORKDIR=/; }
cd "$WORKDIR" || true

mkdir -p "${PI_WEB_DATA_DIR}" "${XDG_CONFIG_HOME}"
rm -f "${PI_WEB_SESSIOND_SOCKET}"

nginx -t -c /etc/nginx/pi-agent.conf >/dev/null 2>&1 || { echo "[ERROR] nginx config is invalid" >&2; exit 1; }

STOP_FILE="/run/pi-agent-stopping"
rm -f "$STOP_FILE"
STOPPING=0
NGINX_PID=""
CHILD_PIDS=()

supervise() {
  local name="$1"; shift
  (
    local child_pid=""
    local rc=0
    # shellcheck disable=SC2329  # invoked indirectly by trap below
    stop_worker() {
      if [ -n "$child_pid" ]; then
        kill -TERM "$child_pid" 2>/dev/null || true
        wait "$child_pid" 2>/dev/null || true
      fi
      exit 0
    }
    trap stop_worker TERM INT

    while [ ! -f "$STOP_FILE" ]; do
      "$@" &
      child_pid=$!
      wait "$child_pid"
      rc=$?
      child_pid=""
      [ -f "$STOP_FILE" ] && exit 0
      echo "[WARN] ${name} exited (status ${rc}); restarting" >&2
      sleep 1 &
      child_pid=$!
      wait "$child_pid" 2>/dev/null || true
      child_pid=""
    done
  ) &
  CHILD_PIDS+=("$!")
}

stop_children() {
  : > "$STOP_FILE"
  if [ -n "$NGINX_PID" ]; then
    kill -TERM "$NGINX_PID" 2>/dev/null || true
  fi
  local i pid
  # Stop in reverse startup order: pi-web-server before pi-web-sessiond.
  for (( i=${#CHILD_PIDS[@]}-1; i>=0; i-- )); do
    pid="${CHILD_PIDS[$i]}"
    kill -TERM "$pid" 2>/dev/null || true
  done
  if [ -n "$NGINX_PID" ]; then
    wait "$NGINX_PID" 2>/dev/null || true
  fi
  local deadline=$((SECONDS + 8))
  for pid in "${CHILD_PIDS[@]}"; do
    while kill -0 "$pid" 2>/dev/null && [ "$SECONDS" -lt "$deadline" ]; do
      sleep 0.2
    done
    kill -KILL "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
  done
  rm -f "$STOP_FILE" "${PI_WEB_SESSIOND_SOCKET}"
}

shutdown() {
  [ "$STOPPING" -eq 1 ] && return
  STOPPING=1
  echo "[INFO] Shutting down pi-agent services..." >&2
  stop_children
  exit 0
}
trap shutdown TERM INT

# Start pi-web-sessiond and wait up to 30s for its Unix socket.
supervise "pi-web-sessiond" "$NODE_BIN" "$SESSIOND_ENTRY"
deadline=$((SECONDS + 30))
while [ ! -S "${PI_WEB_SESSIOND_SOCKET}" ]; do
  if [ "$SECONDS" -ge "$deadline" ]; then
    echo "[ERROR] pi-web-sessiond failed to create socket ${PI_WEB_SESSIOND_SOCKET} within 30s" >&2
    stop_children
    exit 1
  fi
  sleep 0.2
done
echo "[INFO] pi-web-sessiond ready (${PI_WEB_SESSIOND_SOCKET})"

# Start pi-web-server and wait up to 30s for the runtime API.
PI_WEB_PORT="${PI_WEB_PORT:-8504}"
supervise "pi-web-server" "$NODE_BIN" "$SERVER_ENTRY"
deadline=$((SECONDS + 30))
while ! curl -sf "http://127.0.0.1:${PI_WEB_PORT}/api/pi-web/runtime" >/dev/null 2>&1; do
  if [ "$SECONDS" -ge "$deadline" ]; then
    echo "[ERROR] pi-web-server failed to respond on 127.0.0.1:${PI_WEB_PORT} within 30s" >&2
    stop_children
    exit 1
  fi
  sleep 0.2
done
echo "[INFO] pi-web-server ready on 127.0.0.1:${PI_WEB_PORT}"

# Run nginx in the foreground via wait so SIGTERM/SIGINT traps fire immediately.
while [ "$STOPPING" -eq 0 ]; do
  nginx -c /etc/nginx/pi-agent.conf &
  NGINX_PID=$!
  wait "$NGINX_PID"
  nginx_rc=$?
  NGINX_PID=""
  [ "$STOPPING" -eq 1 ] && break
  echo "[WARN] nginx exited (status ${nginx_rc}); restarting" >&2
  sleep 1 &
  NGINX_PID=$!
  wait "$NGINX_PID" 2>/dev/null || true
  NGINX_PID=""
done
