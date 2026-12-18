# Agent run usability: #124 and #125

Running OpenCode under paddock works out of the box. Running Omnigent with Claude Code
took hand-built images, manual mounts and a replayed OAuth redirect. This design covers
the fixes paddock itself owns from that trial. The goal is for Omnigent to need no more
setup than OpenCode, except for Databricks routing, which stays an opt-in recipe.

Build in this order, one branch and pull request each:

1. #124, OpenCode: markers around the agent's output, clean exit output, and a resume
   hint.
2. #124, Claude Code and Omnigent: the same resume hint. Ship all three agents' hints in
   one release.
3. #125, part 1: the `omni` link, a shared Omnigent config, and setup docs.
4. #125, part 2: the ADR on build arguments that choose what to install, then the
   Databricks recipe.

#126, forwarding OAuth loopback callbacks, waits for paddock's subcommands. See
"Deferred: #126" below.

## Goals, non-goals and anti-goals

Goals:

- Paddock marks where the agent's output starts and ends, for people and for agents
  running end-to-end tests.
- When an agent exits, its exit banner prints cleanly below paddock's own output.
- After an OpenCode, Claude Code or Omnigent run, the last thing paddock prints is the
  paddock command that resumes the session.
- `omnigent setup` runs once and applies to every later Omnigent run.
- A rule, recorded in an ADR, for when a bundled Dockerfile takes a build argument that
  chooses what to install.
- A recipe for Databricks routing with Omnigent.

Non-goals:

- Databricks routing in the bundled image. The bundled image gains no `uv`, `sudo` or
  `databricks` CLI.
