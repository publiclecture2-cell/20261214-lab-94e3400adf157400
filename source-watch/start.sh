#!/usr/bin/env bash
set -e
cd -- "$(dirname -- "$0")"
exec python3 -B server.py --with-drafts >> /tmp/source-watch-server.log 2>&1
