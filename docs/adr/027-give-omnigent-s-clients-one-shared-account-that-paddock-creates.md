---
status: Accepted
date: 2026-11-28
scope: [src/paddock/agents/, src/paddock/docker/, src/paddock/__main__.py, images/, docs/usage/]
summary: Every Omnigent client logs in as one non-admin account, paddock, that Paddock creates from the host and whose password it keeps in a 0600 file under $XDG_STATE_HOME/paddock/omnigent/ (not the admin account, not an account per project, and not the server with accounts turned off); the server's minted secret is its admin password, used only from the host to create or reset that account and never given to a client; each run mounts its own directory from a reusable set under that state directory at /root/.omnigent, holding a token file Paddock writes, and no two running clients share one; a paired client prepares this in a new BaseAgent.prepare_run() hook, which may call the server and returns extra mounts; Claude Code's config is one named volume shared by every project.
revisit-when: Claude Code's config stops being one volume shared by every project; Omnigent gains a credential a client can take from its environment; Omnigent lets a host be deleted or two runs share one data directory; a second agent needs host-side state or a step before its client runs; the admin account is found to be needed after a server is recreated.
---

# 027: Give Omnigent's Clients One Shared Account That Paddock Creates

## Context

Omnigent is the second agent with a server ([ADR 018][], [ADR 019][]). Its server only
coordinates: the client container holds the project, the model's credentials and every
process, and the server can start a shell in any client connected to it. Three spikes
against omnigent 0.23.0 and its published server image established what follows; each
point was observed by running it unless marked as read in Omnigent's source.

- The image turns accounts on. With no `OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD`, the
  first caller to reach `POST /auth/setup` becomes the admin.
- That variable sets the admin's password only when no admin exists (read). The
  database is in the volume at `/data` and outlives the container, while ADR 019 mints
  a new secret with each container.
- A client takes its credential only from `~/.omnigent/auth_tokens.json`, never from
  its environment or a flag, and rewrites that file by rename, so it must sit in a
  mounted directory. The file is not the login reply: Paddock must build it.
- An account is made by an admin minting an invite and the invite being redeemed. An
  admin can list accounts and reset a password (read).
- Clients sharing one account, admin or not, can run a shell in each other's sessions.
  Separate non-admin accounts were refused every route tried on each other's sessions
  and hosts.
- Two running clients sharing one `~/.omnigent` are coupled: the second starts no
  daemon, its Claude Code runs in the first's container, and it is lost when the first
  stops. A directory per run worked. Each new directory registers a host, and the
  server has no route to delete one.
- `omnigent claude` rewrites Claude Code's `.claude.json` by rename, which a
  single-file mount refuses. With an empty config directory it starts Claude Code
  logged out, and `/login` there stores the credential in that directory.
- The maintainer has decided that, for now, Claude Code's config is one named volume shared
  by every project. Through it, one project's client read another's transcripts and
  planted a hook that ran in the other's next session.

[`BaseAgent`][] has no hook that runs before a client starts, and Paddock keeps no
state on the host.

## Options

Every option below runs the published server image with its database in a named volume
and mounts the shared config volume. That does not rank them.

### Option 1: Do nothing

Paddock does not bundle Omnigent.

**Pros:** No new hook, and no state on the host.
**Cons:** Users who want Omnigent run its server and wire a client themselves.
**Risks:** None.

### Option 2: One shared non-admin account, created from the host (Accepted)

The server's minted secret is its admin password. From the host, through the published
loopback port, Paddock logs in as an account named `paddock`. If that fails it logs in
as the admin, then creates the account or resets its password, and stores the password
in a `0600` file on the host. Each run takes a directory no running client holds from
a reusable set on the host, writes the token file into it, and mounts it at
`/root/.omnigent`. A new `BaseAgent.prepare_run()` hook does this.

**Pros:**
- No client holds an admin credential, so none can create or delete accounts, or lock
  Paddock out.
- ADR 019's secret is unchanged: the admin is needed only while the database is new,
  when the minted secret is its password.

**Cons:**
- Any client can run a shell in any other's session.
- Paddock keeps a password and tokens in files on the host.