- Forwarding OAuth callbacks, and a `paddock login` command (#126).
- A smooth `omnigent setup`. Until `paddock login` exists, setting up a client's
  sign-in may take manual steps.
- Fixing in paddock what belongs upstream. "Upstream fixes" lists the workarounds this
  design leaves in place until the upstream project fixes them.

Anti-goals, which would make the work a failure even if it ran:

- The default Omnigent image grows by any extra.
- A shared Omnigent config breaks ADR 027's rule that no two running clients share a
  token file, or couples two running clients.
- The resume hint names a session the run didn't use.

## #124: markers, exit output and the resume hint

### What the code does today

`run()` in `src/paddock/__main__.py` logs the image, the agent and each mount to stderr.
It then prints the whole `docker run` argument list to stdout with `shlex.join`, and only
after that calls `subprocess.run`. `_start_server()` prints the server's argument list the
same way when it creates the server. Paddock writes nothing while the client runs, so the
garbling in #124 is not two writers racing. OpenCode's exit banner draws over lines that
were already on screen.

The banner overwrote the mount lines, which sit above the row where OpenCode started.
The working hypothesis is that OpenCode moves the cursor up by a count of lines that
ignores soft wrapping. The `docker run` line is one logical line that wraps across many
rows, so that count lands too high. This is unconfirmed.

### Reproduce first

Follow `superpowers:systematic-debugging`. Use the `e2e-testing` skill to get Docker
working in a cloud session. Run the bundled OpenCode client against its server in a
pseudo-terminal of a fixed width (with `script` or Python's `pty`), quit it, and capture
the raw byte stream. Find the escape sequences that move the cursor. Cover a run that
creates the server and one that reuses it, since only the first prints the server's
argument list. Then rerun with the argument lists printed one argument per line, to test
the hypothesis.

### Keep the argument lists

Keep printing both `docker run` argument lists on a normal run. If the reproduction
confirms that soft wrapping is the trigger, print each list across several lines, one
option and its value per line, joined by ` \` line continuations, so it still pastes into
a shell as one command. No printed line is then longer than a typical terminal. Drop
the argument lists from a normal run only if the reproduction shows that keeping them
makes the fix much more complex, and say why on #124. If the cause is in OpenCode
itself, also report it upstream (see "Upstream fixes").

### Markers

Paddock prints a start marker on its own line just before it starts the client, and an
end marker on its own line once the client has exited. The end marker names the client's
exit code. Both go to stderr with paddock's other log lines and are silenced by
`--quiet`. Both begin with a fixed prefix that an end-to-end test can match, and that no
agent prints. The builder picks the wording; for example:

```text
▶️ paddock: opencode started
⏹️ paddock: opencode exited with code 0
```

`.agents/skills/e2e-testing/` learns to find an agent's output between the markers.

### The resume hint

The resume hint is the last thing paddock prints, after the end marker, so the reader
sees the paddock command after the agent's own resume line. It reads `Resume with:`
followed by a command line:

- the user's own paddock arguments before the first `--`, unchanged, so any `--image`,
  `--volume` or `--agent-server` the run used carries over;
- then `--` and the client's resume arguments.

The user's arguments after `--` are left out, since they may hold a one-off prompt.
Paddock prints no hint on a dry run, after a run with a replacement command (ADR 007),
or when the client finds no session. Finding no session never changes paddock's exit
code, which stays the client's.

A new optional client hook on `BaseAgent`, in `src/paddock/agents/__init__.py`, returns
the resume arguments or `None`. Each client finds its session its own way:

- **OpenCode** asks its server. Paddock holds the connection and the password, and
  `OpenCodeServer.is_ready` shows how to call the server over HTTP Basic. The hook picks
  the session updated most recently after the client started whose directory is the
  workdir, and returns `["-s", <id>]`. Two clients in one workdir share one server
  (ADR 019), so more than one session can qualify; then the hook returns `None` rather
  than guess. Before building this, confirm from the running server's API description
  that it lists sessions with their directory and update time, and look for anything
  that ties a session to the client that made it, which would make the hint exact.
- **Claude Code** takes `--session-id <uuid>`, which the 2.1.345 binary accepts. Paddock
  generates a UUID before the run and passes it with that flag. After the run, the hook
  returns `["--resume", <uuid>]` only if Claude Code saved a transcript under that ID:
  `<uuid>.jsonl` in a subdirectory of `~/.claude/projects/` on the host, which the client
  mounts at `/root/.claude`. A run that quit before the first message, or ran `--help`,
  `--version` or a subcommand such as `mcp list`, saves none and gets no hint. Find the
  file by its name rather than by working out Claude Code's directory name for the
  workdir, which isn't documented. Paddock passes no `--session-id`, and prints no hint,
  when the user's own arguments already choose a session: `--resume`, `-r`,
  `--continue`, `-c`, `--session-id`, `--from-pr` or `--teleport`. If the user switches
  session inside the run, with `/clear` or `/resume`, the hint still names the session
  paddock started, which the run did use.
- Passing `--session-id` needs a second optional hook on `BaseAgent`, which adds
  arguments before any client runs. `get_server_args()` and `prepare_run()` run only for
  clients paired with a server, and `ClaudeAgent` has none. A hook keeps
  `.agents/rules/project.md`'s rule that a new client needs no edit to the orchestrator.
- **Omnigent** takes `--resume <id>` after `omnigent claude`, where the ID is an
  Omnigent conversation ID such as `conv_abc123`. The conversations live on the server.
  Its `GET /v1/sessions` sorts by update time, and each row carries the `host_id` that
  ran it, though the API can't filter by host. The hook asks for sessions by update
  time and picks the latest one updated after the client started whose host is this
  run's. Update time, not creation time, so a run that resumed a conversation still
  gets a hint. The host is the per-run identity from #125 part 1, so build part 1's
  identity first or alongside. Confirm that a row's `host_id` has the same form as the
  ID paddock sets, a bare 32-character UUID in hexadecimal.

Omnigent can print its own resume hint with another command's prefix, through
`OMNIGENT_RESUME_COMMAND_PREFIX`. The prefix replaces only `omnigent` and keeps the
`claude` subcommand, which paddock's command already contains, so paddock can't use it.
Omnigent also records the active conversation in a `bridge.json` under the container's
`/tmp`, which is gone once paddock removes the container.

## #125 part 1: `omni`, a shared config and setup docs

- In `images/omnigent-claude.Dockerfile`, link `/opt/omnigent/bin/omni` onto the `PATH`
  next to `omnigent`. Omnigent 0.25.0 declares both entry points, pointing at the same
  `omnigent.cli:main`. Check `omni --version` in the `omnigent-claude` case of
  `.github/scripts/smoke-test.sh`.
- Give every Omnigent client one shared config directory. Omnigent reads
  `OMNIGENT_CONFIG_HOME` for `config.yaml`, `secrets.json` and a few smaller files, such
  as its record of disabled MCP servers. The token file, `auth_tokens.json`, stays in
  `~/.omnigent`. Paddock mounts one host
  directory under `$XDG_STATE_HOME/paddock/omnigent/` into every client and sets
  `OMNIGENT_CONFIG_HOME` to its container path. Each run keeps its own `/root/.omnigent`
  and token, as ADR 027 requires. Keep the directory beside the run directories in
  `src/paddock/agents/omnigent/rundirs.py`.
- `config.yaml` also holds the host identity, `host_id`, which
  `omnigent/host/identity.py` reads and writes through the same path. A shared file would
  register every client as one Omnigent host. ADR 027 found that two clients sharing one
  `~/.omnigent` are coupled, and a shared host identity may be the cause. So paddock sets
  `OMNIGENT_HOST_ID` and `OMNIGENT_HOST_NAME` on every client, both together: Omnigent
  reads them before the file and writes nothing. Each run directory keeps its own
  identity in a file paddock writes once and reads on later runs. Where a run
  directory already has a `config.yaml` with a `host_id`, paddock seeds the file from
  it, so an existing run directory doesn't register as a new host on the server, which
  can't delete hosts (ADR 027). This is the one thing paddock takes from the old file.
  Prove the separation
  with an end-to-end test of two clients running at once, each starting a Claude Code
  session in its own container.
- Set `OMNIGENT_DISABLE_KEYRING=1` on every client. Omnigent then always keeps its
  secrets in the shared `secrets.json`. Installing a keyring backend in the image instead
  gains nothing: a Secret Service backend needs a D-Bus session and an unlocked keyring
  daemon in the container, and loses every secret when paddock removes the container. A
  file backend such as `keyrings.alt` writes outside `OMNIGENT_CONFIG_HOME`, so it needs
  a mount of its own, and protects the secrets no better than the `0600` `secrets.json`.
  The variable also stops an extra that happens to pull in a keyring backend from moving
  the secrets.
- Check whether this needs a new ADR or a superseding one for ADR 027, since it changes
  what a run mounts. Use `phx:writing-adrs`.
- Document `paddock omnigent setup` and `paddock omni setup` in
  `docs/usage/agents/omnigent.rst`: what setup writes, and that it applies to every later
  run. Say that every Omnigent client can read and write the shared `secrets.json`, next
  to the existing warning about the shared Claude Code volume. Omnigent rewrites
  `config.yaml` through a temporary file with a fixed name, and also writes to it while
  a client runs, so two clients writing at once can lose one change; say so. A user who
  already ran
  setup has a `config.yaml` in one run directory, which the shared config doesn't read;
  the docs tell them to run setup once more. Paddock 2 is in beta, so paddock doesn't
  migrate it.

## #125 part 2: build arguments that choose what to install

### What the research found

Omnigent 0.25.0 declares 33 extras, counting `all`. The bundled client only ever runs
`omnigent claude`, and none of the extras adds anything to that command once installed:

- Most are for Omnigent's server or for sandboxes: databases, key management, cloud
  sandboxes, Kubernetes, Slack, load testing.
- `bedrock` and `vertex` add `boto3` and `google-auth` for Omnigent's own model adapters.
  `omnigent claude` reaches Bedrock and Vertex through Claude Code's own support, which
  needs only environment variables such as `CLAUDE_CODE_USE_BEDROCK`. `tracing` is
  mostly server-side instrumentation, and `agents-sdk` serves the OpenAI Agents harness.
- `copilot`, `cursor` and `antigravity` add a Python SDK for another harness, which also
  needs that harness's own CLI on the `PATH`, and a client that runs it.
- `databricks`, the extra that prompted #125, needs the `databricks` CLI, `uv`, `sudo`
  and four mounts as well.

So `OMNIGENT_EXTRAS` doesn't give the user who raised #125 what they need: a Databricks
user writes a Dockerfile regardless. No other extra needs it either.

Claude Code and OpenCode gain nothing from such an argument. Both are npm packages with
no optional parts a user chooses: their optional dependencies are platform binaries that
npm picks itself. Their users extend them at run time instead, with plugins and MCP
servers, which live under the agent's own config directory.

Coding agents paddock might bundle later split the same way:

- GitHub Copilot CLI (`@github/copilot`), Pi (`@mariozechner/pi-coding-agent`) and Gemini
  CLI (`@google/gemini-cli`) are npm packages. Their optional dependencies are platform
  binaries or native helpers that npm picks itself. They take extensions at run time,
  into the user's home directory, so what they need from paddock is a place for that
  state to persist, not a build argument.
- Aider (`aider-chat`) is a Python package with extras, like Omnigent. Its `help` extra
  works inside a client once installed, at a large cost in image size. Its `browser`
  extra serves a web interface on a port, and paddock clients publish no ports. Its
  `playwright` extra needs browsers and system libraries.

Choosing what to install at build time is a need of agents packaged for Python, and even
there an optional part rarely works inside a paddock client with nothing else added.

### The rule for the ADR

Write the ADR with `phx:writing-adrs`. Frame it as a rule for every bundled agent,
present and future:

> A bundled Dockerfile takes a build argument that chooses what to install only for an
> optional part the agent's own package declares, such as a pip extra, that works inside
> a paddock client, as paddock runs it, for the command paddock runs, with nothing else
> added. The argument installs that part at the version the image pins. A part that also
> needs system packages, another CLI, credentials, mounts or a published port gets no
> build argument; the docs give a recipe for a Dockerfile of the user's own that starts
> from the bundled image. An extension the agent installs itself at run time gets no
> build argument either; what it needs is a place for the agent's state to persist.

The ADR records the research above as its evidence, names `AGENT` (ADR 022) as the one
earlier build argument that chooses what to install, and explains how the rule relates
to ADR 016, which pins versions but chooses nothing.

### `OMNIGENT_EXTRAS`: awaiting a decision

Under the rule, no Omnigent extra qualifies today, so the default is to drop
`OMNIGENT_EXTRAS`: the ADR then records that no bundled agent takes such an argument yet,
and part 2 ships the ADR and the Databricks recipe. If the argument ships anyway, as
speculative, build it as follows:

- Add `ARG OMNIGENT_EXTRAS=` to `images/omnigent-claude.Dockerfile`, empty by default.
  When it is empty, install `omnigent==${OMNIGENT_VERSION}` exactly as today. When it is
  set, install `omnigent[${OMNIGENT_EXTRAS}]==${OMNIGENT_VERSION}`. Place the `ARG`
  directly above the install step, as the comment at the top of the file explains. It
  carries no `# renovate:` annotation, since it pins nothing.
- Add an `omnigent-claude` entry with an extra set to the `image` matrix in
  `.github/workflows/project.yml`, which needs a build-arguments field, and have the
  smoke test import the extra's module.
- Add the argument to the `omnigent-claude.Dockerfile` table in `README.rst` and to
  `docs/usage/agents/omnigent.rst`, with an example under `build.args`.

### The Databricks recipe

Put it in `docs/usage/agents/omnigent.rst`. It contains:

- A Dockerfile that starts `FROM` the locally built bundled image and installs
  `omnigent[databricks]` into `/opt/omnigent` at the same version as the base, as
  #125's workaround does, then adds `uv`, `sudo` and the `databricks` CLI. Follow the
  download and checksum rules the bundled Dockerfiles follow. A `FROM` line can't change
  the base's build arguments, so the recipe doesn't use `OMNIGENT_EXTRAS`.
- Instructions to build that Dockerfile under its own tag and set `image` to it, with
  #125's warning: a `build.dockerfile` that points at the bundled Dockerfile under the
  same tag replaces the derived image.
- `ENV DATABRICKS_CONFIG_FILE=/root/.databricks/databrickscfg`, so the CLI's profiles and
  its token cache share one directory.
- A `volumes` block mounting host directories at `/root/.databricks`,
  `/etc/claude-code`, `/root/.ucode` and `/root/.cache/uv`, each with a line on what it
  holds and what breaks without it. Take these from the table in #125's second comment.
  The uv cache directory must be separate from the host's own uv cache. Mark the
  `/root/.cache/uv` mount and `sudo` as workarounds for ucode, linked to the upstream
  report.
- The manual sign-in step from #126: replay the browser's failed redirect inside the
  client with `docker exec`. It is needed twice, once for Omnigent and once for ucode.
  Replace it once `paddock login` exists.
- A trust warning. These mounts hold credentials that every Omnigent client can read and
  write. The managed settings in `/etc/claude-code` apply to every later Claude Code
  session in any project.

## Deferred: #126

Forwarding OAuth loopback callbacks waits until paddock has subcommands
(`docs/future/cli-subcommands.md`). Then the callback ports open only while
`paddock login` runs a client's sign-in, and stay closed during normal runs. Record this
in `docs/future/` as part of this work:

- add `paddock login` to `cli-subcommands.md`: it runs a client's sign-in, such as
  `omnigent setup`, with that client's callback ports forwarded;
- add a `docs/future/` entry for the forwarding itself, carrying the design so far: a
  relay container in the client's network namespace
  (`docker run --rm -i --network container:<client>`), loopback-only listeners, ports
  read only from the user config's global section, and no default ports on agent
  classes, since a project file can choose the agent (ADR 017). Include the merphx
  comment on #125 about detecting a missing sign-in and starting it on the first run.

## Upstream fixes

Paddock keeps these workarounds until the upstream project fixes the cause. Raise them
upstream after the paddock work above.

- **ucode (`databricks/ucode`)** records its own path, from `shutil.which("ucode")`, as
  Claude Code's `apiKeyHelper`. Under `uvx` that path is inside uv's cache, so the
  recipe has to mount the cache. ucode could record a command that survives a cache
  clean. This is ucode's behaviour, not the `databricks` CLI's.
- **ucode** writes Claude Code's managed settings through a hardcoded `/usr/bin/sudo`,
  even when it already runs as root. It could skip `sudo` when it is root, or find it on
  the `PATH`.
- **The `databricks` CLI** signs in only through a loopback redirect on port 8020. A sign-in
  flow that works without a browser on the same machine, such as a device code or
  pasting the redirect URL, would remove the need for #126 for Databricks. Check whether
  the CLI already has one before raising it.
- **Omnigent** keeps the host identity, which is state, in `config.yaml`, which is user
  config. Keeping it apart, for example under `OMNIGENT_DATA_DIR`, would let a shared
  config work without paddock setting `OMNIGENT_HOST_ID`.
- **Omnigent**'s message for a missing `databricks` extra suggests `uv tool install`
  however Omnigent was installed. Omnigent's own `onboarding/extra_install.py` already
  builds the right command for the other extras; the `databricks` message could use it.
- **Omnigent** records the active conversation in `bridge.json` under `/tmp`, where a
  wrapper running it in a container loses it. Keeping that record under
  `OMNIGENT_DATA_DIR`, or a resume prefix that replaces the subcommand too, would let
  paddock print its hint without asking the server.
- **Omnigent** rewrites `config.yaml` through a temporary file with a fixed name, so two
  processes writing at once can lose a change. A unique temporary name and a lock would
  make a shared config safe.
- **OpenCode**: report the exit banner drawing over earlier output, if the reproduction
  shows the cause is OpenCode's renderer.

## What stays with the builder

- The resume hook's name and signature, and the markers' wording.
- Directory and file names for the shared Omnigent config and the per-run identity.
- Test layout, following `.agents/rules/project.md` and `.agents/rules/testing.md`.
