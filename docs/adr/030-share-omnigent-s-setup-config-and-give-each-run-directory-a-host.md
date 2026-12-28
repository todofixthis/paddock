---
status: Accepted
date: 2026-12-26
scope: [src/paddock/agents/omnigent/, src/paddock/agents/__init__.py, src/paddock/__main__.py, images/omnigent-claude.Dockerfile, docs/usage/agents/omnigent.rst]
summary: Every Omnigent client mounts one host directory, $XDG_STATE_HOME/paddock/omnigent/config, at OMNIGENT_CONFIG_HOME for what omnigent setup writes, beside its own run directory at /root/.omnigent (not the whole ~/.omnigent shared, and not config.yaml copied into each run directory), with OMNIGENT_DISABLE_KEYRING=1 so that secrets go to its secrets.json; paddock sets OMNIGENT_HOST_ID and OMNIGENT_HOST_NAME, always both or neither (neither on a dry run), from <run directory>.host.json beside the run directory, never in it, and keeps the host_id a run directory's old config.yaml already holds; a conversation may be resumed from any run directory, so prepare_run is not given the agent arguments to choose one; where the run's agent arguments hold exactly one resume flag, with an ID, the resume hint repeats that ID, even if /clear replaced the conversation during the run; where they hold no resume flag, it names the only conversation created since the run started that the server lists under the run's host, not counting any that /clear replaced; otherwise there is no hint.
revisit-when: A conversation does not resume with its messages from another run directory; Omnigent stops reading OMNIGENT_HOST_ID and OMNIGENT_HOST_NAME ahead of config.yaml; Omnigent keeps the host identity somewhere other than config.yaml; Omnigent lets a host be deleted; Claude Code's config stops being one volume shared by every project; two clients writing the shared config at once lose a change in practice; Omnigent accepts a conversation ID chosen before the run; Omnigent marks a conversation that /clear replaced some other way.
---

# 030: Share Omnigent's Setup Config and Give Each Run Directory a Host

## Context

