# Reproducing the garbled exit output (issue #124)

Run these steps on your own Mac or Linux host, in a paddock checkout with Docker
running and OpenCode's image buildable. Run everything from the repository root unless
a step says otherwise. `capture.py` is `docs/superpowers/plans/repro/capture.py`.

1. Build the bundled image, then point your user config at it.

   ```bash
   docker build --build-arg AGENT=opencode -t paddock-opencode:latest -f images/opencode.Dockerfile images
   ```

   In `~/.config/paddock/config.toml`, copy the paired-run block from
   `docs/usage/agents/opencode.rst`: the top-level `image` and
   `agents.opencode.server.image` both set to `paddock-opencode:latest`, and
   `[agents.opencode.server.volumes]` mounting your projects' parent directory at its
   own path, written as `pwd -P` prints it and ending in `:rw`.

2. Use a terminal at least 120 columns wide. Run paddock from a directory under the
   parent directory you mounted in step 1: with `uv run paddock`, that is this
   checkout, so the checkout must sit under that parent. Otherwise the run stops with
   `Server "opencode" does not have <path> mounted read-write at the same path`.
   Capture a run that creates the server, then one that reuses it. In each, wait for
   OpenCode to draw its interface, then quit it.

   ```bash
   docker rm -f paddock-server-opencode
   python3 -I docs/superpowers/plans/repro/capture.py --out create.bin -- uv run paddock --agent=opencode
   python3 -I docs/superpowers/plans/repro/capture.py --out reuse.bin -- uv run paddock --agent=opencode
   ```

   Note whether the banner on exit draws over paddock's own output, and over which
   lines. The `create.bin` run has no earlier server to find, so it also prints the
   server's `docker run` command.

3. Repeat both captures with paddock printing each `docker run` command one option per
   line, through `docs/superpowers/plans/repro/one-option-per-line.patch`. Apply it,
   capture, and revert it:

   ```bash
   git apply docs/superpowers/plans/repro/one-option-per-line.patch
   docker rm -f paddock-server-opencode
   python3 -I docs/superpowers/plans/repro/capture.py --out create-split.bin -- uv run paddock --agent=opencode
   python3 -I docs/superpowers/plans/repro/capture.py --out reuse-split.bin -- uv run paddock --agent=opencode
   git apply -R docs/superpowers/plans/repro/one-option-per-line.patch
   ```

4. List the cursor movements in each capture.

   ```bash
   for f in create reuse create-split reuse-split; do echo "== $f"; python3 -I docs/superpowers/plans/repro/capture.py --dump "$f.bin"; done
   ```

5. With the server running, fetch OpenCode's API description and the client's help.
   Paddock never stops the server, so it is still up after step 3. Check with
   `docker ps --filter name=paddock-server-opencode`. If it isn't listed, start it with
   `uv run paddock --agent=opencode` in another terminal, without `capture.py`, so the
   captures from steps 2 and 3 stay as they are.

   ```bash
   port=$(docker port paddock-server-opencode 4096/tcp | head -n 1 | sed 's/.*://')
   pw=$(docker inspect paddock-server-opencode --format '{{range .Config.Env}}{{println .}}{{end}}' | sed -n 's/^OPENCODE_PASSWORD=//p')
   curl -sS -u "opencode:$pw" -o openapi.json -w '%{http_code} %{content_type}\n' "http://127.0.0.1:$port/openapi.json"
   docker run --rm paddock-opencode:latest opencode --help
   ```

   Expected: `200` and a content type starting `application/json`.

   - `text/html` means `/openapi.json` has moved. The server's web interface answers
     any path it doesn't route, `/doc` included, with `200` and an HTML page.
     `opencode serve --help` names no route, so ask the maintainer rather than
     guessing one.
   - `000` means the server isn't reachable. Check it's running with `docker ps` and
     that `$port` isn't empty.
   - `401` means the password or user is wrong, often because `$pw` came back empty.
     If the password variable isn't `OPENCODE_PASSWORD` or the user isn't `opencode`,
     read the right names from `docker inspect paddock-server-opencode`.

