# Agent run usability: #124, #125 and #126

Running OpenCode under paddock works out of the box. Running Omnigent with Claude Code
took hand-built images, manual mounts and a replayed OAuth redirect. This design covers
the three issues that came out of that trial. The goal is for Omnigent to need no more
setup than OpenCode, except for Databricks routing, which stays opt-in.

The three issues are independent. Build them in this order, one branch and pull request
each:

1. #124: clean exit output, and a resume hint.
2. #125, part 1: the `omni` link, a shared Omnigent config, and setup docs.
3. #125, part 2: the `OMNIGENT_EXTRAS` build argument, with an ADR.
4. #126: forward OAuth loopback callbacks into the client, with an ADR, then the
   Databricks recipe docs.

## Goals, non-goals and anti-goals

Goals:

- When an agent exits, its exit banner prints cleanly below paddock's own output.
- After an OpenCode run, paddock prints the paddock command that resumes the session.
- `omnigent setup` runs once and applies to every later Omnigent run.
- A user adds Omnigent extras through `build.args`, without maintaining a Dockerfile.
- A CLI in the client that signs in through a loopback redirect completes its sign-in
  from the host's browser.

Non-goals:

- Databricks routing in the bundled image. The user chose a documented recipe instead
  (see "Approaches"). The bundled image gains no `uv`, `sudo` or `databricks` CLI.
- A `paddock login` command, or an agent hook that detects missing sign-in and starts
  it. Record both in `docs/future/cli-subcommands.md`. That file's open question about
  reserved words must be settled before any subcommand ships.
- Resume hints for Claude Code and Omnigent. The hook added for #124 lets them come later.

Anti-goals, which would make the work a failure even if it ran:

- A project file can make paddock listen on a host port.
- The default Omnigent image grows by any extra.
- A shared Omnigent config breaks ADR 027's rule that no two running clients share a
  token file.

## #124: exit output and the resume hint

### What the code does today

`run()` in `src/paddock/__main__.py` logs the image, the agent and each mount to stderr.
It then prints the whole `docker run` argument list to stdout with `shlex.join`, and only
after that calls `subprocess.run`. Paddock writes nothing while the client runs, so the
garbling in #124 is not two writers racing. OpenCode's exit banner draws over lines that
were already on screen.

The working hypothesis is that OpenCode's renderer returns the cursor to a row it
recorded at start-up and draws the banner from there without clearing each line. The
`docker run` line is one logical line that wraps across many rows, which may be what
throws that row off. This is unconfirmed.

### Design

1. Reproduce first, following `superpowers:systematic-debugging`. Run the bundled
   OpenCode client against its server in a pseudo-terminal (for example with `script`
   or Python's `pty`), quit it, and capture the raw byte stream. Use the `e2e-testing`
   skill to get Docker working in a cloud session. Find the escape sequences that move
   the cursor up. Then repeat the run without the `docker run` line, to see whether its
   length is the trigger.
2. Stop printing the `docker run` argument lists on a normal run: the client's, and the
   server's, which `_start_server()` prints when it creates the server. Print them only
   with `--dry-run`, where they are the point of the run. The reproduction covers a run
   that starts the server as well as one that reuses it. Removing it is worth doing whatever the
   reproduction shows: it is the longest thing paddock prints, and a user rarely reads
   it. If the reproduction shows another cause, fix that cause as well. If the cause is
   in OpenCode itself, report it upstream and link the report from #124.
3. Add an optional client hook to `BaseAgent` in `src/paddock/agents/__init__.py` that
   runs after the client exits and returns the agent arguments that resume the session,
   or `None`. Paddock then prints `Resume with:` and a command line: the user's own
   paddock arguments before the first `--`, unchanged, then `--` and the hook's
   arguments. The user's arguments after `--` are left out, since they may hold a
   one-off prompt; the hint says so in a short note. Paddock prints no hint after a run
   with a replacement command (ADR 007), whose arguments the agent never sees. (Design
   call, made after review: copying the flags keeps any `--image`, `--volume` or
   `--agent-server` the run used.)
4. Implement the hook for `OpenCodeAgent` through its server. Paddock already holds the
   connection and the password, and `OpenCodeServer.is_ready` shows how to call the
   server over HTTP Basic. Ask the server for its sessions and pick the one most recently
   updated after the client started whose directory is the workdir. The filter on start
   time stops a second client on the same server from supplying the wrong session.
   Return `["-s", <session id>]`.

Before building step 4, confirm from the running server's API description (OpenCode
serves one) that it lists sessions with their directory and update time. If it does not,
drop the resume hint and say so on #124. Don't scrape the client's terminal output
instead: paddock doesn't capture it, and capturing it would break the TUI.

