---
name: e2e-testing
description: Use when checking paddock end to end — a manual, smoke or integration check that runs the real `paddock` command against real Docker containers rather than unit tests — including in a Claude Code cloud session where no docker daemon is running and image pulls fail. Also use after a change to paddock's Omnigent agent, server, image or version.
---

# E2E testing paddock

After a change to Omnigent's shared setup, host identities, run directories or resume hint, to its client or server class, or to its image or version, follow [omnigent-checks.md](omnigent-checks.md) for the Omnigent part of the change. The runbook uses the user's real Omnigent server and account, and upgrades the server's database one way. So get the user's go-ahead before you start it, unless they asked for these checks by name. If you can't ask, don't start it, and report its checks as not run.

Paddock's server containers are singletons: each server is one container, `paddock-server-<key>`, with `paddock-server-<key>-…` volumes, and both belong to the Docker daemon. So a scratch `HOME` doesn't isolate a real run that uses a server, which is an accepted trade-off: detect a server and raise it with the user, never work around it. A run uses a server when its agent has one, as `opencode` and `omnigent-claude` do, or when `--agent-server` or the scenario's config names one, even with a container command. After the preflight script below, and before each real run that uses a server, outside the runbook, run both commands in the scenario's environment, since `env -i` and a scratch `HOME` can select a different Docker daemon from your shell's:

```bash
env -i PATH="$PATH" HOME="$S/home" docker ps -a --filter 'name=^paddock-server-' --format '{{.Names}} {{.Status}}'
env -i PATH="$PATH" HOME="$S/home" docker volume ls -q --filter 'name=^paddock-server-'
```

If either prints a name that an earlier run of yours didn't create, or fails, stop. Tell the user what it printed, which check needs the real run, and what the run would do to that server, then do the run only if they agree. If you can't ask, report the check as not run. What the run would do: paddock removes a stopped server and creates one from the scenario's config on the existing volumes, and creates a missing one the same way. For Omnigent that upgrades the database one way with no backup, and the run then fails to sign in from a scratch `HOME`, so offer the runbook, which makes the backup. Against a running Omnigent server, a scratch `HOME` holds no stored password, so paddock resets the shared account's password, which signs out every running client, and registers a new host ID as `paddock-1`, which replaces the user's host of that name. A running OpenCode server stops the run unless the workdir lies under one of its mounts, which a scenario directory rarely does. Never rename, stop, remove or recreate a server you didn't create, never point Docker at another daemon to avoid one, and never run a `docker rm -f` or `docker volume rm` that paddock prints for one. If neither command prints `paddock-server-<key>` or a `paddock-server-<key>-…` volume for the server the run uses, the run creates that server, and Cleanup removes it. A `--dry-run` starts nothing and signs in to nothing, so it needs no such check.

The rest of this skill still applies to everything else you check. The runbook sets its own terminal and machine requirements, and the recipes in this skill don't meet them. Nor does the runbook need the preflight script below, which fails on a machine without `timeout`, such as stock macOS.

Run `.agents/skills/e2e-testing/scripts/preflight.sh` from the repo root first. It starts dockerd when none is running, pulls the base image, syncs the venv, and fails on any stray `PADDOCK_*` variable: an unknown name is a fatal config error, and a known one silently overrides the scenario's config, which is worse.

## Images

Only `mcr.microsoft.com` is reachable through the cloud egress proxy; Docker Hub, ECR Public and GHCR serve blobs from blocked CDN hosts. The base image is `mcr.microsoft.com/azurelinux/base/core:3.0` (`DEFAULT_E2E_IMAGE` in the preflight script). Build custom images `FROM` the base image, which needs no network, and tag them with a run-specific prefix.

## Invoking paddock

Run everything below from the repo root. Use the editable install through `E2E_BIN="$(uv run --no-sync python -c 'import sys; print(sys.prefix + "/bin/paddock")')"`, which follows `UV_PROJECT_ENVIRONMENT` and, unlike `which`, cannot fall through to another `paddock` on `PATH`. Do not use `uv run paddock`: in cloud sessions it adds an unrelated uv deprecation warning to stderr.

Every scenario passes `--agent=false` and an explicit container command, one `bash -c '…'` as the positional command, never after `--`, which would append it to the agent's `/bin/bash`. The exception is a scenario about an agent itself: without the flag the default agent is `claude`, which changes the container command to `claude` and mounts `~/.claude` read-write. Without a container command the shell agent runs an interactive `/bin/bash` that never exits under a pseudo-TTY.

Isolate each scenario in its own directory `$S` holding `home/` and a project directory. Give project directories basenames of `[a-z0-9-]` only: the basename goes into the container name, `paddock-<basename>-<agent-key>`, which paddock probes with `docker ps -a --filter name=^…$`, a regex, so a metacharacter silently makes the probe match nothing.

A dry run (`--dry-run`) prints the argv on stdout and log lines on stderr, and still runs `docker ps`. It runs the `.paddock` create-and-remove lifecycle only when the user config allowlists `project_toml`; by default it is never touched. Capture the streams separately when the scenario asserts which stream carried text.

A real run needs a pseudo-TTY because docker gets `-it`. `script` returns the wrapped exit status; the capture merges both streams with CRLF endings and may carry stray NUL bytes, so assert with `grep`. On macOS the first line also starts with a literal `^D`.