6. Paste all of the output back into the session, and attach `create.bin`, `reuse.bin`,
   `create-split.bin`, `reuse-split.bin` and `openapi.json` themselves: the next
   decision needs where the banner starts relative to the row the `docker run` line
   began, and the sessions routes and fields in the API description. Include the
   `--dump` listings, what you saw on screen for each run (where the banner landed),
   the status line `curl` printed and the `opencode --help` output.

# Checking Claude Code's session ID and resume hint (issue #124)

Run these steps on your own Mac or Linux host, in a paddock checkout with Docker
running. Claude Code's image can't be built in a cloud session, whose `RUN` steps get
no network, so this check is yours to run.

1. Build the bundled image, then point your user config at it.

   ```bash
   docker build --build-arg AGENT=claude -t paddock-claude:latest -f images/claude.Dockerfile images
   ```

   In `$XDG_CONFIG_HOME/paddock/config.toml` (by default
   `~/.config/paddock/config.toml`; see `docs/usage/configuration.rst`), set the
   top-level `image` to `paddock-claude:latest` and `agent = "claude"`.

2. Quit before any message. Start Claude Code, then type `/exit` at once.

   ```bash
   uv run paddock
   ```

   Expected: no `Resume with paddock, not the agent's own command:` hint, because no
   transcript was saved.

3. Send one message, then quit. Start Claude Code, send a short message, wait for the
   reply, then type `/exit`.

   ```bash
   uv run paddock
   ```

   Expected: Claude Code prints its own `claude --resume <uuid>` hint, then paddock's
   last lines are `Resume with paddock, not the agent's own command:` and a
   `paddock -- --resume <uuid>` command with the same UUID. Run paddock's command
   through `uv run` (`uv run paddock -- --resume <uuid>`), and check Claude Code shows
   the earlier conversation. Quitting that resumed run prints no paddock hint, since
   your own `--resume` already chose the session.

   If the two UUIDs differ, Claude Code ignored paddock's `--session-id`. If paddock's
   hint is missing, run step 5's `ls` on this host too. Either way, carry on with the
   remaining steps and report it in step 6.

4. Run two subcommands. Each must run and print no hint, and Claude Code must not
   reject `--session-id` ahead of the subcommand.

   ```bash
   uv run paddock -- --version
   uv run paddock -- mcp list
   ```

   If either fails on `--session-id`, carry on and report it in step 6: `get_run_args`
   then needs to skip known subcommands too.

5. Check the host user can find step 3's transcript. Paddock looks for it on the host,
   as you, in a directory the container creates as root: if you can't search that
   directory, paddock prints no hint and no warning. Run this on macOS after step 3,
   with `<uuid>` from step 3's `paddock -- --resume <uuid>` line, or from Claude Code's
   own `claude --resume <uuid>` line if paddock printed none. If you have a Linux host,
   also run step 1 there, then step 3, then this. With no Linux host, say so in step 6.

   ```bash
   find ~/.claude/projects -mindepth 1 -maxdepth 1 -type d ! -user "$USER" -exec ls -ld {} +
   ls -l ~/.claude/projects/*/<uuid>.jsonl
   ```

   Expected: the first command lists nothing, since you own every project directory, and
   the second lists the transcript. A directory the first lists that you can't search
   (owned by root with mode 0700, say) is the failure that hides every hint. On Linux
   that failure looks like nothing more than a missing hint, so run both commands
   whatever step 3 showed.

6. Paste back step 2's last lines, step 3's last lines from Claude Code's own
   `Resume this session with:` to paddock's command, whether the resumed run showed the
   earlier conversation and printed no hint on exit, the results of both commands in
   step 4, and step 5's output for each host, naming which host each came from.
