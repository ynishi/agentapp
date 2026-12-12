#!/bin/sh
# Check that every script of the sample parses.
set -eu
for script in scripts/*.sh; do
    sh -n "$script"
done
echo "the scripts parse"
