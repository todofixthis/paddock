#!/bin/bash
# Starts a throwaway Omnigent server with accounts on, on loopback port 18000.
set -eu
: "${PROBE:?set PROBE to a scratch directory}"
mkdir -p "$PROBE/srv"
export HOME="$PROBE/srv" OMNIGENT_DATA_DIR="$PROBE/srv/data"
export OMNIGENT_AUTH_ENABLED=1 OMNIGENT_AUTH_PROVIDER=accounts
export OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME=paddock-admin
# A throwaway password for a loopback-only server that holds nothing.
export OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD=probe-admin-pw
export OMNIGENT_NO_UPDATE_CHECK=1 OMNIGENT_ACCOUNTS_AUTO_OPEN=0
exec "$PROBE/venv/bin/omnigent" server --host 127.0.0.1 --port 18000 \
  --database-uri "sqlite:///$PROBE/srv/omnigent.db"
