#!/bin/sh
# Build a release. Usage: build.sh [all]
set -eu
target="${1:-all}"
if [ "$target" != "all" ]; then
    echo "unknown target: $target"
    exit 3
fi
echo "built ${AGENTAPP_FLOW_SUBJECT} (it was ${AGENTAPP_FLOW_STATE})"
