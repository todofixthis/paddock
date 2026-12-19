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

5. With the server running (start a run and leave it open in another terminal, or run
   step 2 again and stop before quitting), fetch OpenCode's API description and the
   client's help.

   ```bash
   port=$(docker port paddock-server-opencode 4096/tcp | head -n 1 | sed 's/.*://')
   pw=$(docker inspect paddock-server-opencode --format '{{range .Config.Env}}{{println .}}{{end}}' | sed -n 's/^OPENCODE_PASSWORD=//p')
   curl -sS -u "opencode:$pw" "http://127.0.0.1:$port/doc"
   docker run --rm paddock-opencode:latest opencode --help
   ```

   If `/doc` answers 404, run `docker run --rm paddock-opencode:latest opencode serve --help`
   and fetch the route it names for the API description instead. If the password
   variable isn't `OPENCODE_PASSWORD` or the user isn't `opencode`, read the right
   names from `docker inspect paddock-server-opencode`.

6. Paste all of the output back into the session, and attach `create.bin`, `reuse.bin`,
   `create-split.bin` and `reuse-split.bin` themselves: the next decision needs where
   the banner starts relative to the row the `docker run` line began. Include the
   `--dump` listings, what you saw on screen for each run (where the banner landed),
   the API description and both `--help` outputs.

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

   Expected: no `Resume with:` hint, because no transcript was saved.

3. Send one message, then quit. Start Claude Code, send a short message, wait for the
   reply, then type `/exit`.

   ```bash
   uv run paddock
   ```

   Expected: the last lines are `Resume with:` and a `paddock -- --resume <uuid>`
   command. Run that command, and check Claude Code shows the earlier conversation.

4. Run two subcommands. Each must run and print no hint, and Claude Code must not
   reject `--session-id` ahead of the subcommand.

   ```bash
   uv run paddock -- --version
   uv run paddock -- mcp list
   ```

   If either fails on `--session-id`, stop and tell the maintainer: `get_run_args`
   then needs to skip known subcommands too.

5. Repeat step 3 on a Linux host as well as on macOS. On Linux, check the host user
   can read the transcript, since a directory that root creates inside the container
   with mode 0700 would be unreadable to you and hide every hint.

   ```bash
   ls -ld ~/.claude/projects/*/
   ls -l ~/.claude/projects/*/*.jsonl | head
   ```

   Expected: your own user owns, or can read, each project directory and its `.jsonl`
   file. If either is unreadable to you (owned by root with mode 0700, say), report
   the `ls` output: that is the failure that hides every hint. On Linux it can show up
   as early as step 2: the run quits before any message, so no hint is expected there
   anyway, and the failure stays hidden until step 3 prints no hint either. Run the
   `ls` after step 3 whatever happened.

6. Paste back the `Resume with:` output from step 3, the results of both commands in
   step 4, and the `ls` output from step 5.