```bash
E2E_BIN="$(uv run --no-sync python -c 'import sys; print(sys.prefix + "/bin/paddock")')"
S=/tmp/e2e/c1; rm -rf "$S"; mkdir -p "$S/home/.config/paddock" "$S/c1-project"
# paddock mounts the resolved workdir, and /tmp is a symlink on macOS
S="$(cd "$S" && pwd -P)"
printf 'image = "mcr.microsoft.com/azurelinux/base/core:3.0"\nagent = false\n[config.allowlist]\nproject_toml = true\n' > "$S/home/.config/paddock/config.toml"
# dry run
env -i PATH="$PATH" HOME="$S/home" "$E2E_BIN" --workdir="$S/c1-project" --agent=false --dry-run >"$S/out" 2>"$S/err"; echo "exit=$?"
# real run
cat > "$S/run.sh" <<RUN
#!/bin/bash
env -i PATH="$PATH" HOME="$S/home" "$E2E_BIN" --workdir="$S/c1-project" --agent=false bash -c 'grep " $S/c1-project/.paddock " /proc/mounts; touch $S/c1-project/.paddock/x 2>&1 | grep -q "Read-only file system" && echo RO_OK; true'
RUN
chmod +x "$S/run.sh"
# script(1) flags differ: BSD on macOS, util-linux elsewhere
if [ "$(uname)" = Darwin ]; then timeout 120 script -q /dev/null "$S/run.sh" </dev/null >"$S/out" 2>&1; else timeout 120 script -qec "$S/run.sh" /dev/null >"$S/out" 2>&1; fi; echo "exit=$?"
grep -c "^RO_OK" "$S/out"; ls -d "$S/c1-project/.paddock" 2>/dev/null || echo "removed after exit"
```

## Asserting

The workdir mounts `rw` and `.paddock` mounts `ro`. Setting `config.project_dir_readonly = false` in the user config is the only way `.paddock` mounts `rw`.

A build runs only on a real run, never under `--dry-run`, and logs `Image build: triggered` or `Image build: skipped (up to date)`. Relative `build.dockerfile` and `build.context` paths resolve against the workdir from every source, so keep a scenario's Dockerfile inside its workdir or give absolute paths. Build output repeats each `RUN` line, so match the container's own output at line start (`grep "^extra="`) rather than counting a substring.

A real run's capture holds the container's output between two marker lines paddock logs to stderr: `▶️ paddock: <agent key> started` and `⏹️ paddock: <agent key> exited with code <n>`. The agent key is `false` under `--agent=false`, otherwise the agent's name, such as `claude`: substitute it in the patterns below. Assert on container output between the markers: above the start marker paddock prints its `docker run` command, which repeats the container command's text, so a match over the whole capture can count that line too. Read the container's exit code from the end marker. Match the markers on their `paddock: <agent key> …` text, never on the emoji or at line start: an agent's interface can leave the cursor mid-line, so the end marker may follow other text. A dry run prints neither marker.

```bash
# the container's output only
sed -n '/paddock: false started/,/paddock: false exited with code/p' "$S/out" | grep -c "RO_OK"
# the container's exit code
sed -n 's/.*paddock: false exited with code \([0-9]*\).*/\1/p' "$S/out"
```

`--quiet` drops all of paddock's own output: the markers, the resume hint, every log line and the printed `docker run` command. Under it both commands above find nothing without failing, so match over the whole capture and take the exit code from `script`'s status.

A run of an agent that names its session prints a resume hint after the end marker, as paddock's last two lines: `Resume with paddock, not the agent's own command:`, then the command. Assert on that literal label: `claude` prints its own `claude --resume <id>` line above the end marker, which is not paddock's hint. A run with a positional container command never prints the hint, so no `--agent=false` scenario does, and a new `claude` session prints it only after at least one message.

- Host state before and after: `.paddock` creation and removal, and files written through the workdir mount, which arrive root-owned.
- Exit status: paddock exits with docker's return code; a config error exits 1; `--dry-run` exits 0.
- Warnings and errors: grep the literal strings under `src/paddock`, not the docs.

## Cleanup

Remove only what the run created, guarding each against an empty list: `docker rm -f $(docker ps -aq --filter name=<prefix>)` and `docker rmi $(docker images -q --filter reference='<prefix>*')`. Never remove the base image; other sessions may share the daemon. The name prefix doesn't match a server. Remove server `<key>` only if, before your first run that used it, neither server command above printed `paddock-server-<key>` or a `paddock-server-<key>-…` volume. Run the removal in the same environment as those commands, or it can delete the user's server on another daemon:

```bash
D=(env -i PATH="$PATH" HOME="$S/home" docker)
"${D[@]}" rm -f paddock-server-<key>
"${D[@]}" volume ls -q --filter 'name=^paddock-server-<key>-' | while read -r v; do "${D[@]}" volume rm "$v"; done
"${D[@]}" network rm paddock-server-<key>
```

Otherwise leave that server, its volumes and its network, and tell the user what the run changed. Leave `paddock-client-…` volumes either way and name them in your report: neither server command lists them, so you can't tell whose they are.
