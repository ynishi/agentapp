#!/bin/sh
# Start a release. Usage: draft.sh <version>
set -eu
echo "drafted ${AGENTAPP_FLOW_SUBJECT}: version ${1:-unnamed} (by ${AGENTAPP_ACTOR})"
