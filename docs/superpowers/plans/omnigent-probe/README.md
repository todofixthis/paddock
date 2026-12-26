# Omnigent probe without Docker

Runs the pinned Omnigent release's server and clients as plain processes, so a session
that can't build paddock's images can still see what a client registers on the server.
It was last run on 2026-12-26 against omnigent 0.26.0 and Claude Code 2.1.352.

Never send a message in the Claude Code pane: it would call a model. `client.sh` starts
Claude Code with an empty environment and `ANTHROPIC_BASE_URL=http://127.0.0.1:9`.

```bash
# A scratch directory outside the repository; every script takes it as $PROBE.
export PROBE=/tmp/omnigent-probe && mkdir -p "$PROBE"
v=$(rg -o 'ARG OMNIGENT_VERSION=(\S+)' -r '$1' images/omnigent-claude.Dockerfile)
uv venv -q -p 3.12 "$PROBE/venv" && uv pip install -q --python "$PROBE/venv/bin/python" "omnigent==$v"
# CLAUDE_BIN names a Claude Code binary; install one with npm into $PROBE if none is at hand.
export CLAUDE_BIN=$PROBE/node_modules/.bin/claude
nohup docs/superpowers/plans/omnigent-probe/start-server.sh >"$PROBE/server.log" 2>&1 &
timeout 60 sh -c 'until curl -s --noproxy "*" -o /dev/null -f http://127.0.0.1:18000/health; do sleep 1; done'
# Signs in with paddock's own account code and writes a token for clients a and b.
uv run python docs/superpowers/plans/omnigent-probe/login.py "$PROBE"
# One client per tmux session, each with its own host ID.
a=$(python3 -c 'import uuid; print(uuid.uuid4().hex)')
tmux new-session -d -s probe-a -x 140 -y 45 "docs/superpowers/plans/omnigent-probe/client.sh a $a; sleep 600"
sleep 25 && tmux capture-pane -p -t probe-a | tail -5
curl -s --noproxy '*' -H "Authorization: Bearer $(cat "$PROBE/token")" 'http://127.0.0.1:18000/v1/sessions?limit=5'
# Quit the client, then stop everything the probe started.
tmux send-keys -t probe-a '/exit' Enter && sleep 8 && tmux kill-session -t probe-a
pkill -f "$PROBE/venv/bin/"
```
