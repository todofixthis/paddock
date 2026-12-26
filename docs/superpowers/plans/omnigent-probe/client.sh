#!/bin/bash
# Runs one Omnigent client with the environment paddock's container gives it.
# Usage: client.sh <name> <host-id> [omnigent claude arguments...]
set -eu
: "${PROBE:?set PROBE to a scratch directory}"
: "${CLAUDE_BIN:?set CLAUDE_BIN to a Claude Code binary}"
name=$1
host_id=$2
shift 2
mkdir -p "$PROBE/work" "$PROBE/shared" "$PROBE/claude"
cd "$PROBE/work"
# An empty environment, so that no credential of the session's own reaches Claude Code.
exec env -i TERM=xterm-256color LANG=C.UTF-8 \
  HOME="$PROBE/home/$name" \
  PATH="$PROBE/venv/bin:$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin" \
  CLAUDE_CONFIG_DIR="$PROBE/claude" ANTHROPIC_BASE_URL=http://127.0.0.1:9 \
  OMNIGENT_NO_UPDATE_CHECK=1 OMNIGENT_DISABLE_KEYRING=1 \
  OMNIGENT_CONFIG_HOME="$PROBE/shared" \
  OMNIGENT_HOST_ID="$host_id" OMNIGENT_HOST_NAME="paddock-$name" \
  omnigent claude --server http://127.0.0.1:18000 "$@"