[ADR 027][] gives each Omnigent run its own directory at `/root/.omnigent`, because two
running clients that share one are coupled. `omnigent setup` writes there too, so its
result reaches only the runs that happen to take the same directory. Users should set
Omnigent up once ([#125][]).

This ADR amends ADR 027 in two ways: the setup config leaves the per-run directory, and
paddock, not Omnigent, now decides each run directory's host identity. The rest stays in
force, including the rule that no two running clients share a run directory.

Omnigent can keep its setup elsewhere: `OMNIGENT_CONFIG_HOME` moves `config.yaml`,
`secrets.json` and a few smaller files, and leaves the token file in `~/.omnigent`. But
`config.yaml` also holds the client's host identity, a `host_id` and a name. The server
tells hosts apart by that ID and by the name, which is unique within an account, and gives
users no route to delete one.

[ADR 029][] left two questions to this decision: whether a conversation can be resumed
from a run directory other than the one that created it, and how paddock finds the
conversation a run had, since `omnigent claude` takes no ID chosen up front.

A probe on 2026-12-26 ran a server and clients of omnigent 0.26.0 as plain processes,
without containers. It showed:

- Two clients with one `OMNIGENT_CONFIG_HOME`, each given its own `OMNIGENT_HOST_ID` and
  `OMNIGENT_HOST_NAME`, registered as two hosts. Neither wrote anything to the shared
  directory.
- `GET /v1/sessions` lists each conversation with its `host_id` and `created_at`. A
  conversation exists from the moment the client starts, before any message.
- `/clear` inside Claude Code created a new conversation on the same host, and gave the
  old one a label, `omnigent.claude_native.bridge_id`, ending in `-cleared`. Omnigent's
  own resume line then named the new one.
- A client with host B's identity attached to a conversation that host A had created,
  and the server still listed the conversation under host A. **That conversation held no
  messages.**

These facts were read in omnigent 0.26.0's source:

- Omnigent refuses to start with only one of the two identity variables set. With both
  set, it reads the identity from them and not from `config.yaml`.
- A client that connects with a new ID under a name the account already has replaces that
  host, and the host's conversations move to the new ID.
- A client that connects with a known ID under a new name renames its host. If another of
  the account's hosts already has that name, the server refuses the connection.
- A client that resumes a conversation first checks the runner the conversation is bound
  to. If that runner is online, the client reuses it and the host doesn't change. If it is
  offline or cleared, the client launches a runner on its own host, and the server then
  lists the conversation under that host.
- With `OMNIGENT_DISABLE_KEYRING=1`, Omnigent stores secrets only in `secrets.json` under
  `OMNIGENT_CONFIG_HOME`, and gives that file mode `0600`. No secret has been entered in a
  real container.

Checks on 2026-12-29 ran paddock itself at commit 91af8e1, with real containers on macOS:
Docker 29.10.2 (`docker --version`) on Docker Desktop, omnigent 0.26.0 and Claude Code
2.1.352. The machine had no earlier Omnigent data. Each check ran once, and showed:

- `omnigent setup`, run in one project, wrote the shared `config.yaml`, and a client in a
  second project read the same file.
- Two clients open at once registered as two hosts with different IDs.
- Deleting a run directory's identity file gave its host a new ID on the next run. The
  server gained no host, and the host's conversations stayed with it.
- **A conversation that held messages resumed from another run directory.** The client
  that took `runs/2` showed the messages of a conversation started from `runs/1`, and
  recalled a codeword from it. A new conversation, open at the same time, didn't know the
  codeword.
- After that resume, the server listed the conversation under `paddock-2`, the host that
  resumed it. The probe's empty conversation had stayed under the host that created it. The
  likely explanation is the runner: the run that started this conversation was over, while
  the probe's runner was presumably still online.
- After `/clear`, the resume hint named the new conversation.

The checks didn't cover a 0.26.0 server opening a database that an older server wrote. Nor
did they cover the server renaming a host from an earlier version of paddock, which
remains known only from omnigent's source.

## Options

### Option 1: Do nothing

**Pros:** No new mount, and secrets given to setup stay in one run directory.
**Cons:** A user repeats setup in each run directory, and can't choose which one a run
takes.
**Risks:** A second concurrent run silently lacks the setup the first one has.

### Option 2: One shared config directory, and a host identity per run directory (Accepted)

Every client mounts `<state dir>/config` at `OMNIGENT_CONFIG_HOME`, and still mounts its
own run directory, with its token, at `/root/.omnigent`. `<state dir>` is
`$XDG_STATE_HOME/paddock/omnigent/`, the same for every Omnigent client, whatever its
harness. Paddock keeps an identity for each run directory in
`<state dir>/runs/<n>.host.json` and passes it in the two identity variables.

**Pros:** Omnigent's own settings do the work, with no file for paddock to merge.
**Cons:** Every client can read and write every secret given to setup.
**Risks:** Paddock depends on two variables that Omnigent provides for the sandboxes its
server manages.

### Option 3: Share the whole `~/.omnigent`

**Pros:** One mount, and no identity to manage.
**Cons:** ADR 027 rejected it: the second client's Claude Code runs in the first's
container, and is lost when the first stops.
**Risks:** Stopping one run ends another project's session.

### Option 4: Copy `config.yaml` into each run directory

**Pros:** Each run could still have its own config.
**Cons:** Setup in one run doesn't reach the others until paddock copies its result back,
and paddock would have to decide which copy wins.
**Risks:** Copying an old file over a newer one loses the user's change.

### Option 5: A shared config without the identity variables

**Pros:** Nothing to keep per run directory.
**Cons:** Every client reads one `host_id` from the shared `config.yaml`, so all of them
register as one host. The server can't tell two running clients apart.
**Risks:** A resume hint can name another run's conversation.

## Decision

Option 2. It is the only option where one setup reaches every run and running clients
stay separate hosts.

**Identity.** Paddock writes the identity file once and reads it on later runs. The file
sits beside the run directory, like its lock file, so that a client can't change it. The
host is named `paddock-<n>` after the directory. Paddock sets both identity variables or
neither, and neither on a dry run, which takes no run directory. Where a run directory
already holds a `config.yaml` with a `host_id`, paddock keeps that ID, and the server
renames that host. A new ID under the new name would leave the old host on the server
for good. That still happens where paddock can't read an ID from the old file, for example
because a container's root owns it: the run gets a new ID rather than stopping. Paddock
takes nothing else from the old file, and reads it with a regular expression: one field
doesn't justify a YAML dependency.

**Secrets.** Every client gets `OMNIGENT_DISABLE_KEYRING=1`, so Omnigent always keeps
its secrets in the shared `secrets.json`, with mode `0600`. A keyring backend in the image
would gain nothing. A Secret Service backend needs a D-Bus session and an unlocked
keyring daemon in the container, and loses every secret when paddock removes the
container. A file backend writes outside `OMNIGENT_CONFIG_HOME`, so it needs a mount of
its own, and protects the secrets no better.

**Resuming from another run directory.** A conversation may be resumed from any run
directory. This relies on the harness keeping its own sessions where every run can read
them, as Claude Code does in the config volume that ADR 027 shares. A client for another
harness must check this for its own.

[`prepare_run`][] therefore doesn't receive the agent arguments to choose a run directory.
Passing them for another purpose is not ruled out. The original directory may be in use
when a conversation is resumed. Nor can a project be tied to a run directory of its own:
its second concurrent run would have none to take.

This part of the decision rests on one check of a conversation that held messages, with
Claude Code as the harness.

**The resume hint.** After a run, paddock looks up its conversation on the server. In the
rules below, "the arguments" are the agent arguments Omnigent receives: the configured
`extra_args`, then the user's own after paddock's `--`. These rules hold for any Omnigent
client:

- When the arguments hold no resume flag, the hint names the conversation whose `host_id`
  is the run's and whose creation time is not before the run's start. Unless exactly one
  conversation matches, there is no hint. The latest update time would be a worse test:
  it could pick an older conversation on the same host. The host must stay part of the
  test, though it can cost a run its hint (see Consequences). Without it, a run open
  beside another could match both conversations and get no hint, or match only the other
  run's and name the wrong one.
- When the arguments hold exactly one resume flag, with an ID, the hint repeats that ID if
  the server has the conversation. This is ADR 029's rule for an ID the user names.
- Any other use of a resume flag gets no hint. Examples are the flag without an ID, which
  opens Omnigent's picker, and two such flags.
- If the server is gone, gives no usable answer or refuses the stored password, there is
  no hint. Paddock doesn't repair the account through the admin for the sake of a hint,
  since that would sign out every running client.

These belong to `omnigent claude`:

- Its resume flags are `--resume`, `-r` and `--session`. The two long ones also take the
  ID after `=`. Text attached to `-r` counts as a flag without an ID.
- When the arguments hold no resume flag, a conversation that `/clear` replaced, known by
  the `-cleared` label, doesn't count as a match. When they hold one with an ID, the hint
  repeats that ID even if `/clear` replaced the conversation during the run, as ADR 029
  accepts for a session switched inside a run.
- Arguments after a further `--` among them don't count, since Omnigent passes those to
  Claude Code. In `paddock -- --resume <id>` the flag counts; in
  `paddock -- -- --resume <id>` it doesn't.

## Consequences

- One `omnigent setup` applies to every later run, in every project. A user who ran setup
  before this change runs it once more.
- Each run directory is one host on the server, as under ADR 027. Two run directories must
  never share a host name. With new IDs, each would replace the other's host. With known
  IDs, the server would refuse the second. `paddock-<n>` keeps the names apart.
- Paddock rebuilds an identity file that is missing, damaged or unreadable. It takes the
  ID from the run directory's old `config.yaml` where that has one, and otherwise makes a
  new one. A new ID adds no host, since the name is unchanged: it replaces the old one on
  the server. If the server refuses the connection because the host name is already used,
  the old `config.yaml` holds an ID that the server knows under another host than this
  directory's.
- Any client, and so an agent in any project, can read and change the shared
  `secrets.json`. The shared account and the shared Claude Code volume already let
  projects reach each other.
- Omnigent changes `config.yaml` by reading it, then writing it whole, without a lock
  between writers, and can write it during a run as well as during setup. When two
  clients write at once, one change can be lost.
- Omnigent's picker (`--resume` without an ID) lists only the invoking host's
  conversations. A run therefore sees the conversations of whichever run directory it
  took. Since a resume can move a conversation to the host that resumed it, a conversation
  can leave the picker of the run directory that started it. Resuming by ID, as the hint
  does, is not limited this way.
- A run whose arguments hold no resume flag can lose its hint to another run that resumes
  its conversation, but only if the first run's runner had gone offline by then: the run
  was just ending, or its connection had dropped. The server then lists the conversation
  under the other host, and the first run finds none of its own. While the runner is
  online, the resume leaves the host unchanged. A run that names an ID can't lose its hint
  this way, since that lookup ignores the host. This was read in the source, not tested.

  To tell this limit from a fault, show that the other run resumed the conversation before
  the first run exited, and that the first run had lost its connection or was just ending.
  The host the server lists afterwards proves nothing, since a resume after the first run
  ended moves the conversation too. Without that evidence, look at the other causes of a
  missing hint, such as clock drift or a refused password.
- A conversation should be resumed from the project it was started in. Claude Code exits
  when it resumes a session from another directory. Omnigent guards against that by
  recording each conversation's launch directory under `~/.omnigent/claude-native/`. On a
  resume from another directory, it offers to switch to the recorded one if that exists.
  If it doesn't, as in a paddock container for another project, Omnigent offers to move
  the conversation to the current directory or to leave. That record stays in the run
  directory that created the conversation, so a resume from another one gets no offer.
  Sharing the record between runs wouldn't let a run in another project switch, since it
  doesn't have the original directory mounted. A hint run in the same project doesn't need
  the offer, since paddock mounts the project at its own path. Omnigent's cache of
  attachments is per run directory too, and is rebuilt from the server's copies. The
  2026-12-29 checks resumed a conversation from another project, with the run directory
  that created it. Omnigent offered to move the conversation or to leave. Leaving printed
  `Error: Resume cancelled.` and exited with code 1, and paddock printed the hint again.
  The rest was read in omnigent 0.26.0's source, not tested.
- A run that started several conversations on its host by some means other than `/clear`
  gets no hint.
- A conversation's creation time comes from the server's clock, and the run's start from
  the host's. If the clock of Docker Desktop's virtual machine has drifted behind the
  host's, a run can lose its hint.
- If Omnigent renames the `-cleared` label, a run that used `/clear` loses its hint
  rather than getting a wrong one.

[#125]: https://github.com/todofixthis/paddock/issues/125
[ADR 027]: 027-give-omnigent-s-clients-one-shared-account-that-paddock-creates.md
[ADR 029]: 029-let-each-client-name-its-own-run-and-resume-arguments.md
[`prepare_run`]: ../../src/paddock/agents/__init__.py