The hook prints nothing on a dry run, on a failed server call, or when no session
matches. A failure to find a session never changes paddock's exit code, which stays the
client's.

## #125: Omnigent extras, `omni` and a shared config

### Part 1: `omni`, the shared config and setup docs

- In `images/omnigent-claude.Dockerfile`, link `/opt/omnigent/bin/omni` onto the `PATH`
  next to `omnigent`. Omnigent 0.25.0's wheel declares both entry points, pointing at
  the same `omnigent.cli:main`. Check `omni --version` in the `omnigent-claude` case of
  `.github/scripts/smoke-test.sh`.
- Give every Omnigent client one shared config directory. Omnigent reads
  `OMNIGENT_CONFIG_HOME` for its `config.yaml` and `secrets.json`, and only for those:
  its token file, `auth_tokens.json`, stays in `~/.omnigent`. Verified in the 0.25.0
  wheel's `omnigent/config.py` and `omnigent/onboarding/secrets.py`. So paddock mounts
  one host directory under `$XDG_STATE_HOME/paddock/omnigent/` into every client, and
  sets `OMNIGENT_CONFIG_HOME` to its container path. Each run keeps its own
  `/root/.omnigent` and token, as ADR 027 requires.
- `config.yaml` also holds Omnigent's host identity, the `host:` section with
  `host_id`, which `omnigent/host/identity.py` reads and writes through the same path.
  A shared file would register every client as one Omnigent host. ADR 027 found that two
  clients sharing one `~/.omnigent` are coupled, and a shared host identity may be the
  cause. So paddock sets `OMNIGENT_HOST_ID` and `OMNIGENT_HOST_NAME` on every client, both
  together: Omnigent reads them before the file and writes nothing. Each run directory
  keeps its own identity in a file paddock writes once and reads on later runs. (Design
  call, made after review.) Prove the separation with an e2e test of two clients running
  at once, each starting a Claude Code session in its own container.
- Set `OMNIGENT_DISABLE_KEYRING=1` on every client, so Omnigent always stores its
  secrets in the shared `secrets.json`, not in a keyring that may or may not exist in the
  image. (Design call, made after review.)
- A user who already ran `omnigent setup` has a `config.yaml` in one of the run
  directories, which the shared config doesn't read. Paddock 2 is still in beta, so the
  docs tell them to run setup once more, and paddock doesn't migrate. (Design call.) The builder picks the directory
  names; keep them beside the existing run directories in
  `src/paddock/agents/omnigent/rundirs.py`.
- Check whether this needs an ADR 027 amendment or a new ADR. It changes what a run
  mounts, which ADR 027 describes. Use `phx:writing-adrs`.
- Document `paddock omnigent setup` and `paddock omni setup` in
  `docs/usage/agents/omnigent.rst`: what setup writes, and that it applies to every
  later run. Say that the shared `secrets.json` is readable and writable by every
  Omnigent client, next to the existing warning about the shared Claude Code volume.

### Part 2: the `OMNIGENT_EXTRAS` build argument

- Write the ADR the issue asks for first. Apart from `AGENT` (ADR 022), this is the
  first build argument in a bundled Dockerfile that chooses what to install rather than
  pinning a version (ADR 016).
- Add `ARG OMNIGENT_EXTRAS=` to `images/omnigent-claude.Dockerfile`, empty by default.
  When it is empty, install `omnigent==${OMNIGENT_VERSION}` exactly as today. When it is
  set, install `omnigent[${OMNIGENT_EXTRAS}]==${OMNIGENT_VERSION}`. Place the `ARG`
  directly above the install step, following the pin-placement comment at the top of the
  file. It carries no `# renovate:` annotation, since it pins nothing.
- Smoke test: add an `omnigent-claude` entry with `OMNIGENT_EXTRAS=databricks` to the
  `image` matrix in `.github/workflows/project.yml`. Its build step passes only `AGENT`
  today, so the matrix needs a build-arguments field. When the argument is set, the smoke
  test imports the extra's module.
