---
status: Accepted
date: 2026-12-19
scope: [src/paddock/agents/, src/paddock/__main__.py, src/paddock/cli.py, src/paddock/docker/builder.py, src/paddock/run_output.py]
summary: Each client names its own run arguments and resume arguments through two optional BaseAgent hooks, get_run_args() and get_resume_args(), and paddock prints the resume hint from them, rather than paddock knowing any agent's session store or flags, or having the agent print paddock's command in its own resume line; Claude Code is given a generated --session-id unless its arguments choose a session, start with a bare lower-case word (which may be a subcommand that Claude Code recognises only in first place) or hold --bg, --background, --cloud, --environment or --pool, and OpenCode a generated -s ID only on a run whose every argument is on an allowlist of interface flags (--auto, --prompt, -p), since OpenCode rejects -s ahead of a subcommand; where the user's own arguments name exactly one session ID outright (a UUID after Claude Code's --resume, -r or --session-id without --fork-session, or an ID after OpenCode's -s or --session), the client adds none and repeats that ID in the hint, and any other choice of session, such as --continue, gets no hint.
revisit-when: A client needs a fact only paddock holds, beyond what FinishedRun carries; an agent prints, or can be told to print, paddock's whole resume command, paddock's own arguments included; Claude Code stops honouring --session-id; Claude Code gives a session resumed by ID a new ID without --fork-session; Claude Code recognises every subcommand behind --session-id; Claude Code adds a first-place-only subcommand that is not a bare lower-case word; Claude Code honours --session-id beside --bg or --environment; OpenCode accepts -s ahead of a subcommand; OpenCode stops creating a session for an unknown -s ID, or rejects paddock's ID format; Claude Code documents CLAUDE_CODE_RESUME_HINT_COMMAND; Claude Code stops saving a transcript as ~/.claude/projects/*/<id>.jsonl; a transcript Claude Code saves in the container is hidden from the host user; a client needs its run arguments placed somewhere other than before extra_args.
---

# 029: Let Each Client Name Its Own Run and Resume Arguments

## Context

