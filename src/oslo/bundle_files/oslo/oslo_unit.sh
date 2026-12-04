#!/bin/sh
# Starts, stops and reads services and containers that OSLO manages as custom instances.
# Runs as root. Only units listed in oslo/allowed_units next to this script are touched; the
# file belongs to the host (not part of the bundle, kept on updates), one entry per line:
#
#   service scc_daemon.service
#   container my-container
#
#   oslo_unit.sh status <service|container> <name>
#   oslo_unit.sh start  <service|container> <name>
#   oslo_unit.sh stop   <service|container> <name>
#   oslo_unit.sh list
#
# Output: "oslo_unit status=<running|stopped|starting|stopping|failed> detail=<text>" for one
# unit, "oslo_unit allowed=<kind> <name> status=<status>" per entry for list.
set -u
# OSLO_TEST_PATH: only for tests (stand-ins for systemctl and docker).
PATH=${OSLO_TEST_PATH:+$OSLO_TEST_PATH:}/usr/bin:/bin:/usr/sbin:/sbin
HERE=$(cd "$(dirname "$0")" && pwd)
ALLOWED=${OSLO_ALLOWED_UNITS:-$HERE/allowed_units}

fail() {
    echo "[ERROR]: $*"
    exit 1
}

allowed() {
    [ -r "$ALLOWED" ] || return 1
    grep -v '^[[:space:]]*#' "$ALLOWED" | awk -v k="$1" -v n="$2" '$1 == k && $2 == n { found = 1 } END { exit !found }'
}

service_status() {
    state=$(systemctl is-active "$1" 2>/dev/null)
    case "$state" in
        active) echo "running $state" ;;
        activating | reloading) echo "starting $state" ;;
        deactivating) echo "stopping $state" ;;
        failed) echo "failed $state" ;;
        *) echo "stopped ${state:-unknown}" ;;
    esac
}

container_status() {
    command -v docker >/dev/null 2>&1 || { echo "failed docker-missing"; return; }
    info=$(docker inspect -f '{{.State.Status}} {{.State.ExitCode}}' "$1" 2>/dev/null) \
        || { echo "failed not-found"; return; }
    state=${info% *}
    code=${info#* }
    case "$state" in
        running) echo "running $state" ;;
        restarting | created) echo "starting $state" ;;
        removing) echo "stopping $state" ;;
        exited) if [ "$code" = 0 ]; then echo "stopped exited(0)"; else echo "failed exited($code)"; fi ;;
        dead) echo "failed dead" ;;
        *) echo "stopped $state" ;;
    esac
}

status_of() {
    if [ "$1" = service ]; then service_status "$2"; else container_status "$2"; fi
}

ACTION=${1:-}
if [ "$ACTION" = list ]; then
    [ -r "$ALLOWED" ] || fail "$ALLOWED is missing; list the services and containers OSLO may manage there"
    grep -v '^[[:space:]]*#' "$ALLOWED" | while read -r kind name _; do
        case "$kind" in service | container) ;; *) continue ;; esac
        set -- $(status_of "$kind" "$name")
        echo "oslo_unit allowed=$kind $name status=$1"
    done
    exit 0
fi

[ $# -eq 3 ] || fail "usage: $0 status|start|stop service|container <name>"
KIND=$2
NAME=$3
case "$KIND" in service | container) ;; *) fail "unknown kind: $KIND" ;; esac
echo "$NAME" | grep -Eq '^[A-Za-z0-9@_.:-]{1,200}$' || fail "invalid name: $NAME"
allowed "$KIND" "$NAME" || fail "$KIND $NAME is not listed in $ALLOWED"

case "$ACTION" in
    status) ;;
    start | stop)
        if [ "$KIND" = service ]; then
            systemctl "$ACTION" "$NAME" || fail "systemctl $ACTION $NAME failed"
        else
            docker "$ACTION" "$NAME" >/dev/null || fail "docker $ACTION $NAME failed"
        fi
        ;;
    *) fail "unknown action: $ACTION" ;;
esac
set -- $(status_of "$KIND" "$NAME")
echo "oslo_unit status=$1 detail=$2"
