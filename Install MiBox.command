#!/bin/bash
# Compatibility entry point: only open MoBox; never install or select a device on launch.
set -eu
cd "$(dirname "$0")"
exec python3 -m fixer