When an agent exits, it prints its own command to resume the session, such as
`opencode -s ses_1`. That command runs on the host, outside the container, without the
image, mounts and server the run had. Where the host has no copy of the agent, it fails.
Where it has one, it may resume the session unsandboxed: paddock mounts the host's
`~/.claude` into Claude Code's container, so the host's `claude --resume <id>` finds the
same transcript. The user has to rebuild the paddock command by hand ([#124][]).

Every agent finds its session differently. OpenCode keeps sessions on its server, which
paddock started and holds the password for. It accepts a session ID chosen up front with
`-s`, and creates the session under that ID at the first message (checked on 2.5.1 and
2.6.4). Claude Code keeps a transcript per session under `~/.claude/projects/` and
accepts a session ID chosen up front with `--session-id`. Omnigent keeps conversations
on its server, tagged with the host that ran them. Claude Code and OpenCode take an
argument before the run starts, then a lookup after it ends to check that the session
was saved. Omnigent needs only the lookup.

`.agents/rules/project.md` requires that adding a client takes only a new class, with no
edit to the orchestrator. Clients are also loaded from entry points, so a third party's
client must be able to take part.

## Options

### Option 1: Do nothing

**Pros:** No new hooks to maintain.
**Cons:** Users rebuild the paddock command after every run.
**Risks:** A user pastes the agent's own resume command into the host shell, where it
runs the host's copy of the agent, if any, outside the container.

### Option 2: Two optional client hooks; paddock prints the hint (Accepted)

`BaseAgent.get_run_args(agent_args)` adds arguments to the client's command on every run
without a replacement command, dry runs included, placed after the server arguments and
before `extra_args`. `BaseAgent.get_resume_args(run)` runs after a real run's client
exits and returns the client's resume arguments; `None` or an empty list means no hint.
It receives a `FinishedRun` carrying the agent arguments, the server connection, the
start time and the workdir. Paddock prints `Resume with paddock, not the agent's own
command:` and then `paddock`, the user's arguments before the first `--` or the first
positional argument, `--` and the resume arguments.

One client instance serves the whole run, so it sees `prepare_run` (when paired),
`get_run_args` and `get_resume_args` in turn. A client keeps what it chose in an earlier
hook on `self`, such as a run directory, a host ID or a generated session ID, and reads
it back in a later one.

**Pros:** Each agent's session knowledge stays in its own class. A third-party client
gets a hint by overriding one method.
**Cons:** A client with no session to name still inherits both hooks.
**Risks:** A third party's `get_resume_args` raises. Paddock catches any exception
from it, logs a warning (silenced by `--quiet`, like every other log line) and prints no
hint. The hook runs synchronously before paddock exits, so a hook that looks the session
up over the network needs a timeout, or a dead server holds paddock open. Claude Code's
hook looks for the transcript on the host, as the host user, in a tree the container
writes as root. A project directory the host user can't search, or another directory
mounted at `/root/.claude/projects`, hides the transcript from the lookup, and the hint
goes missing without a warning.

### Option 3: Paddock knows each agent's session store

`run()` looks up the session itself, keyed by agent: OpenCode's server API, Claude
Code's transcript directory, Omnigent's conversations.

**Pros:** No change to `BaseAgent`.
**Cons:** Every new client means an edit to the orchestrator, which the project rule
forbids. A third-party client can never get a hint.

### Option 4: Wrap the agent's own resume line

Paddock reads the agent's output and rewrites its resume command into a paddock one.

**Pros:** Uses what the agent already knows.
**Cons:** Paddock would have to pass through and parse a TUI's output, whose wording
each agent can change in any release.

### Option 5: Have the agent print paddock's command

Each client tells its agent the command to put in its own resume line, and paddock
prints none. Claude Code 2.1.345 reads `CLAUDE_CODE_RESUME_HINT_COMMAND`, which replaces
the word `claude` in its `claude --resume <id>` line.

**Pros:** One hint, where the agent already prints one.
**Cons:** The variable ignores any value holding a space, so it can't carry `paddock --`,
the user's own arguments, or a later `paddock run`
([`cli-subcommands.md`][]). An agent with no such setting gets no hint.
**Risks:** `claude --help` doesn't list the variable, so a release could rename or drop
it unannounced.

## Decision

Option 2. It is the only option that gives every client, a third party's included, a
hint naming paddock's command without an edit to the orchestrator. Option 5 can't name
that command for Claude Code, and nothing in it serves an agent with no setting of its
own.

Claude Code's own line could still be pointed at a command that fails loudly: set to
`paddock`, the variable prints `paddock --resume <id>`, which paddock rejects. Paddock
leaves it unset rather than depend on behaviour Claude Code doesn't document.

A hook that adds arguments is needed as well as one that reads the session, because the
server and run hooks (`get_server_args`, `prepare_run`) run only for a client paired
with a server, and Claude Code has none.

A client whose agent accepts a session ID chosen up front generates one, so the hint names
the session paddock started. The newest session in the workdir won't do: two runs may
share a workdir, and OpenCode's runs share a server too ([ADR 019][]), so another run's
session could be newer. A client whose agent takes no chosen ID, such as Omnigent, has to
look its session up, and should match it to the run by more than the workdir, such as by
host and by `FinishedRun`'s start time.

Claude Code gets a generated `--session-id` unless the run's arguments rule it out. It
skips that when they already choose a session (`--resume`, `-r`, `--continue`, `-c`,
`--session-id`, `--from-pr`, `--teleport`, in either `--flag value` or `--flag=value`
form, or any single-dash argument with `c` or `r` among its leading letters, such as
`-cp` or `-r<ID>`), since a second session flag would conflict. It prints no hint when
no transcript exists under the run's ID. A session-choosing flag that Claude Code adds
later must join the skipped ones, and a short one the letter pattern that matches `-cp`,
or it conflicts with paddock's ID.

Two other kinds of argument get no generated ID and no hint:

- **A bare lower-case word in first place**, matching `[a-z][a-z-]*` in full. Claude
  Code recognises `attach`, `kill`, `logs`, `respawn`, `rm` and `stop` only as its very
  first argument (2.1.352 and 2.1.358). Behind `--session-id`, `rm <id>` goes to the
  model as a prompt. `mcp list` works behind the ID, but the client skips it too: it
  matches the word's shape rather than a list of names, because a subcommand missing
  from a list would silently become a prompt, where a one-word prompt such as `hi` only
  loses its hint. A word after another argument, as in `--verbose rm x`, is a prompt
  without paddock's ID too, so only the first argument counts.
- **`--environment`, `--pool`, `--bg`, `--background` or `--cloud`**, with or without
  `=<value>`. Claude Code exits when `--environment`, or its older name `--pool`, meets
  `--session-id` (2.1.352). `--bg` and its long form ignore the ID with a warning and
  choose their own (2.1.358), so the hint would name the wrong session. `--cloud` runs
  the session in the cloud, outside paddock's container. A flag that Claude Code adds
  later and that rejects or ignores `--session-id` must join these; until it does, one
  that rejects the ID fails the run.

Beside either kind, the client doesn't keep an ID the user names.

OpenCode gets a generated ID the same way, as `-s ses_<32 hex digits>`, but only when
every argument, `extra_args` included, is on an allowlist: `--auto`, `--prompt=<value>`,
or `-p` or `--prompt` followed by a value that doesn't start with `-`. Claude Code's
approach of skipping known arguments is unsafe here, because OpenCode rejects `-s` ahead
of a subcommand: `opencode --server <url> -s <id> models` exits 1 on 2.5.1 and 2.6.4. A
subcommand that a later OpenCode adds would fail under a skip list, but only loses its
hint under the allowlist. A flag joins the allowlist only if it opens the interface and
leaves the choice of session to paddock, so `-s`, `--session`, `-c` and `--continue`
stay off it. If OpenCode comes to accept `-s` ahead of a subcommand, a skip list must
still hold those four.

A client keeps a session ID that the user's own arguments name outright, and hints it
after the same check as a generated one. Paddock's hint is such a command, so without
this a run started from it would end with no hint. The client keeps an ID only where the
arguments leave no doubt which session the run uses:

- Claude Code's client keeps the ID when the arguments hold exactly one session flag,
  that flag is `--resume <ID>`, `-r <ID>` or `--session-id <ID>` (or a long flag's
  `--flag=<ID>` form), and `--fork-session` is absent. Claude Code reuses the ID when it
  resumes a session, except with `--fork-session`, which makes a new one, according to
  2.1.358's `--help`. The ID must be a UUID, in either case, which the client stores in
  lower case: `--resume` also takes a session name or a search term, which names no ID
  paddock can check. `-r=<ID>` doesn't count, because Claude Code 2.1.358 reads its
  value as `=<ID>`.
- OpenCode's client keeps the ID when the arguments hold exactly one `-s <ID>`,
  `--session <ID>` or `--session=<ID>`, and every other argument is on the allowlist.
  The ID must match `ses[0-9A-Za-z_]*` in full, because it goes into the path of the
  request that checks the session.

Any other argument that chooses a session, `-c` and `--continue` included, gets no hint:
paddock can't tell which session it opens.

After the run, OpenCode's client asks the server for the session, with a two-second
timeout on each socket operation. It prints no hint when the server doesn't have the
session, as after a new session quit before its first message, or gives no usable
answer.

## Consequences

- `run()` in [`__main__.py`][] calls `get_resume_args` only after a real run without a
  replacement command ([ADR 007][]), never on a dry run.
- The hint is the last thing paddock prints, after the `.paddock` warning, and goes to
  stderr through the `paddock` logger, so `--quiet` silences it.
- The agent's own resume line still prints, above paddock's exit marker and hint, so
  the hint's label says to use its command, not the agent's own.
- A run started from paddock's hint ends with the same hint.
- A Claude Code or OpenCode run whose own arguments choose a session without naming its
  ID gets no hint, so only the agent's own line prints: `--continue`, Claude Code's
  `--from-pr`, or its `--resume` with a session name, for example. The same goes for an
  OpenCode run with an argument that is neither on the allowlist nor a session flag,
  such as `run` or a directory, and for a Claude Code run that starts with a subcommand
  or a one-word prompt, or uses `--bg`, `--background`, `--cloud`, `--environment` or
  `--pool`. A client that looks its session up can still name one.
- If the user switches session inside the run, the hint still names the one the run
  started with. This is accepted.
- The hint never changes paddock's exit code, which stays the client's.
- The user's arguments after `--` are left out of the hint, since they may hold a one-off
  prompt.
- A Claude Code run's printed `docker run` command carries a fresh `--session-id` unless
  its arguments rule one out, and an OpenCode run's carries a fresh `-s` when its
  arguments pass the allowlist. Two such runs' printed commands always differ.
- `ParsedArgs` gains `paddock_args`, the user's arguments before the first `--` or the
  first positional argument, `--build-args-*` entries included, so the hint can repeat
  them.
- Resuming may need host-side state the original run had, which `FinishedRun` does not
  carry forward to the next run. Omnigent tags conversations with the host that ran them,
  and under [ADR 027][] a later run may take a different run directory, so a resumed
  conversation could land on a different host. `prepare_run` does not see the agent
  arguments, so it cannot pick the original run's directory. The Omnigent branch (#125
  part 1) must settle this, possibly by passing the agent arguments to `prepare_run`;
  this ADR neither sanctions nor forbids that. [ADR 030][] settles it: a conversation may
  be resumed from any run directory, so `prepare_run` doesn't get the agent arguments to
  choose one.
- [`BaseAgent`][] gains `get_run_args` and `get_resume_args`, and the agents package
  gains `FinishedRun`.

[#124]: https://github.com/todofixthis/paddock/issues/124
[ADR 007]: 007-split-agent-args-from-replacement-command.md
[ADR 019]: 019-run-one-shared-container-per-agent-server.md
[ADR 027]: 027-give-omnigent-s-clients-one-shared-account-that-paddock-creates.md
[ADR 030]: 030-share-omnigent-s-setup-config-and-give-each-run-directory-a-host.md
[`BaseAgent`]: ../../src/paddock/agents/__init__.py
[`cli-subcommands.md`]: ../future/cli-subcommands.md
[`__main__.py`]: ../../src/paddock/__main__.py