**Risks:** If the password file is lost after the server has been recreated, Paddock
can neither log in nor reset it, and the user must remove the server's volume.

### Option 3: Every client uses the admin's token

**Pros:** No account to create, and nothing to store but the token.
**Cons:** A client can create and delete accounts and reset the admin's password. After
a server is recreated the admin's password is one Paddock no longer has, so it must be
stored on the host anyway.
**Risks:** An agent locks Paddock out of its own server.

### Option 4: An account per project

**Pros:** The server keeps projects apart.
**Cons:** Each project needs a username derived from its path and its own stored
password. The shared config volume gives one project code execution in another's
session, so the separation is not real.
**Risks:** Users read it as isolation that is not there.

### Option 5: Turn accounts off

Run the server with `OMNIGENT_AUTH_ENABLED=0` and `OMNIGENT_LOCAL_SINGLE_USER=1`.

**Pros:** No account, token file or host state.
**Cons:** Anything that can reach the loopback port can run a shell in a client:
another user on the host, or a web page in the user's browser.
**Risks:** The sandbox is entered from outside it.

## Decision

Option 2. The shared config volume already lets projects reach each other, so the
account does not try to separate them; Option 4 would add a username scheme and a
password per project to guard a door beside an open window, and becomes the right
choice the day the config volume is per project. What an account can still do is keep
the admin out of the sandbox and keep the server closed to everything that is not a
Paddock client, which is where Options 3 and 5 fail.

The admin account is named by `OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME`, so that it does
not depend on the image's user. Paddock uses it only when the `paddock` login fails,
and lists accounts before minting an invite, so that none is left unredeemed. An
unredeemed invite cannot be revoked.

Host state lives under `$XDG_STATE_HOME/paddock/omnigent/`, falling back to
`~/.local/state`. This is the first state Paddock keeps on the host. The token file
must be written from the host, which a named volume does not allow, and a client's
`~/.omnigent` must therefore be a host directory. Run directories are numbered, and a
run takes the lowest whose lock file it can lock, holding the lock until it exits.
That bounds the hosts the server collects by the most runs ever open at once.

`prepare_run(connection, workdir)` is called for a paired client on a real run, after
the server is ready, and returns extra mounts. A dry run does not call it, so a dry
run's printed command lacks those mounts, and says so. The hook is general, not
Omnigent's own: registries drive Paddock's agents, and a step the orchestrator took
for one named agent would break that.

The client is `omnigent-claude`, with the harness in its command, since `--server`
must follow the subcommand and server arguments are placed straight after the command.
Claude Code's config volume is mounted at `/root/.claude` with `CLAUDE_CONFIG_DIR` set
to the same path, under the name the `claude` agent is to use for its own, so the two
share one sign-in once that lands. The server has a default image, pinned to the
release the client image installs, since it runs no tools and needs nothing of the
user's.

## Consequences

- An agent in one project can reach another project's Omnigent session, through the
  account and through the config volume. The docs say so.
- Users sign Claude Code in once, inside `omnigent claude`, and the host's Claude Code
  config is not used.
- The host holds the `paddock` account's password and, in each run directory, a token
  valid for up to thirty days. Anything running as the user can read them, as it can
  already read the admin password with `docker inspect`.
- Each login adds a grant to the server's database, which nothing prunes.
- Removing the state directory while the server's volume remains is recoverable only
  while the server's container is the one that created the database.
- Under rootful Docker on Linux a client writes root-owned files into its run
  directory. Paddock replaces the token file by rename, which needs only the
  directory; this has not been run on such a host.
- The lock that couples two clients on one directory was observed only on Docker
  Desktop for macOS. The run-directory lock is Paddock's own and does not depend on
  it.
- Every client plugin may now run code, and call its server, before its container
  starts.
- Omnigent's web interface on the loopback port accepts the `paddock` account's
  password from the state file.
- The first release with Omnigent is a beta.

[ADR 018]: 018-split-agents-into-clients-and-servers.md
[ADR 019]: 019-run-one-shared-container-per-agent-server.md
[`BaseAgent`]: ../../src/paddock/agents/__init__.py