- Docs: add the argument to the `omnigent-claude.Dockerfile` table in `README.rst` and to
  `docs/usage/agents/omnigent.rst`, with the `build.args` example from #125.

### The Databricks recipe

Write this after #126 lands, so the recipe needs no manual `docker exec curl` step. Put
it in `docs/usage/agents/omnigent.rst`. It contains:

- A Dockerfile that starts `FROM` the locally built bundled image and installs
  `omnigent[databricks]` into `/opt/omnigent` at the same version as the base, as #125's
  workaround does, then adds `uv`, `sudo` and the `databricks` CLI. Follow the download
  and checksum rules the bundled Dockerfiles follow. A `FROM` line can't change the
  base's build arguments, so the recipe doesn't use `OMNIGENT_EXTRAS`; that argument is
  for a user who wants an extra and nothing else. (Design call, made after review.)
- Instructions to build that Dockerfile under its own tag and set `image` to it, with
  #125's warning: a `build.dockerfile` pointing at the bundled Dockerfile under the same
  tag replaces the derived image.
- `ENV DATABRICKS_CONFIG_FILE=/root/.databricks/databrickscfg`, so the CLI's profiles
  and its token cache share one directory.
- A `volumes` block mounting host directories at `/root/.databricks`,
  `/etc/claude-code`, `/root/.ucode` and `/root/.cache/uv`, with a line on what each
  holds and what breaks without it. Take these from the table in #125's second comment.
  The uv cache directory must be separate from the host's own uv cache.
- `callback_ports = [8020]` under `agents.omnigent-claude` in the user config's global
  section.
- A trust warning. These mounts hold credentials that every Omnigent client can read and
  write. The managed settings in `/etc/claude-code` apply to every later Claude Code
  session in any project.

The top-level `volumes` setting already exists for clients, so the recipe needs no new
config key.

## #126: forward OAuth loopback callbacks

### Design

While a client runs, paddock listens on the host's `127.0.0.1:<port>` for each callback
port configured for that client. For each connection it starts a relay container that
joins the client's network namespace (`docker run --rm -i --network container:<client>`)
and connects to the client's `127.0.0.1:<port>`. Paddock copies bytes both ways between
the host socket and the relay's stdin and stdout.

A container sharing the client's network namespace reaches a listener bound to the
client's loopback, which a published port can't. It needs nothing in the agent's own
image, so it works for every bundled image and for users' own images alike. The relay
image is one small image, pinned by digest with a `# renovate:` annotation, as ADR 016
requires.

Decisions for the ADR to record:

- Forward only while the client runs. Start the listeners after `docker run` has created
  the client, and stop them when it exits.
- If a host port is already in use, warn and skip that port. Don't fail the run: the
  user may not sign in during this run at all.
- Listen on loopback only, as servers publish their ports (ADR 019).
- Agent classes declare no default callback ports. A project file may choose the
  agent (ADR 017), so a class default would let a project file make paddock listen on a
  host port. The user config is the only place ports come from. (Design call, made after
  review.)
- Read `agents.<name>.callback_ports` from the user config's global section only, as
  ADR 019 does for `agents.<name>.server`. A project file's value is discarded with a
  warning (ADR 020), and a `[projects]` entry that sets it is a validation error.
- A dry run starts no listeners.

Paddock now waits on the client with `subprocess.run`, so the listeners need to run
beside it, in threads or with `asyncio`. That is the builder's call. The relay joins the
client by its container name, which `DockerCommandBuilder` already chooses and passes as
`--name`.

### Approaches considered for the relay

- **A relay container in the client's network namespace.** Chosen, for the reasons
  above. It costs one extra pinned image and about a second of container start-up per
  connection. An OAuth callback is one request, so the delay doesn't matter.
- **`docker exec -i` into the client, running a relay there.** This needs a relay
  program in every client image. Bash's `/dev/tcp` hangs, as #126 found, and a Python
  relay needs Python, which not every image has. Every bundled image's smoke test would
  need to cover it, and a user's own image could lack it.
- **Publishing the port.** This doesn't work: Docker forwards a published port to the
  container's network interface, and these CLIs bind the container's loopback.

## What stays with the builder

- The name of the resume hook and its exact signature.
- Directory names for the shared Omnigent config.
- Whether the listeners use threads or `asyncio`.
- Which relay image to use. Pick a small, maintained image that has `socat` or `nc`.
- Test layout, following `.agents/rules/project.md` and `.agents/rules/testing.md`.
