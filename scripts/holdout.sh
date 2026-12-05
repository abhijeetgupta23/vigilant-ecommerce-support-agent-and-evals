#!/usr/bin/env bash
# Seal or open the hidden holdout tests.
#   HOLDOUT_KEY=... scripts/holdout.sh seal SRC_DIR   -> writes holdout/tests.tar.gz.enc from SRC_DIR/tests
#   HOLDOUT_KEY=... scripts/holdout.sh open DEST_DIR  -> unpacks the tests into DEST_DIR/tests
# The builder never runs this: see CLAUDE.md.
set -euo pipefail
: "${HOLDOUT_KEY:?set HOLDOUT_KEY}"
cd "$(dirname "$0")/.."
case "${1:-}" in
  seal) tar czf - -C "$2" tests | openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass env:HOLDOUT_KEY -out holdout/tests.tar.gz.enc ;;
  open) mkdir -p "$2"; openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:HOLDOUT_KEY -in holdout/tests.tar.gz.enc | tar xzf - -C "$2" ;;
  *) echo "usage: $0 seal SRC_DIR | open DEST_DIR" >&2; exit 2 ;;
esac
