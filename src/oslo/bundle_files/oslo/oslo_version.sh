#!/bin/sh
# Reports the version of the OSLO operations installed in operations.d and whether their
# files are unchanged (checked against SHA256SUMS of the bundle). Read by OSLO at every
# discovery. Output lines: "oslo_bundle version=<v>", "oslo_bundle integrity=ok|modified" and,
# if /etc/os-release names it, "oslo_host os=<PRETTY_NAME>" (e.g. "SUSE Linux Enterprise
# Server 15 SP6"), shown by OSLO as the operating system of the host.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
OPS=$(dirname "$HERE")
if [ -r "$HERE/VERSION" ]; then
    echo "oslo_bundle version=$(head -n 1 "$HERE/VERSION")"
else
    echo "oslo_bundle version=none"
fi
if [ -r "$HERE/SHA256SUMS" ] && (cd "$OPS" && sha256sum -c --quiet --status oslo/SHA256SUMS); then
    echo "oslo_bundle integrity=ok"
else
    echo "oslo_bundle integrity=modified"
fi
OS_RELEASE=${OSLO_OS_RELEASE:-/etc/os-release}
if [ -r "$OS_RELEASE" ]; then
    pretty=$(sed -n 's/^PRETTY_NAME=//p' "$OS_RELEASE" | head -n 1 | tr -d '"' | tr -cd '[:print:]')
    [ -n "$pretty" ] && echo "oslo_host os=$pretty"
fi
exit 0
